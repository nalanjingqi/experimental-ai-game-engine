"""Content-addressed, opt-in scenery pages. Gameplay and hierarchy stay resident."""
from .i18n import tr
import hashlib
import json
import math


def split(doc, scene_dir=None):
    """Return the shipping document and measured encoded sizes without changing doc."""
    width=max(16,doc.get("cell_size_m",128))
    rows=doc["entities"]
    gp=doc.get("gameplay",{})
    protected={e.get("parent") for e in rows}
    # IDs can occur in conditions, camera anchors, sensors and nested actions.
    def collect(value):
        if isinstance(value,str):protected.add(value)
        elif isinstance(value,dict):
            for item in value.values():collect(item)
        elif isinstance(value,list):
            for item in value:collect(item)
    for key in ("gameplay","sensors","passages","cameras","adventure"):
        collect(doc.get(key))
    for row in rows:collect(row.get("components"))
    core=[];batches={}
    for row in rows:
        tags=row.get("tags",[])
        if ("paged" not in tags or "landmark" in tags or "persistent" in tags or row["id"] in protected
            or gp.get("scripts") or row.get("parent") or row.get("components") or row.get("physics")
            or row.get("meadow") or row.get("kind") not in ("library","primitive")
            or row.get("collision",{}).get("mode")!="none"):
            core.append(row)
            continue
        x,z=row["at"]
        dx,_,dz=row.get("offset_m",[0,0,0])
        key=(row.get("layer",0),math.floor((x+dx)/width),math.floor((z+dz)/width))
        batches.setdefault(key,[]).append(row)
    index=[]
    for (layer,x,z),group in sorted(batches.items()):
        payload=json.dumps(group,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()
        sha=hashlib.sha256(payload).hexdigest()
        if scene_dir is not None:
            folder=scene_dir/"Pages"
            folder.mkdir(exist_ok=True)
            (folder/(sha+".json")).write_bytes(payload)
        index.append(dict(layer=layer,x=x,z=z,count=len(group),size=len(payload),sha256=sha))
    snapshot=dict(doc,entities=core)
    if index:snapshot.update(stream_pages=index,cell_size_m=width)
    stats=dict(pages=len(index),page_entities=len(rows)-len(core),resident_entities=len(core),
                         page_bytes=sum(v["size"] for v in index),cell_size_m=width)


    if doc.get("adventure",{}).get("atlas"):
        # Only the actor and shared metadata stay in the entry scene. Split
        # *after* scenery so an entity can have only one source at runtime.
        from .state import Fault
        groups={}
        resident=[]
        for e in core:
            if e["kind"]=="player":resident.append(e)
            else:groups.setdefault(e.get("layer",0),[]).append(e)
        levels={r["id"] for r in doc["adventure"]["atlas"]["regions"]}
        if len(resident)!=1 or set(groups)!=levels or any(p["layer"] not in levels for p in index):
            raise Fault("region_layout",tr("Region and entity floors differ"))
        manifest=[]
        for layer,group in sorted(groups.items()):
            payload=json.dumps(group,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()
            sha=hashlib.sha256(payload).hexdigest()
            if len(payload)>256*1024*1024 or not any(e["kind"]=="blank_ground" for e in group):
                raise Fault("region_payload",tr("Missing terrain or region core exceeds 256 MiB"),layer=layer)
            if scene_dir is not None:
                folder=scene_dir/"Regions"
                folder.mkdir(exist_ok=True)
                (folder/(sha+".json")).write_bytes(payload)
            manifest.append(dict(layer=layer,count=len(group),size=len(payload),sha256=sha,
                                 guids=[e.get("guid",e["id"]) for e in group]))
        initial=next(a for a in manifest if a["layer"]==doc.get("surface_layer",0))
        snapshot.update(entities=resident,region_index=manifest)
        stats.update(regions=len(groups),region_bytes=sum(m["size"] for m in manifest),
                     region_entities=len(core)-len(resident),resident_entities=len(resident)+initial["count"],
                     initial_region_bytes=initial["size"],shared_entities=len(resident))
    return snapshot,stats
