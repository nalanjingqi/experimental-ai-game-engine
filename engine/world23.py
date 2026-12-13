"""Venus v2.3: immutable content-addressed sectors and a single publication point.

HEAD owns the current document. All relative object names are checked digests.
The legacy scene stays as a read-only migration snapshot. Readers pin one HEAD
for the duration of a request and never combine sectors from two publications.
"""
from .i18n import tr
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from . import state, workspace, terrain
from .state import Fault

FORMAT = "venus.world/1"
HEAD = "World/HEAD.json"
MAX_ENTITIES = 1_000_000
HEX = re.compile("[a-f0-9]{64}")
CELL = re.compile(r"-?\d+,-?\d+(?:,-?\d+)?")
ROLE = {"viewer":0,"author":1,"lead":2}


def definitions(api):
    text, num, boolean = api.TEXT, api.NAT, {"type":"boolean"}
    keylist={"type":"array","items":text,"minItems":1,"maxItems":4096}
    bounds={"type":"array","items":{"type":"number"},"minItems":4,"maxItems":4}
    versions={"type":"object","additionalProperties":num}
    space={"cells":keylist,"bounds_xz":bounds,"layer":{"type":"integer","minimum":-32,"maximum":32}}
    query={**space,"ids":keylist,"guids":keylist,"tag":text,"kind":text,"cursor":text,
           "limit":{"type":"integer","minimum":1,"maximum":1024},"detail":{"type":"string","enum":["summary","full"]}}
    tile=api.obj(dict(id=text,cell_id=text,base_y_m={"type":"number","minimum":-500,"maximum":500},
                      resolution={"type":"integer","minimum":8,"maximum":160},name=text,
                      entrance_xz=api.XZ),("id","cell_id"))
    passage=api.obj(dict(entity=text,from_layer=space["layer"],to_layer=space["layer"],landing=api.VECTOR,
                     label=text,locked=text,heading={"type":"number","minimum":-6.29,"maximum":6.29},
                     requires={"type":"array","items":text,"maxItems":32}),
                     ("entity","from_layer","to_layer","landing","requires"))
    patch={**api.COMMON,"passages":{"type":"array","items":passage,"maxItems":256},"client_id":api.REQUEST,"read_versions":versions,"cell_versions":versions,
           "operations":api.TOOLS["scene.apply"][1]["properties"]["operations"],
           "world_stamps":{"type":"array","items":api.TERRAIN_STAMP,"minItems":1,"maxItems":64},
           "tiles":{"type":"array","items":tile,"minItems":1,"maxItems":256},
           "expected_sha256":text,"layer":space["layer"]}
    req=("base_revision","request_id")
    stream={"center_xz":api.XZ,"direction_xz":api.XZ,"layer":space["layer"],"session":api.REQUEST,
            "max_cells":{"type":"integer","minimum":1,"maximum":256},"pin_cells":keylist,
            "max_bytes":{"type":"integer","minimum":1024},"close":boolean,"include_entities":boolean}
    return {
        "world.migrate":(tr("Copy a legacy scene to a partitioned project. Preserve original files and appearance seed."),api.proj_obj({
            "directory":text,"cell_size_m":{"type":"integer","enum":[64,128,256]}},("directory",))),
        "world.summary":(tr("Describe world revision, topology, landmarks, dependencies, protections and unknown areas."),api.proj_obj(space)),
        "world.query":(tr("Query cells by bounds, floor, ID, GUID or tag. Cursors pin a single revision."),api.proj_obj(query)),
        "world.patch":(tr("Commit grouped edits or world terrain stamps. Supply read and cell versions to merge unrelated edits."),api.proj_obj(patch,req)),
        "world.revert":(tr("Restore world content in a new revision."),api.proj_obj({**api.COMMON,"to_revision":num,"client_id":api.REQUEST},(*req,"to_revision"))),
        "world.bake":(tr("Bake cells and dependencies to a standalone snapshot."),api.proj_obj({**space,"output":text,"include_entities":boolean})),
        "world.lock":(tr("Inspect, acquire or release local locks for assets and cells."),api.proj_obj({
            "action":{"type":"string","enum":["list","acquire","release"]},"client_id":api.REQUEST,"ids":keylist,"cells":keylist})),
        "world.exchange":(tr("Export a versioned patch for review or revalidate and merge offline."),api.proj_obj({
            "action":{"type":"string","enum":["export","import"]},"path":text,
            "patch":api.obj(patch,req),"client_id":api.REQUEST,"dry_run":boolean},("action","path"))),
        "world.checkpoint":(tr("Check F5 save compatibility and map IDs during migration. Write a new copy only when compatible."),
            api.proj_obj(dict(path=text,output=text,use_previous=boolean),("path",))),
        "world.stream":(tr("Prefetch nearby cells and evict by memory budget while preserving pinned cells."),api.proj_obj(stream)),
    }


def enabled():
    return workspace.PROJECT.get("world")==HEAD and workspace.SOURCE==workspace.DEFAULT_SCENE


def root():
    folder=workspace.ROOT/"World"
    if folder.is_symlink() or (folder/"objects").is_symlink() or (folder/"HEAD.json").is_symlink():
        raise Fault("world_path",tr("Symlinked world files forbidden"))
    return folder


def _encode(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(",",":")).encode()


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _atomic(path,data):
    if path.is_symlink() or path.parent.is_symlink():
        raise Fault("world_path",tr("Symlinked write path forbidden"),path=str(path))
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix=".stage-")
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,path)
        state._sync_dir(path.parent)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _stage(phase):
    """Injection hook used only by the multi-process recovery suite."""


class Store:
    def __init__(self,folder=None):
        self.path=folder or root()
        self.read_bytes=0
        self.write_bytes=0
        self._index={}
        self.head=None

    def read(self,path,sha=None):
        if path.is_symlink():
            raise Fault("world_path",tr("Invalid cell object path"),file=path.name)
        try:
            raw=path.read_bytes()
            self.read_bytes+=len(raw)
            if sha and _sha(raw)!=sha:
                raise ValueError("checksum mismatch")
            return json.loads(raw,parse_constant=state._invalid_constant)
        except (OSError,ValueError,RecursionError) as error:
            raise Fault("world_corrupt",tr("Cell missing or checksum mismatch"),file=path.name,reason=str(error)) from error

    def current(self):
        if self.head is None:
            self.head=self.read(self.path/"HEAD.json")
            h=self.head
            if (h.get("format")!=FORMAT or h.get("revision")!=len(h.get("history",[]))
                    or h.get("manifest_sha256")!=_seal(h)
                    or h.get("content_sha256")!=_root_digest(h)):
                raise Fault("world_corrupt",tr("Invalid world manifest"))
        return self.head

    def obj(self,sha):
        if not isinstance(sha,str) or not HEX.fullmatch(sha):
            raise Fault("world_corrupt",tr("Invalid cell object reference"))
        return self.read(self.path/"objects"/(sha+".json"),sha)

    def put(self,value,preview=False):
        data=_encode(value)
        sha=_sha(data)
        if not preview:
            path=self.path/"objects"/(sha+".json")
            if path.exists():
                self.read(path,sha)
            else:
                _atomic(path,data)
                self.write_bytes+=len(data)
        return sha

    def shard(self,bucket):
        if bucket not in self._index:
            sha=self.current()["index"].get(bucket)
            self._index[bucket]=self.obj(sha) if sha else {}
        return self._index[bucket]

    def lookup(self,eid):
        return self.shard(_bucket(eid)).get(eid)

    def publish(self,h,old_scripts,new_scripts):
        h["manifest_sha256"]=_seal(h)
        raw=_encode(h)
        self.put(h)
        state._sync_dir(self.path/"objects")
        # Script mirrors are changed only under the shared scene lock. The
        # recovery journal compares the HEAD bytes rather than a stale mirror.
        with state._script_transaction(old_scripts,new_scripts,next_hash=_sha(raw)):
            _stage("scripts")
            _atomic(self.path/"HEAD.json",raw)
            self.write_bytes+=len(raw)
            _stage("head")
        self.head=h
        self._index.clear()
        _stage("receipt")


def _seal(h):
    return state.digest({k:v for k,v in h.items() if k!="manifest_sha256"})


def _bucket(eid):
    return _sha(eid.encode())[:2]


def _root_digest(h):
    return state.digest([h["globals"],[(k,h["cells"][k]["sha256"]) for k in sorted(h["cells"])]])


def _globals(doc):
    return {k:v for k,v in doc.items() if k not in ("revision","history","entities")}


def _position(e):
    off=e.get("offset_m",[0,0,0])
    x,z=e["path"]["points_xz"][0] if e["kind"]=="path" else e["at"]
    return x+off[0],z+off[2]


def _cell(x,z,layer=0):
    return f"{x},{z}" + (f",{layer}" if layer else "")


def _coord(key):
    if len(key)>64 or not CELL.fullmatch(key):
        raise Fault("invalid_params",tr("Invalid cell ID"),cell=key)
    a=tuple(map(int,key.split(",")))
    x,z,layer=a if len(a)==3 else (*a,0)
    if _cell(x,z,layer)!=key or not -32<=layer<=32:
        raise Fault("invalid_params",tr("Use canonical floor and cell coordinates"),cell=key)
    return x,z,layer


def _owner(e,size):
    x,z=_position(e)
    return _cell(math.floor(x/size),math.floor(z/size),e.get("layer",0))


def _bounds(key,size):
    x,z,_=_coord(key)
    return [x*size,z*size,(x+1)*size,(z+1)*size]


def _box(e):
    x,z=_position(e)
    if e["kind"]=="path":
        pts=e["path"]["points_xz"]
        ox,_,oz=e.get("offset_m",[0]*3)
        w=e["path"].get("width_m",1)*.5
        return [min(p[0] for p in pts)+ox-w,min(p[1] for p in pts)+oz-w,
                max(p[0] for p in pts)+ox+w,max(p[1] for p in pts)+oz+w]
    if e["kind"]=="blank_ground":
        sx,sz=e.get("terrain",{}).get("size_m",[80,80])
        return [x-sx/2,z-sz/2,x+sx/2,z+sz/2]
    data=e.get("primitive",{})
    dims=data.get("size_m") or e.get("asset",{}).get("summary",{}).get("dimensions_m")
    if dims:
        sc=e.get("scale",[1,1,1])
        r=.5*math.hypot(dims[0]*sc[0],dims[2]*sc[2])
    else:
        r=data.get("radius_m",0)*max(e.get("scale",[1]*3))
    return [x-r,z-r,x+r,z+r]


def _intersects(a,b):
    return a[0]<=b[2] and b[0]<=a[2] and a[1]<=b[3] and b[1]<=a[3]


def _keys(bounds,size,layer,closed=False):
    a,b,c,d=bounds
    if a>c or b>d:
        raise Fault("invalid_params",tr("Minimum coordinates exceed maximum"))
    lo,top=math.floor(a/size),math.floor(b/size)
    hi,end=math.floor(c/size),math.floor(d/size)
    if not closed:
        if c>a and c==hi*size: hi-=1
        if d>b and d==end*size: end-=1
    if (hi-lo+1)*(end-top+1)>16384:
        raise Fault("world_bounds",tr("Request a smaller area"))
    return [_cell(x,z,layer) for z in range(top,end+1) for x in range(lo,hi+1)]


def assign(doc,e,order=None):
    """Generate deterministic IDs even in preview. A recreated alias gets a new GUID."""
    if not doc.get("world_id"):
        return
    if order is None:
        order=1+max((row["world_order"] for row in doc["entities"]),default=-1)
    e.setdefault("world_order",order)
    if not e.get("guid"):
        e["guid"]=str(uuid.uuid5(uuid.UUID(doc["world_id"]),f'{doc["revision"]}:{order}:{e["id"]}'))
    e.setdefault("appearance_seed",e["pick_code"])


def _partition(doc):
    cells={}
    for e in doc["entities"]:
        key=_owner(e,doc["cell_size_m"])
        cells.setdefault(key,[]).append(e)
    return cells


def _object(key,entities):
    items=sorted(entities,key=lambda e:e["world_order"])
    return dict(id=key,entities=items,order=[e["world_order"] for e in items])


def content_hash(doc):
    return _root_digest(dict(globals=state.digest(_globals(doc)),
        cells={k:dict(sha256=state.digest(_object(k,es))) for k,es in _partition(doc).items()}))


def _refs(e):
    result={e["parent"]} if e.get("parent") else set()
    for c in e.get("components",[]):
        for k in ("target","entity","body_a","body_b","other","target_entity"):
            if isinstance(c.get(k),str):
                result.add(c[k])
    return result


def _summary(key,es,h,sha,rev):
    size=h["cell_size_m"]
    references=set()
    landmarks=[]
    protected=[]
    entrances=[]
    grounds=[]
    covered=set()
    for e in es:
        references.update(_refs(e))
        tags=e.get("tags",[])
        if any(t in tags for t in ("landmark","quest","gate","protected")) or e["kind"]=="player":
            landmarks.append(e["id"])
        if "protected" in tags:
            protected.append(e["id"])
        if e["kind"]=="blank_ground":
            grounds.append(e["id"])
            if "entrance_xz" in e:
                entrances.append(dict(id=e["id"],xz=e["entrance_xz"],layer=e.get("layer",0)))
        for neighbor in _keys(_box(e),size,e.get("layer",0)):
            if neighbor!=key:
                covered.add(neighbor)
    return dict(sha256=sha,revision=rev,count=len(es),bounds_xz=_bounds(key,size),
                decoration_count=sum(len(e.get("decorations",[])) for e in es),
                references=sorted(references),grounds=grounds,landmarks=landmarks,proxies=sorted(covered),
                protected=protected,entrances=entrances)


def _global_refs(doc):
    ids=set()
    def visit(value):
        if isinstance(value,list):
            for row in value: visit(row)
        elif isinstance(value,dict):
            for field,val in value.items():
                if field in ("entity","target_entity","distance_lt","mover_state","entity_visible") and isinstance(val,str):
                    ids.add(val)
                elif field not in ("variables","hud"):
                    visit(val)
    visit(doc.get("gameplay",{}))
    visit(doc.get("travel_links",[]))
    visit(doc.get("passages",[]))
    return sorted(ids)


def _dependencies(h,store):
    cells=h["cells"]
    refs={eid:store.lookup(eid) for eid in h.get("global_references",[])}
    h["global_dependencies"]=sorted({r[0] for r in refs.values() if r})
    h["missing_references"]=sorted(eid for eid,row in refs.items() if not row)
    deps={k:set() for k in cells}
    for key,row in cells.items():
        for alias in row["references"]:
            r=store.lookup(alias)
            if r and r[0]!=key:
                deps[key].add(r[0])
        for cover in row["proxies"]:
            if cover in cells:
                deps[cover].add(key)
    for key,values in deps.items():
        cells[key]["dependencies"]=sorted(values)


def _update(store,h,changes,preview=False):
    """changes maps each rebuilt cell to all of its new entities."""
    old=store.current()
    rev=h["revision"]
    updated=set()
    indices=set()
    gone=set()
    before={}
    for key in changes:
        if key in old["cells"]:
            before.update({e["id"]:e for e in store.obj(old["cells"][key]["sha256"])["entities"]})
    gone.update(before)
    for key,es in changes.items():
        if not es:
            h["cells"].pop(key,None)
            updated.add(key)
            continue
        sha=store.put(_object(key,es),preview)
        if old["cells"].get(key,{}).get("sha256")!=sha:
            h["cells"][key]=_summary(key,es,h,sha,rev)
            updated.add(key)
        for e in es:
            eid=e["id"]
            gone.discard(eid)
            if e!=before.get(eid):
                indices.add(_bucket(eid))
                store.shard(_bucket(eid))[eid]=[key,rev,e["guid"]]
    for eid in gone:
        indices.add(_bucket(eid))
        store.shard(_bucket(eid)).pop(eid,None)
    _stage("cells")
    for bucket in indices:
        h["index"][bucket]=store.put(store.shard(bucket),preview)
    _dependencies(h,store)
    h["content_sha256"]=_root_digest(h)
    _stage("index")
    return sorted(updated)


def _doc(store,keys=None,history=False,annotate=False):
    h=store.current()
    doc=store.obj(h["globals"])
    rows=[]
    for key in sorted(set(h["cells"]) if keys is None else keys):
        ref=h["cells"].get(key)
        if not ref:
            raise Fault("cell_unknown",tr("Cell missing"),cell=key)
        es=store.obj(ref["sha256"])["entities"]
        if annotate:
            for e in es:
                e.update(cell_id=key,cell_revision=ref["revision"])
        rows.extend(es)
    rows.sort(key=lambda e:e["world_order"])
    doc.update(revision=h["revision"],entities=rows,
               history=[store.obj(sha) for sha in h["history"]] if history else [])
    return doc


def load_world():
    return _doc(Store(),history=True)


def _closure(h,keys):
    reached=set(keys)|set(h.get("global_dependencies",[]))
    todo=list(reached)
    while todo:
        key=todo.pop()
        if key not in h["cells"]:
            raise Fault("cell_unknown",tr("Cell missing"),cell=key)
        new=set(h["cells"][key]["dependencies"])-reached
        reached.update(new)
        todo.extend(new)
    return reached


def bake_scene(cells=None):
    if not enabled():
        return state.load()
    store=Store()
    h=store.current()
    return _doc(store,_closure(h,cells) if cells is not None else None,annotate=True)


def validate_identity(doc):
    uuid.UUID(doc["world_id"])
    if doc["cell_size_m"] not in (64,128,256):
        raise ValueError("invalid partition size")
    order=set()
    guids=set()
    for e in doc["entities"]:
        guid=str(uuid.UUID(e["guid"]))
        idx=e["world_order"]
        if guid in guids or type(idx) is not int or idx<0 or idx in order or "appearance_seed" not in e:
            raise ValueError("invalid or duplicate world identity")
        guids.add(guid)
        order.add(idx)


def _initialize(doc,store,size,world_id):
    doc.update(world_id=world_id,cell_size_m=size,migration_revision=doc["revision"])
    for i,e in enumerate(doc["entities"]):
        assign(doc,e,i)
    state.validate_scene(doc)
    store.head=dict(format=FORMAT,world_id=world_id,cell_size_m=size,revision=doc["revision"],
                    history=[],requests={},index={},cells={},globals=store.put(_globals(doc)))
    h=copy.deepcopy(store.head)
    for i,record in enumerate(doc["history"]):
        h["requests"][record["request_id"]]=i
        h["history"].append(store.put(record))
    h["global_references"]=_global_refs(doc)
    _update(store,h,_partition(doc))
    return h


def enable(cell_size_m=128):
    """Enable sector storage for a fresh project during creation or migration."""
    with state.locked():
        target=root()
        if workspace.SOURCE!=workspace.DEFAULT_SCENE or workspace.PROJECT.get("world") or target.exists():
            raise Fault("world_exists",tr("Initialize only the default scene of an unpartitioned project"),directory=str(target))
        doc=state.load()
        with tempfile.TemporaryDirectory(dir=target.parent,prefix=".sectors-") as tmp:
            stage=Path(tmp)/"World"
            (stage/"objects").mkdir(parents=True)
            store=Store(stage)
            h=_initialize(doc,store,cell_size_m,str(uuid.uuid4()))
            mapping={e["id"]:{k:e[k] for k in ("guid","pick_code","appearance_seed","world_order")}
                     for e in doc["entities"]}
            _atomic(stage/"mapping.json",_encode(dict(world_id=h["world_id"],aliases=mapping,
                    revision=h["revision"],source_sha256=_sha(workspace.SOURCE.read_bytes()))))
            store.publish(h,[],[])
            stage.rename(target)
        spec={**workspace.PROJECT,"world":HEAD}
        _atomic(workspace.MANIFEST,_encode(spec))
        workspace.PROJECT.update(spec)
        return dict(world_id=h["world_id"],world=HEAD,manifest=str(target/"HEAD.json"),
                    revision=h["revision"],content_sha256=h["content_sha256"],cells=len(h["cells"]),
                    entity_count=len(doc["entities"]),mapping=str(target/"mapping.json"))


def _migrate(p):
    if enabled():
        raise Fault("world_exists",tr("World already partitioned"))
    dest=Path(p["directory"]).expanduser().resolve()
    if dest.exists() or dest.is_symlink() or not dest.parent.is_dir():
        raise Fault("invalid_destination",tr("Choose a new project in an existing directory"))
    with tempfile.TemporaryDirectory(dir=dest.parent,prefix=".migrate-") as tmp:
        target=Path(tmp)/"copy"
        (target/"Scenes").mkdir(parents=True)
        with state.locked():
            doc=state.load()
            spec=dict(format="venus.workspace/1",name=workspace.PROJECT["name"],scene="Scenes/main.json")
            if "roles" in workspace.PROJECT:
                spec["roles"]=workspace.PROJECT["roles"]
            _atomic(target/"Venus.venus",_encode(spec))
            _atomic(target/spec["scene"],_encode(doc))
            sources=[(workspace.ROOT/name,name) for name in ("Models","Scripts","Rigs","Animation","Audio")]
            if workspace.LIBRARY != (workspace.HOME/"ArtLibrary").resolve():
                sources.append((workspace.LIBRARY,"ArtLibrary"))
            for src,name in sources:
                if src.exists():
                    if src.is_symlink() or target.is_relative_to(src) or any(f.is_symlink() for f in src.rglob("*")):
                        raise Fault("world_path",tr("Source cannot contain symlinks or destination"),folder=name)
                    shutil.copytree(src,target/name)
        with workspace.use_project(str(target)):
            result=enable(p.get("cell_size_m",128))
        if dest.exists():
            raise Fault("invalid_destination",tr("Destination exists"))
        target.rename(dest)
        state._sync_dir(dest.parent)
    result.update(project=str(dest/"Venus.venus"),manifest=str(dest/HEAD),mapping=str(dest/"World/mapping.json"))
    return result


def _locks():
    path=root()/"locks.json"
    return Store().read(path) if path.exists() else {}


def _role(client):
    roles=workspace.PROJECT.get("roles")
    if roles is None:
        return ROLE["lead"]
    return ROLE.get(roles.get(client,"viewer"),0)


def _allow(client,ids,cells,assets=()):
    if _role(client)<ROLE["author"]:
        raise Fault("world_readonly",tr("Read-only role"),client_id=client)
    locks=_locks()
    conflicts={k:v for k,v in locks.items() if v!=client and (
        (k.startswith("id:") and k[3:] in ids) or (k.startswith("cell:") and k[5:] in cells)
        or (k.startswith("id:") and k[3:] in assets))}
    if conflicts:
        raise Fault("world_locked",tr("Target locked by another client"),locks=conflicts)


def _lock(p):
    with state.locked():
        locks=_locks()
        action=p.get("action","list")
        client=p.get("client_id","local")
        if action!="list":
            keys=["id:"+x for x in p.get("ids",[])]+["cell:"+x for x in p.get("cells",[])]
            if not keys:
                raise Fault("invalid_params",tr("Specify an asset or cell to lock"))
            for cell in p.get("cells",[]): _coord(cell)
            _allow(client,p.get("ids",[]),p.get("cells",[]))
            for key in keys:
                if action=="release":
                    locks.pop(key,None)
                else:
                    locks[key]=client
            _atomic(root()/"locks.json",_encode(locks))
        return dict(locks=locks,client_id=client,revision=Store().current()["revision"])


def _validate_logic(doc):
    if doc.get("passages"):
        from .expedition24 import validate_passages
        validate_passages(doc)
    from . import logic
    report=logic.validate_scene_logic(doc)
    if not report["ok"]:
        raise Fault("world_reference",tr("World rule, script or component failed validation"),errors=report["errors"][:32])
    ids={e["id"] for e in doc["entities"]}
    for e in doc["entities"]:
        missing=_refs(e)-ids
        if missing:
            raise Fault("world_reference",tr("Stale world reference"),id=e["id"],missing=sorted(missing))


def _dirty(h,doc,keys):
    parts=_partition(doc)
    return {k:parts.get(k,[]) for k in set(keys)|parts.keys()
            if k not in parts or h["cells"].get(k,{}).get("sha256")!=state.digest(_object(k,parts[k]))}


def _guard(client,h,store,dirty,changes):
    ids={d["id"] for d in changes}
    assets=set()
    extra=set()
    for d in changes:
        if d["field"]!="$passages":continue
        for gate in (d.get("before") or [])+(d.get("after") or []):
            eid=gate["entity"]
            ids.add(eid)
            row=store.lookup(eid)
            if row:
                extra.add(row[0])
                for e in store.obj(h["cells"][row[0]]["sha256"])["entities"]:
                    if e["id"]==eid and "protected" in e.get("tags",[]) and _role(client)<ROLE["lead"]:
                        raise Fault("world_protected",tr("Protected entrances require owner access"),id=eid)
    for key,es in dirty.items():
        before=store.obj(h["cells"][key]["sha256"])["entities"] if key in h["cells"] else []
        for e in before+es:
            if e["id"] in ids:
                if "protected" in e.get("tags",[]) and _role(client)<ROLE["lead"]:
                    raise Fault("world_protected",tr("Protected objects require owner access"),id=e["id"])
                if e.get("asset",{}).get("id"):
                    assets.add(e["asset"]["id"])
    _allow(client,ids,set(dirty)|extra,assets)


def _commit(store,h,record,old_scripts,new_scripts):
    h["parent"]=state.digest(store.current())
    h["requests"][record["request_id"]]=len(h["history"])
    h["history"].append(store.put(record))
    store.publish(h,old_scripts,new_scripts)


def save_world(doc,old_scripts):
    store=Store()
    old=store.current()
    if doc["revision"]!=old["revision"]+1 or doc.get("world_id")!=old["world_id"]:
        raise Fault("revision_conflict",tr("World revision changed"))
    _validate_logic(doc)
    record=doc["history"][-1]
    receipt=record["receipt"]
    dirty=_dirty(old,doc,old["cells"])
    _guard("local",old,store,dirty,receipt["changes"])
    h=copy.deepcopy(old)
    h.update(revision=doc["revision"],globals=store.put(_globals(doc)))
    h["global_references"]=_global_refs(doc)
    receipt["dirty_cells"]=_update(store,h,dirty)
    if receipt["content_sha256"]!=h["content_sha256"]:
        raise Fault("world_corrupt",tr("Saved world differs from candidate hash"))
    _commit(store,h,record,old_scripts,doc.get("gameplay",{}).get("scripts",[]))


def _world_brush(doc,stamps,layer):
    by_ground={}
    tiles=[e for e in doc["entities"] if e["kind"]=="blank_ground" and e.get("layer",0)==layer]
    for s in stamps:
        t=s["type"]
        if t=="noise":
            bounds=None
        elif t in ("ridge","valley","flatten_path"):
            pts=s.get("points_xz")
            if not pts:
                raise Fault("invalid_params",tr("Roads and ridges need path points"))
            w=s.get("width_m",3 if t=="flatten_path" else 8)/2
            if t=="flatten_path":
                w+=s.get("blend_m",2.5)
            bounds=[min(p[0] for p in pts)-w,min(p[1] for p in pts)-w,
                    max(p[0] for p in pts)+w,max(p[1] for p in pts)+w]
        else:
            if "center_xz" not in s:
                raise Fault("invalid_params",tr("Brush center required"))
            x,z=s["center_xz"]
            r=s.get("radius_m",6 if t=="flatten" else 8)
            if t=="flatten":
                r+=s.get("blend_m",3)
            bounds=[x-r,z-r,x+r,z+r]
        hit=False
        for e in tiles:
            if bounds is not None and not _intersects(_box(e),bounds):
                continue
            hit=True
            cx,cz=_position(e)
            local=copy.deepcopy(s)
            if "center_xz" in s:
                local["center_xz"]=[s["center_xz"][0]-cx,s["center_xz"][1]-cz]
            if "points_xz" in s:
                local["points_xz"]=[[x-cx,z-cz] for x,z in s["points_xz"]]
            if s.get("target_y_m") is not None:
                local["target_y_m"]-=e.get("offset_m",[0,0,0])[1]
            if t=="noise":
                local["origin_xz"]=[cx,cz]
            by_ground.setdefault(e["id"],[]).append(local)
        if not hit:
            raise Fault("cell_unknown",tr("Brush misses known terrain"),bounds_xz=bounds,layer=layer)
    return [dict(op="terrain_sculpt",id=eid,mode="append",stamps=items) for eid,items in by_ground.items()]


def _conflicts(store,p):
    h=store.current()
    base=p["base_revision"]
    stale=base!=h["revision"]
    reads=p.get("read_versions",{})
    cells=p.get("cell_versions",{})
    if base>h["revision"] or stale and not (reads or cells):
        raise Fault("revision_conflict",tr("Base revision mismatch"),current_revision=h["revision"])
    issues=[]
    for eid,expected in reads.items():
        row=store.lookup(eid)
        if not row or row[1]!=expected or expected>base:
            fields=[op.get("field",op["op"]) for op in p.get("operations",[]) if op.get("id")==eid]
            issues.append(dict(id=eid,fields=fields,expected=expected,actual=row[1] if row else None))
    for key,expected in cells.items():
        actual=h["cells"].get(key,{}).get("revision")
        if actual!=expected or expected>base:
            issues.append(dict(cell=key,expected=expected,actual=actual))
    if issues:
        raise Fault("revision_conflict",tr("Read object or cell changed"),conflicts=issues,current_revision=h["revision"])
    return stale


def _create_tiles(doc,tiles):
    if not tiles: return []
    changes=[]
    size=doc["cell_size_m"]
    entities={e["id"]:e for e in doc["entities"]}
    occupied={_owner(e,size) for e in entities.values() if e["kind"]=="blank_ground"}
    for t in tiles:
        key=t["cell_id"]
        x,z,level=_coord(key)
        eid=t["id"]
        if key in occupied or eid in entities or not state.valid_entity_id(eid):
            raise Fault("world_tile_conflict",tr("Terrain cell or alias already exists"),cell=key,id=eid)
        at=[(x+.5)*size,(z+.5)*size]
        spec=dict(size_m=[size,size],resolution=t.get("resolution",64),
                  base_y_m=t.get("base_y_m",level*16),stamps=[])
        tile=dict(id=eid,kind="blank_ground",name=t.get("name",eid),at=at,layer=level,
                  tags=["ground","walkable"],terrain=spec,pick_code=state.allocate_pick_code(entities),
                  material=dict(base_color="#86927B",roughness=.9))
        if "entrance_xz" in t:
            if not all(abs(a-b)<=size/2 for a,b in zip(t["entrance_xz"],at)):
                raise Fault("invalid_params",tr("Place entrance inside its floor cell"),cell=key)
            tile["entrance_xz"]=t["entrance_xz"]
        changes.extend(state.asset_change(doc,eid,"$entity",dict(entity=tile,index=len(doc["entities"]))))
        entities[eid]=tile
        occupied.add(key)
    return changes


def _edits(store,p,revert):
    h=store.current()
    operations=list(p.get("operations",[]))
    ids={op.get("id") for op in operations}
    # Only leaf transforms and simple material edits can skip the global
    # validation pass. They cannot allocate IDs or change references.
    local=bool(operations) and "passages" not in p and not p.get("tiles") and not revert and not p.get("world_stamps") and all(
        op["op"] in ("translate","rotate") or
        (op["op"]=="set" and op["field"].startswith(("material.","transform.")))
        for op in operations)
    local=local and not ids.intersection(ref for row in h["cells"].values() for ref in row["references"])
    local=local and all(eid and store.lookup(eid) for eid in ids)
    if local:
        keys={store.lookup(eid)[0] for eid in ids}
        doc=_doc(store,keys)
        local=not any(e.get("parent") for e in doc["entities"])
    if not local:
        keys=set(h["cells"])
        doc=_doc(store,history=revert)
    if not revert:
        # The manifest authenticates immutable log entries, so don't decode
        # every historical change for a request that doesn't need to undo.
        doc["history"]=[None]*h["revision"]
    old_scripts=doc.get("gameplay",{}).get("scripts",[])
    if revert:
        target=p["to_revision"]
        changes=state.undo_changes(doc,target)
        # Reconstruct byte-identical original values including omitted defaults
        # and IDs. Use undo_changes above to retain the interoperable change log.
        prev=h
        while prev["revision"]>target:
            prev=store.obj(prev["parent"])
        snapshot=Store()
        snapshot.head=prev
        prior=_doc(snapshot)
        store.read_bytes+=snapshot.read_bytes
        prior.update(revision=h["revision"],history=doc["history"])
        doc=prior
    else:
        if "atlas_changes" in p:
            from .atlas30 import rewrite
            changes=rewrite(doc,p)
        elif "story" in p:
            from .story25 import rewrite
            changes=rewrite(doc,p["story"])
        else:
            changes=_create_tiles(doc,p.get("tiles",[]))
        if p.get("world_stamps"):
            operations+=_world_brush(doc,p["world_stamps"],p.get("layer",0))
        if "passages" in p:
            changes.extend(state.asset_change(doc,"$passages","$passages",p["passages"] or None))
        if not operations and not changes:
            raise Fault("invalid_params",tr("Provide operations, tiles or world_stamps"))
        other=state.apply_changes(doc,operations) if operations else []
        if "layer" in p:
            for change in other:
                if change["field"]=="$entity" and change["before"] is None and change["after"]:
                    change["after"]["entity"]["layer"]=p["layer"]
                    idx=change["after"]["index"]
                    if idx>=len(doc["entities"]) or doc["entities"][idx]["id"]!=change["id"]:
                        raise Fault("invalid_params",tr("Create layered objects after other additions and removals"),id=change["id"])
                    doc["entities"][idx]["layer"]=p["layer"]
        changes.extend(other)
    if not changes:
        raise Fault("no_change",tr("World unchanged"))
    if local:
        # A migrating object enters the destination without replacing any
        # pre-existing occupants there. Both objects are published together.
        incoming=set(_partition(doc)) & h["cells"].keys()-keys
        if incoming:
            doc["entities"].extend(_doc(store,incoming)["entities"])
            keys.update(incoming)
            if any(e.get("parent") for e in doc["entities"]):
                doc=_doc(store)
                doc["history"]=[None]*h["revision"]
                changes=state.apply_changes(doc,operations)
                keys=set(h["cells"])
                local=False
    state.validate_scene(doc)
    if not local:
        _validate_logic(doc)
    return doc,changes,_dirty(h,doc,keys),old_scripts,local


def _patch(method,p,*,story_proof=None):
    started=time.perf_counter()
    preview=p.get("dry_run",False)
    key=p["request_id"]
    signature=state.digest([method,{k:v for k,v in p.items() if k!="dry_run"}])
    with state.locked():
        store=Store()
        old=store.current()
        if key in old["requests"]:
            record=store.obj(old["history"][old["requests"][key]])
            if record["signature"]!=signature:
                raise Fault("request_id_conflict",tr("Request ID used for another commit"),request_id=key)
            return dict(record["receipt"],replayed=True,current_revision=old["revision"])
        rebase=_conflicts(store,p)
        doc,changes,dirty,old_scripts,local=_edits(store,p,method=="world.revert")
        if rebase:
            if local:
                undeclared=[d["id"] for d in changes if d["id"] not in p.get("read_versions",{}) and
                            store.lookup(d["id"])[0] not in p.get("cell_versions",{})]
                arrivals=set(dirty)-{store.lookup(d["id"])[0] for d in changes}
                undeclared.extend(sorted(arrivals-p.get("cell_versions",{}).keys()))
            elif p.get("world_stamps") and not p.get("operations") and not p.get("tiles"):
                undeclared=sorted(set(dirty)-p.get("cell_versions",{}).keys())
            else:
                undeclared=["global"]
            if undeclared:
                raise Fault("revision_conflict",tr("Merge needs a complete read set or latest revision"),missing=undeclared)
        client=p.get("client_id","local")
        _guard(client,old,store,dirty,changes)
        h=copy.deepcopy(old)
        h["revision"]+=1
        h["globals"]=store.put(_globals(doc),preview)
        h["global_references"]=_global_refs(doc)
        changed=_update(store,h,dirty,preview)
        if sum(v["count"] for v in h["cells"].values())>MAX_ENTITIES:
            raise Fault("scene_full",tr("World entity limit exceeded"))
        if "expected_sha256" in p and p["expected_sha256"]!=h["content_sha256"]:
            raise Fault("preview_mismatch",tr("Preview differs from candidate. Commit canceled."),actual=h["content_sha256"])
        dependencies=sorted(k for k,v in h["cells"].items() if k not in dirty and
                            (set(v["dependencies"])|set(old["cells"].get(k,{}).get("dependencies",[]))) & dirty.keys())
        receipt=dict(method=method,request_id=key,client_id=client,world_id=h["world_id"],
                     base_revision=old["revision"],revision=old["revision"] if preview else h["revision"],
                     dry_run=preview,changes=changes,dirty_cells=changed,dependencies=dependencies,rebased=rebase,
                     content_sha256=h["content_sha256"],affected_cameras=[c["id"] for c in state.cameras(doc)],
                     read_versions=p.get("read_versions",{}),cell_versions=p.get("cell_versions",{}),
                     write_ids=sorted({d["id"] for d in changes}))
        if method in ("story.revise","atlas.revise"):
            if not story_proof or story_proof["content_sha256"]!=h["content_sha256"] or not story_proof["verified"]:
                raise Fault("story_proof_mismatch",tr("Task differs from verified candidate"))
            receipt["proofs"]=story_proof["proofs"]
        if method=="world.revert":
            receipt["restores_revision"]=p["to_revision"]
        new_scripts=doc.get("gameplay",{}).get("scripts",[])
        if preview:
            with state._script_transaction(old_scripts,new_scripts,preview=True):
                pass
        else:
            _commit(store,h,dict(request_id=key,signature=signature,receipt=receipt),old_scripts,new_scripts)
        receipt["metrics"]=dict(read_bytes=store.read_bytes,write_bytes=store.write_bytes,
                                rebuilt_cells=len(changed),validation="local" if local else "global",
                                elapsed_ms=round(1000*(time.perf_counter()-started),3))
        return receipt


class _Projection(Store):
    """On-demand read compatibility for a v1 project. No files created."""
    def __init__(self):
        super().__init__()
        self.memory={}
        doc=state.load()
        legacy_hash=state.content_hash(doc)
        world_id=doc.get("world_id") or str(uuid.uuid5(uuid.NAMESPACE_URL,str(workspace.MANIFEST)+"#"+doc["id"]))
        self.head=_initialize(doc,self,doc.get("cell_size_m",128),world_id)
        self.head["content_sha256"]=legacy_hash

    def put(self,value,preview=False):
        digest=state.digest(value)
        self.memory[digest]=value
        return digest

    def obj(self,sha):
        return self.memory[sha]


def _selection(h,p):
    size=h["cell_size_m"]
    keys={k for k in h["cells"] if "layer" not in p or _coord(k)[2]==p["layer"]}
    unknown=set()
    if "cells" in p:
        for key in p["cells"]: _coord(key)
        unknown.update(set(p["cells"])-h["cells"].keys())
        keys.intersection_update(p["cells"])
    if "bounds_xz" in p:
        requested=set(_keys(p["bounds_xz"],size,p.get("layer",0)))
        unknown.update(requested-h["cells"].keys())
        keys={k for k in keys if k in requested or set(h["cells"][k]["proxies"]) & requested}
    return sorted(keys,key=_coord),sorted(unknown,key=_coord)


def _status(h):
    return dict(world_id=h["world_id"],revision=h["revision"],cell_size_m=h["cell_size_m"],
                content_sha256=h["content_sha256"],partitioned=enabled(),cell_count=len(h["cells"]),
                entity_count=sum(row["count"] for row in h["cells"].values()),
                decoration_count=sum(row["decoration_count"] for row in h["cells"].values()))


def _summary_query(method,p):
    store=Store() if enabled() else _Projection()
    h=store.current()
    keys,unknown=_selection(h,p)
    result=dict(**_status(h),unknown_cells=unknown,coverage="partial" if unknown else "complete",units="m",
                global_dependencies=h.get("global_dependencies",[]),
                missing_dependencies=sorted(set(h.get("missing_references",[]))|
                    {eid for k in keys for eid in h["cells"][k]["references"] if not store.lookup(eid)}))
    if method=="world.summary":
        result["cells"]=[]
        for key in keys:
            x,z,layer=_coord(key)
            adjacent=[_cell(x+dx,z+dz,layer) for dx,dz in [(1,0),(0,1),(-1,0),(0,-1)]]
            result["cells"].append(dict(id=key,**h["cells"][key],
                                       neighbors=[k for k in adjacent if k in h["cells"]]))
        return result
    limit=p.get("limit",128)
    token=state.digest([h["world_id"],h["revision"],h["content_sha256"],
                        {k:v for k,v in p.items() if k!="cursor"}])
    offset=0
    if p.get("cursor"):
        prefix,_,n=p["cursor"].partition(":")
        if prefix!=token or not n.isdigit() or len(n)>12:
            raise Fault("cursor_expired",tr("Restart pagination at current revision"),revision=h["revision"])
        offset=int(n)
    ids=set(p.get("ids",[]))
    guids=set(p.get("guids",[]))
    if ids:
        owners={row[0] for eid in ids if (row:=store.lookup(eid))}
        keys=[k for k in keys if k in owners]
        result["missing_ids"]=sorted(eid for eid in ids if not store.lookup(eid))
    items=[]
    found=0
    result.update(next_cursor=None,items=items)
    filtered=any(k in p for k in ("ids","guids","tag","kind","bounds_xz"))
    for key in keys:
        row=h["cells"][key]
        if not filtered and found+row["count"]<=offset:
            found+=row["count"]
            continue
        for e in store.obj(row["sha256"])["entities"]:
            if (ids and e["id"] not in ids or guids and e["guid"] not in guids or
                    "tag" in p and p["tag"] not in e["tags"] or "kind" in p and e["kind"]!=p["kind"] or
                    "bounds_xz" in p and not _intersects(_box(e),p["bounds_xz"])):
                continue
            if found>=offset+limit:
                result["next_cursor"]=token+":"+str(found)
                break
            if found>=offset:
                if p.get("detail")=="full":
                    item=dict(e)
                else:
                    item={k:e[k] for k in ("guid","id","kind","name","tags","pick_code","appearance_seed")}
                    item.update(position_xz_m=list(_position(e)),bounds_xz=_box(e),
                                decoration_count=len(e.get("decorations",[])))
                item.update(version=store.lookup(e["id"])[1],cell_id=key,cell_revision=row["revision"])
                items.append(item)
            found+=1
        if result["next_cursor"]: break
    result.update(read_bytes=store.read_bytes,count=len(items))
    return result


def _write_once(path,raw):
    dest=Path(path).expanduser().absolute()
    if not dest.parent.is_dir() or dest.is_symlink() or dest.exists():
        raise Fault("invalid_destination",tr("Choose a new file path"))
    if enabled() and dest.resolve().is_relative_to(root()):
        raise Fault("invalid_destination",tr("Export outside partition storage"))
    with tempfile.TemporaryDirectory(dir=dest.parent,prefix=".export-") as tmp:
        source=Path(tmp)/"data"
        _atomic(source,raw)
        try:
            os.link(source,dest)
        except FileExistsError as error:
            raise Fault("invalid_destination",tr("File exists")) from error
        state._sync_dir(dest.parent)
    return str(dest)


def _baked_blocks(store,selected):
    # Each cache entry is addressed by the authoring sector AND the current
    # dependencies. A distant edit does not invalidate unrelated local bakes.
    cache=store.path/"cache"
    if cache.is_symlink():
        raise Fault("world_path",tr("Symlinked bake directory"))
    cache.mkdir(exist_ok=True)
    h=store.current()
    blocks=[]
    for key in sorted(selected):
        row=h["cells"][key]
        deps={k:h["cells"][k]["sha256"] for k in row["dependencies"]}
        cache_key=state.digest(["venus.bake/1",key,row["sha256"],deps])
        path=cache/(cache_key+".json")
        if path.is_symlink():
            raise Fault("world_path",tr("Symlinked bake cache"))
        existing=False
        if path.exists():
            try:
                old=store.read(path)
                existing=(old["key"]==cache_key and old["sha256"]==state.digest(old["payload"]))
            except (Fault,TypeError,KeyError):
                pass
        if not existing:
            block=store.obj(row["sha256"])
            data=dict(terrain=[],roads=[],instances=[],collisions=[],landmarks=[],dependencies=deps)
            for e in block["entities"]:
                tag=e["guid"]
                extents=_box(e)
                if e["kind"]=="blank_ground":
                    data["terrain"].append([tag,extents,e.get("terrain",{})])
                if e["kind"]=="path":
                    data["roads"].append([tag,e["path"]])
                if e["id"] in row["landmarks"]:
                    data["landmarks"].append([tag,list(_position(e))])
                if e.get("collision",{}).get("mode")!="none":
                    data["collisions"].append([tag,extents,state.effective_collision(e)])
                if e.get("decorations"):
                    data["instances"].append([tag,e["decorations"]])
            old=dict(key=cache_key,payload=data,sha256=state.digest(data))
            _atomic(path,_encode(old))
        blocks.append(dict(id=key,sha256=old["sha256"],cache_key=cache_key,reused=existing))
    return blocks


def _bake(p):
    store=Store()
    h=store.current()
    keys,unknown=_selection(h,p)
    if unknown:
        raise Fault("cell_unknown",tr("Bake area contains unknown cells"),unknown_cells=unknown)
    selected=_closure(h,keys)
    doc=_doc(store,selected)
    # A bake is an independent immutable baseline, not a re-opened transaction log.
    doc.update(migration_revision=0,revision=0,history=[],baked_from_revision=h["revision"])
    if "layer" in p:
        doc["surface_layer"]=p["layer"]
    state.validate_scene(doc)
    _validate_logic(doc)
    raw=_encode(doc)
    result=dict(**_status(h),sha256=_sha(raw),baked_count=len(doc["entities"]),blocks=_baked_blocks(store,selected),
                cells=sorted(selected),dependencies=sorted(selected-set(keys)))
    if "output" in p:
        result["output"]=_write_once(p["output"],raw)
    if p.get("include_entities"):
        result["scene"]=doc
    return result


def _exchange(p):
    from . import api
    world_id=Store().current()["world_id"]
    if p["action"]=="export":
        if not p.get("patch"):
            raise Fault("invalid_params",tr("Export needs patch"))
        patch=p["patch"]
        _patch("world.patch",dict(patch,dry_run=True))
        payload=dict(format="venus.world.patch/1",world_id=world_id,patch=patch)
        sha=state.digest(payload)
        return dict(path=_write_once(p["path"],_encode(dict(payload,sha256=sha))),sha256=sha)
    path=Path(p["path"]).expanduser()
    if not path.is_file() or path.stat().st_size>32*1024*1024:
        raise Fault("invalid_params",tr("Patch missing or larger than 32 MiB"))
    payload=Store().read(path)
    if (not isinstance(payload,dict) or payload.get("world_id")!=world_id or
            payload.get("format")!="venus.world.patch/1" or payload.pop("sha256",None)!=state.digest(payload)):
        raise Fault("world_corrupt",tr("Patch hash or world mismatch"))
    patch=payload.get("patch")
    api.validate(patch,api.TOOLS["world.exchange"][1]["properties"]["patch"])
    return _patch("world.patch",dict(patch,client_id=p.get("client_id","local"),dry_run=p.get("dry_run",True)))


_STREAMS=OrderedDict()
_STREAM_LOCK=threading.RLock()


def _stream(p):
    store=Store()
    h=store.current()
    session=(str(store.path),h["world_id"],p.get("session","default"))
    with _STREAM_LOCK:
        prior=_STREAMS.get(session,{})
        if p.get("close"):
            _STREAMS.pop(session,None)
            return dict(closed=True,unloaded=sorted(prior))
        if "center_xz" not in p:
            raise Fault("invalid_params",tr("Prefetch needs center_xz"))
        size=h["cell_size_m"]
        x,z=p["center_xz"]
        layer=p.get("layer",0)
        center=_cell(math.floor(x/size),math.floor(z/size),layer)
        dx,dz=p.get("direction_xz",[0,0])
        norm=math.hypot(dx,dz)
        if norm: dx,dz=dx/norm,dz/norm
        def priority(key):
            a,b,_=_coord(key)
            u,v=a+.5-x/size,b+.5-z/size
            return (math.hypot(u,v)-.45*(dx*u+dz*v),key)
        def dependencies(key):
            # Hard entity references must stay resident. A geometric overlap
            # only pins the covering owner once, not an entire line of trees.
            found={key}
            todo=[key]
            while todo:
                ref=todo.pop()
                for eid in h["cells"][ref]["references"]:
                    row=store.lookup(eid)
                    if row and row[0] not in found:
                        found.add(row[0])
                        todo.append(row[0])
            return found
        max_cells=p.get("max_cells",9)
        max_bytes=p.get("max_bytes",64*1024*1024)
        pinned=set(p.get("pin_cells",[]))|set(h.get("global_dependencies",[]))
        if center in h["cells"]:
            pinned.add(center)
        for key in pinned:
            if key not in h["cells"]:
                raise Fault("cell_unknown",tr("Cannot pin unknown cell"),cell=key)
        order=sorted(pinned)+sorted((k for k in h["cells"] if k not in pinned and _coord(k)[2]==layer),key=priority)
        selected=set()
        used=0
        for key in order:
            if key in selected:
                continue
            group=dependencies(key)-selected
            size_bytes=sum((store.path/"objects"/(h["cells"][k]["sha256"]+".json")).stat().st_size for k in group)
            if used+size_bytes>max_bytes or len(group)+len(selected)>max_cells:
                if key in pinned:
                    raise Fault("stream_budget",tr("Pinned cells and dependencies exceed budget"),required=sorted(group|selected))
                if len(selected)==max_cells: break
                continue
            used+=size_bytes
            selected.update(group)
        cache={k:prior[k] for k in selected if k in prior and prior[k][0]==h["cells"][k]["sha256"]}
        needed=sorted(selected-cache.keys(),key=priority)
        # Do not evict on partial I/O failure. The last valid window remains
        # available until every new object has passed its content check.
        def read(key):
            sha=h["cells"][key]["sha256"]
            return key,(sha,store.obj(sha))
        if needed:
            with ThreadPoolExecutor(max_workers=min(len(needed),4)) as pool:
                cache.update(pool.map(read,needed))
        _STREAMS[session]=cache
        _STREAMS.move_to_end(session)
        while len(_STREAMS)>16: _STREAMS.popitem(last=False)
        result=dict(**_status(h),center_cell=center,pinned=sorted(pinned),loaded=needed,
                    resident=sorted(cache),unloaded=sorted(prior.keys()-cache.keys()),
                    unknown_cells=[] if center in cache else [center],resident_json_bytes=used)
        if p.get("include_entities"):
            result["entities"]=sorted((copy.deepcopy(e) for _,obj in cache.values() for e in obj["entities"]),
                                      key=lambda e:e["world_order"])
        return result


def dispatch(name,params):
    if name=="world.migrate":
        return _migrate(params)
    if not getattr(state._lock_state,"owned",False) and state._journal().exists():
        with state.locked():
            pass
    if name in ("world.summary","world.query"):
        return _summary_query(name,params)
    if not enabled():
        raise Fault("world_required",tr("Create a partitioned copy with world.migrate"))
    if name in ("world.patch","world.revert"):
        return _patch(name,params)
    return {"world.checkpoint":_checkpoint,"world.lock":_lock,"world.stream":_stream,"world.bake":_bake,"world.exchange":_exchange}[name](params)


def _checkpoint(p):
    """Validate/convert F5 data without writing to the active user slot."""
    path=Path(p["path"]).expanduser()
    fallback=path.with_name(path.name+".previous")
    source=fallback if p.get("use_previous") else path
    alternate=path if p.get("use_previous") else fallback
    hint=str(alternate) if alternate.is_file() else None
    if source.is_symlink() or not source.is_file() or source.stat().st_size>64*1024*1024:
        raise Fault("checkpoint_missing",tr("No save to check. Original preserved."),alternative=hint)
    store=Store()
    h=store.current()
    doc=store.obj(h["globals"])
    legacy=f'{doc["id"]}-{doc["name"]}-{doc.get("seed",7241)}'
    key=doc.get("adventure",{}).get("story_key")
    identity=h["world_id"]+("#story="+key if key else "")
    raw=source.read_bytes()
    try:
        data=json.loads(raw,parse_constant=state._invalid_constant)
        if not isinstance(data,dict):raise ValueError("invalid checkpoint")
        layer=data.get("surface_layer",0)
        if type(layer) is not int or not -32<=layer<=32:
            raise ValueError("invalid surface layer")
        if layer and not any(_coord(k)[2]==layer and v.get("grounds") for k,v in h["cells"].items()):
            raise ValueError("unknown surface layer")
        if data["format"]!="venus.save/1" or data["world"] not in ((identity,) if key else (legacy,identity)):
            raise ValueError("world")
        migrating=data["world"]==legacy
        if not isinstance(data["delta"],dict) or not state.valid_vec3(data["player"]["position"],-99999,99999):
            raise ValueError("actor")
        if type(data.get("revision",0)) is not int or data.get("revision",0)>h["revision"]:
            raise ValueError("newer world revision")
        aliases=store.read(store.path/"mapping.json")
        if aliases["world_id"]!=h["world_id"]:
            raise ValueError("mapping")
        original=aliases["aliases"]
        entities=_doc(store)["entities"]
        live={e["guid"]:e["id"] for e in entities}
        converted={}
        for key,row in data["delta"].items():
            guid=original[key]["guid"] if migrating and key in original else key
            if guid not in live or guid in converted or not isinstance(row,dict):
                raise ValueError("stale identity "+str(key))
            for field in ("position","rotation"):
                if field in row and not state.valid_vec3(row[field]):
                    raise ValueError("invalid "+field)
            converted[guid]=row
        for field in ("collected","triggers","inside","used","movers"):
            values=data.get(field,{} if field=="movers" else [])
            if not isinstance(values,dict if field=="movers" else list):
                raise ValueError(field)
            for alias in values:
                row=store.lookup(alias)
                if not row or (migrating and original[alias]["guid"]!=row[2]):
                    raise ValueError("unresolved alias "+alias)
        if doc.get("passages"):
            states=data.get("layer_states")
            by_layer={}
            for e in entities:by_layer.setdefault(e.get("layer",0),{})[e["guid"]]=e["id"]
            if migrating or not isinstance(states,dict) or str(layer) in states:
                raise ValueError("journey")
            for key,local in [*states.items(),(str(layer),data)]:
                level=int(key)
                if (str(level)!=key or level not in by_layer or not isinstance(local,dict)
                        or not isinstance(local.get("delta"),dict)
                        or not any(e["kind"]=="blank_ground" and e.get("layer",0)==level for e in entities)):
                    raise ValueError("journey layer")
                for guid,change in local["delta"].items():
                    if guid not in by_layer[level] or not isinstance(change,dict):raise ValueError("journey guid")
                    for field in ("position","rotation"):
                        if field in change and not state.valid_vec3(change[field],-99999,99999):raise ValueError(field)
                ids=set(by_layer[level].values())
                for field in ("used","movers","triggers","inside","collected"):
                    if not isinstance(local.get(field,{} if field=="movers" else []),dict if field=="movers" else list):
                        raise ValueError(field)
                    if set(local.get(field,[]))-ids:raise ValueError("journey alias")
        elif "layer_states" in data:
            raise ValueError("world is no longer connected")
        data.update(world=identity,delta=converted)
        encoded=_encode(data)
    except (ValueError,TypeError,KeyError,RecursionError,OverflowError) as error:
        raise Fault("checkpoint_incompatible",tr("Incompatible save. Original preserved."),
                    reason=str(error),alternative=hint,revision=h["revision"],
                    recovery_hint=tr("Try .previous or restore with the original project version and save again.")) from error
    slot=identity+("#journey" if doc.get("passages") else f"#layer={layer}" if layer else "")
    result=dict(compatible=True,migrated=migrating,source=str(source),source_sha256=_sha(raw),surface_layer=layer,
                world_id=h["world_id"],world_revision=h["revision"],save_revision=data.get("revision",0),
                delta_count=len(converted),alternative=hint,sha256=_sha(encoded),
                slot_name=_sha(slot.encode())+".json")
    if "output" in p:
        result["output"]=_write_once(p["output"],encoded)
    return result


def frame_identities(doc):
    """Return derived partition versions without changing save/hash payloads."""
    if not doc.get("world_id"):
        return {}
    h=None
    if enabled():
        store=Store()
        current=store.current()
        if current["world_id"]==doc["world_id"]:
            while current["revision"]>doc["revision"] and "parent" in current:
                current=store.obj(current["parent"])
            if current["revision"]==doc["revision"]:
                h=current
    result={}
    for key,rows in _partition(doc).items():
        prior=h["cells"].get(key) if h else None
        if prior and state.digest(_object(key,rows))==prior["sha256"]:
            rev=prior["revision"]
        else:
            # A candidate preview has no committed cell revision of its own.
            rev=doc["revision"]+(1 if h else 0)
        for e in rows:
            result[e["id"]]=dict(cell_id=key,cell_revision=rev)
    return result
