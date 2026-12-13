"""Private, content-checked checkpoints for an authoring task.

Only a caller on the trusted host can create a run. The tool broker knows
one run identifier and cannot choose a project, file location or environment.
"""
from .i18n import tr
import fcntl
import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path
import re
import tempfile
import time

from . import state, workspace
from .state import Fault, digest

RUN = re.compile("c_[0-9a-f]{24}")
SECRET = re.compile(r"(?i)(?:sk-[a-z0-9_-]{15,}|bearer\s+\S{8,}|(?:api[_-]?key|access[_-]?token|authorization|password|secret)\s*[:=]\s*\S+)")
PRIVATE_FIELDS = {"api_key", "apikey", "access_token", "authorization", "password", "secret", "credentials"}


def guard(value):
    if isinstance(value, dict):
        for name, v in value.items():
            if name.lower() in PRIVATE_FIELDS:
                raise Fault("creation_secret", tr("Keep credentials out of briefs"))
            guard(name)
            guard(v)
    elif isinstance(value, list):
        for v in value:
            guard(v)
    elif isinstance(value, str) and (SECRET.search(value) or "\x00" in value):
        raise Fault("creation_secret", tr("Credentials and control characters are prohibited"))


def clean(path, base=None):
    if path.is_symlink() or path.resolve() != path or (base and not path.is_relative_to(base)):
        raise Fault("creation_path", tr("Use a validated session folder"))
    return path


def project_key():
    return digest([str(workspace.MANIFEST),str(workspace.SOURCE)])


def root():
    default = Path.home() / "Library/Application Support/Venus Engine"
    base = Path(os.environ.get("VENUS_SETTINGS_DIR", default)).expanduser().resolve()
    path = base / "Creation23" / project_key()
    if path.is_relative_to(workspace.ROOT):
        raise Fault("creation_path",tr("Keep sessions outside the main project"))
    return clean(path)


def folder(run):
    if not isinstance(run,str) or not RUN.fullmatch(run):
        raise Fault("creation_id",tr("Invalid creation session ID"))
    return clean(root()/run)


@contextmanager
def locked(path, create=False):
    if create:
        path.mkdir(mode=0o700,parents=True,exist_ok=True)
    if not path.is_dir():
        raise Fault("creation_missing",tr("Session missing for this project"))
    with os.fdopen(os.open(clean(path/".lock"),os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600),"r+b") as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        yield


def save_file(path,data):
    fd,name=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf8") as stream:
            json.dump(data,stream,ensure_ascii=False,allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name,clean(path))
    finally:
        Path(name).unlink(missing_ok=True)


def save(path,row):
    row["updated"]=time.time()
    save_file(path/"checkpoint.json",{"record":row,"sha256":digest(row)})


def read(path):
    data=clean(path/"checkpoint.json")
    if not data.is_file():
        raise Fault("creation_missing",tr("Session missing for this project"))
    try:
        envelope=json.loads(data.read_bytes())
        row=envelope["record"]
        if row["run_id"]!=path.name or row["project_key"]!=project_key() or digest(row)!=envelope["sha256"]:
            raise ValueError("checkpoint")
        return row
    except (KeyError,ValueError,TypeError) as err:
        raise Fault("creation_damaged",tr("Damaged checkpoint")) from err


def stage(path,row):
    return clean(path/("workspace-"+str(row["generation"])),path)


def snapshot(path,row,doc):
    from .distribution import copy_tree
    protected=set(row["request"].get("protect_ids",[]))
    ids={e["id"] for e in doc["entities"]}
    if not protected.issubset(ids):
        raise Fault("creation_protected",tr("Protected object missing"),ids=sorted(protected-ids))
    dest=stage(path,row)
    with tempfile.TemporaryDirectory(dir=path,prefix=".stage-") as temp:
        work=Path(temp)/"work"
        (work/"Scenes").mkdir(parents=True)
        for name in ("Scripts","Models"):
            src=clean(workspace.ROOT/name)
            if src.is_dir():
                for entry in src.rglob("*"):
                    if entry.is_symlink() or not (entry.is_file() or entry.is_dir()):
                        raise Fault("creation_path",tr("Remove aliases and special files from project assets"))
                copy_tree(src,work/name)
        save_file(work/"Venus.venus",{"name":"Draft","format":"venus.workspace/1","scene":"Scenes/main.json"})
        save_file(work/"Scenes/main.json",doc)
        work.rename(dest)
    protected.update(e["id"] for e in doc["entities"] if e["kind"] in ("player","traveler")
                     or e.get("locked") or e.get("asset",{}).get("locked") or set(e.get("tags",[])) & {"locked","protected"})
    row.update(base_revision=doc["revision"],base_sha256=state.content_hash(doc),
               protected=sorted(protected),generated={},requests={},attempts={},cancelled=[],
               source={"entities":len(ids),"layout":doc.get("layout"),"units":"m",
                       "players":[e["id"] for e in doc["entities"] if e["kind"] in ("player","traveler")],
                       "bounds_xz":row["request"].get("bounds_xz")})
    if row["engine_version"] in ("2.3.0","2.4.0","2.5.0","3.0.0"):
        from . import world23
        summary=world23.dispatch("world.summary",{"bounds_xz":row["request"]["bounds_xz"]}
                                 if "bounds_xz" in row["request"] else {})
        row["source"]["summary"]={k:v for k,v in summary.items() if k not in ("cells","items")}
        row["source"]["cell_sample"]=summary.get("cells",[])[:8]
        row["source"]["coverage"]="partial" if len(summary.get("cells",[]))>8 else "summary"


def stale(row):
    doc=state.load()
    return doc["revision"]!=row["base_revision"] or state.content_hash(doc)!=row["base_sha256"]


@contextmanager
def isolated(path,row):
    temp=stage(path,row)
    for name in ("Venus.venus","Scenes/main.json","Models","Scripts",".venus",".venus/frames",
                 ".venus/playtests",".venus/proposals",".venus/indexes","Models/Blender","Models/Sources"):
        clean(temp/name,temp)
    library=workspace.LIBRARY
    with workspace.use_project(temp):
        workspace.LIBRARY=library
        if workspace.SOURCE!=temp/"Scenes/main.json" or stale(row):
            raise Fault("creation_damaged",tr("Draft baseline differs from checkpoint"))
        yield temp


def sha(path):
    h=hashlib.sha256()
    if not clean(path).is_file():
        raise Fault("creation_evidence",tr("Evidence or model missing"))
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1<<20),b""):
            h.update(block)
    return h.hexdigest()


def register(row,result):
    from . import models,model_sources
    sid=result["source_id"]
    files=[*models._paths(result["asset"]),model_sources._record_path(sid)]
    files.extend(Path(result[key]) for key in ("blend","glb","recipe") if key in result)
    row["generated"][sid]={"asset":result["asset"],"files":{
        clean(p,workspace.ROOT/"Models").relative_to(workspace.ROOT).as_posix():sha(p) for p in files}}


def publish_models(path,row,steps):
    """Trusted review only. Never replace project data, including source records."""
    from . import models
    src=stage(path,row)
    required={item["source_id"] for step in steps for item in [step,*step.get("operations",[])] if "source_id" in item}
    dependencies={}
    for sid in required.intersection(row["generated"]):
        dependencies.update(row["generated"][sid]["files"])
    pending=[]
    for rel,expected in dependencies.items():
        source=clean(src/rel,src/"Models")
        target=clean(workspace.ROOT/rel,workspace.ROOT/"Models")
        if sha(source)!=expected or target.exists() and sha(target)!=expected:
            raise Fault("creation_model_changed",tr("Model or source changed"),file=rel)
        if not target.exists():
            pending.append((target,source))
    for target,source in pending:
        target.parent.mkdir(parents=True,exist_ok=True)
        models._publish(target.parent,target,source.read_bytes())
    return sorted(dependencies)
