"""Query native skeletons and animation banks, and sample player poses and authored events."""
from .i18n import tr
import bisect
import gzip
import hashlib
import json
import math
import zlib

from . import workspace
from .state import Fault


def asset_file(relative):
    for root in (workspace.LIBRARY, workspace.HOME / "ArtLibrary"):
        path = root / relative
        if path.is_file():
            return path
    raise Fault("animation_unavailable", tr("Animation asset missing"), file=relative)


def animation_dir():
    return asset_file("Animation/PlayerClipIndex.json").parent


def read_json(path):
    try:
        if path.suffix == ".gz":
            with gzip.open(path, "rt", encoding="utf8") as handle:
                return json.load(handle)
        return json.loads(path.read_bytes())
    except (OSError, ValueError) as error:
        raise Fault("animation_invalid", tr("Cannot read animation data"), file=path.name) from error


def index_data(directory):
    data = read_json(directory / "PlayerClipIndex.json")
    if data.get("format") != "venus.player-clips/1":
        raise Fault("animation_invalid", tr("Player clip index version mismatch"))
    return data


def exact(data, name):
    if not isinstance(name,str) or not name:
        raise Fault("invalid_params", tr("Clip name required"))
    source = data.get("aliases",{}).get(name,name)
    for item in data["clips"]:
        if item["source_name"] == source:
            return item
    raise Fault("animation_missing", tr("Clip missing from bank"), name=name)


def summary(entry):
    return {k:entry[k] for k in ("source_name","frame_count","bone_count","curve_count","loop","commands","has_clip_events")}


def page(params):
    offset,limit=params.get("offset",0),params.get("limit",24)
    if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=128:
        raise Fault("invalid_params",tr("Page out of range. Use a limit from 1 to 128"))
    return offset,limit


def string_param(params, key, *, allow_empty=False):
    value = params.get(key, "")
    if not isinstance(value, str) or len(value) > 256 or not (allow_empty or value):
        raise Fault("invalid_params", tr("Valid query string required"), parameter=key)
    return value


def project_clips(params, offset, limit):
    catalog = read_json(asset_file("Sources/Animation/Archive.animation.index.json"))
    if catalog.get("format") != "venus.archive-animation/1":
        raise Fault("animation_invalid", tr("Project animation index version mismatch"))
    name = string_param(params, "name") if "name" in params else None
    text = string_param(params, "text", allow_empty=True).casefold()
    requested_bank = string_param(params, "bank") if "bank" in params else None
    banks = [entry for entry in catalog["members"] if entry["kind"] == "animation_bank"]
    if requested_bank:
        banks = [b for b in banks if requested_bank in
                 (b["path"], b["path"].split("/")[-1].removesuffix(".json"))]
        if not banks:
            raise Fault("animation_bank_missing", tr("Unknown animation bank"), bank=requested_bank)
    items = []
    total = 0
    for bank in banks:
        path = bank["path"]
        bank_matches_text = text in path.casefold()
        for clip in bank.get("skeletal_clips", []):
            if name is not None and clip != name:
                continue
            if not bank_matches_text and text not in clip.casefold():
                continue
            if offset <= total < offset + limit:
                items.append({"source_name": clip, "bank": path, "source_sha256": bank["sha256"],
                              "player_sample_available": path == "Animation/PlayerClipIndex.json"})
            total += 1
    if name and not total:
        raise Fault("animation_missing", tr("No matching skeletal clip"), name=name, bank=requested_bank)
    return {"collection": "project", "total": total, "offset": offset, "items": items}


def rigs(params):
    catalog = read_json(asset_file("Rigs/NativeRigIndex.json"))
    if catalog.get("format") != "venus.rig-index/1":
        raise Fault("animation_invalid", tr("Rig index version mismatch"))
    offset, limit = page(params)
    if "name" not in params:
        text = string_param(params, "text", allow_empty=True).casefold()
        rows = [r for r in catalog["rigs"] if text in r["id"].casefold() or text in r["source"].casefold()]
        return {"total": len(rows), "offset": offset, "items": rows[offset:offset + limit]}
    name = string_param(params, "name").casefold()
    for row in catalog["rigs"]:
        model = row["source"].split("/")[-1].removesuffix(".glb")
        aliases = (row["id"], row["id"].removeprefix("rig."), row["source"], model, model.removesuffix(".Skeleton"))
        if name in (value.casefold() for value in aliases):
            break
    else:
        raise Fault("rig_missing", tr("Rig missing from project"), name=params["name"])
    rig = read_json(asset_file(row["file"]))
    if rig.get("id") != row["id"] or len(rig["bones"]) != row["bones"] or rig["source_sha256"] != row["source_sha256"]:
        raise Fault("animation_invalid", tr("Rig does not match index"), id=row["id"])
    stop = offset + limit if "limit" in params else len(rig["bones"])
    return {"rig": row, "total": row["bones"], "offset": offset, "space": "parent-local",
            "coordinate_system": rig["coordinate_system"], "length_unit": rig["length_unit"],
            "quaternion_order": rig["quaternion_order"],
            "bones": [dict(index=i, **b) for i, b in enumerate(rig["bones"][offset:stop], start=offset)]}


def guid_hash(name):
    h=2166136261
    for v in name.encode("utf8"): h=((h^v)*16777619)&0xffffffff
    return f"0x{h:08x}"


def query(params):
    offset,limit=page(params)
    scope = params.get("scope", "player")
    if scope == "project":
        return project_clips(params, offset, limit)
    if scope != "player" or "bank" in params:
        raise Fault("invalid_params", tr("Use player or project scope. Bank requires project scope."))
    directory=animation_dir()
    catalog=index_data(directory)
    if "name" not in params:
        text=string_param(params,"text",allow_empty=True).casefold()
        aliases=catalog.get("aliases",{})
        rows=[s for s in catalog["clips"] if text in s["source_name"].casefold()
              or any(text in command.casefold() for command in s["commands"])
              or any(text in name.casefold() and s["source_name"]==clip for name,clip in aliases.items())]
        return {"collection":"Player_Animation","total":len(rows),"offset":offset,
                "items":[summary(s) for s in rows[offset:offset+limit]],"aliases":aliases}
    entry=exact(catalog,string_param(params,"name"))
    state=read_json(directory/"PlayerStateGraph.json.gz")
    graph=state["graph"]
    bindings=[]
    for i in entry["state_nodes"][offset:offset+limit]:
        node=graph["Nodes"][i]
        body=node["Body"]
        events=[]
        for ref in body.get("Events",[]):
            event=graph["Nodes"][ref]
            events.append({"node":ref,"guid":event["GUID"],"baev":state["node_events"].get(guid_hash(event["GUID"]),[])})
        bindings.append({"node":i,"guid":node["GUID"],"frame_controls":[
            {"node":j,"body":graph["Nodes"][j]["Body"]} for j in body.get("Frame Controls",[])],"event_nodes":events})
    return {"collection":"Player_Animation","clip":summary(entry),"source_sha256":catalog["source_sha256"],
            "name_hash":entry["name_hash"],"reference_fps":catalog["source_fps"],"state_node_count":len(entry["state_nodes"]),
            "state_nodes":bindings,"offset":offset,"clip_events":state["clip_events"].get(entry["name_hash"],[])}


def read_record(directory,entry):
    try:
        path=directory/"PlayerClipData.bin"
        with path.open("rb") as stream:
            if stream.read(8)!=b"VSKA\x01\x00\x00\x00" or not 0<entry["bytes"]<=8<<20:
                raise ValueError("invalid clip range")
            stream.seek(entry["offset"])
            data=stream.read(entry["bytes"])
        if hashlib.sha256(data).hexdigest()!=entry["sha256"]:
            raise ValueError("clip checksum")
        obj=json.loads(zlib.decompress(data))
        if obj["name"]!=entry["source_name"] or len(obj["tracks"])!=entry["bone_count"]:
            raise ValueError("clip record")
        return obj
    except (OSError,ValueError,KeyError,zlib.error) as error:
        raise Fault("animation_invalid",tr("Clip record does not match index"),name=entry["source_name"]) from error


def sample_component(curve,frame):
    component,times,scale,bias,coefficients=curve
    clamped=min(max(frame,times[0]),times[-1])
    index=bisect.bisect_right(times,clamped)-1
    t=0.0 if index==len(times)-1 else (clamped-times[index])/(times[index+1]-times[index])
    a,b,c,d=coefficients[index*4:index*4+4]
    return component,bias+scale*(a+t*(b+t*(c+t*d)))


def quat_xyz(angles):
    x,y,z=(a*0.5 for a in angles)
    sx,sy,sz=map(math.sin,(x,y,z))
    cx,cy,cz=map(math.cos,(x,y,z))
    return [sx*cy*cz-cx*sy*sz,cx*sy*cz+sx*cy*sz,cx*cy*sz-sx*sy*cz,cx*cy*cz+sx*sy*sz]


def bone_pose(track,rest,frame):
    position=list(track["t"]) if "t" in track else None
    rotation=list(track["r"][:3]) if "r" in track else None
    scale=list(track["s"]) if "s" in track else None
    for curve in track.get("c",[]):
        target,value=sample_component(curve,frame)
        if 4<=target<=12: scale[(target-4)//4]=value
        elif 16<=target<=24: position[(target-16)//4]=value
        elif 32<=target<=40: rotation[(target-32)//4]=value
        else: raise Fault("animation_invalid",tr("Unknown pose curve component"),target=target)
    return {"name":track["bone"],"bound":bool(rest),"translation":position if position is not None else rest.get("translation"),
            "rotation":quat_xyz(rotation) if rotation is not None else rest.get("rotation"),
            "scale":scale if scale is not None else rest.get("scale")}


def events_at(events,frame):
    active=[]
    for node in events:
        for name,group in node.get("Event",{}).items():
            for typ,items in group.items():
                for event in items:
                    first=event["Start Frame"]
                    last=event.get("End Frame",first)
                    if first<=frame<=last:
                        active.append({"event":name,"type":"hold" if typ=="Hold Array" else "trigger",
                                       "start_frame":first,"end_frame":last,"parameters":event.get("Parameters",[])})
    return active


def sample(params):
    directory=animation_dir()
    catalog=index_data(directory)
    entry=exact(catalog,params.get("name"))
    frame=params.get("frame",0)
    if type(frame) not in (int,float) or not 0<=frame<=entry["frame_count"]:
        raise Fault("invalid_params",tr("Frame outside clip"),first_frame=0,last_frame=entry["frame_count"])
    skeleton=read_json(directory.parent/"Rigs/PlayerRig.json")
    rig=skeleton["bones"]
    rest={b["name"]:b for b in rig}
    record=read_record(directory,entry)
    tracks={t["bone"]:t for t in record["tracks"]}
    names=list(rest)+[b for b in tracks if b not in rest]
    if "bone" in params:
        if params["bone"] not in names:
            raise Fault("bone_missing",tr("Bone missing from clip and player rig"),bone=params["bone"])
        names=[params["bone"]]
    poses=[bone_pose(tracks.get(n,{"bone":n}),rest.get(n,{}),frame) for n in names]
    active=events_at(record["events"],frame)
    return {"source_name":entry["source_name"],"frame":frame,"time_s":frame/catalog["source_fps"],
            "frame_count":entry["frame_count"],"loop":entry["loop"],"rig":skeleton.get("id","Player_Animation"),
            "space":"absolute parent-local, metres, Y up, quaternion xyzw","bones":poses,
            "clip_events_at_frame":active,"source_sha256":catalog["source_sha256"]}
