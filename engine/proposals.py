"""Project-local review queue. A proposal never owns or replaces the scene."""
from .i18n import tr
import copy
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from . import frames, pipeline, state, workspace
from .state import Fault

ID = re.compile(r"p_[a-f0-9]{24}")
SUMMARY = ("proposal_id","title","status","base_revision","base_sha256","content_sha256","created_at",
           "affected_ids","change_count","checks","playtests","committed_revision","issues","from_proposal","repairs")


def _root():
    root = workspace.ROOT / ".venus" / "proposals"
    if root.resolve() != root or root.is_symlink() or root.parent.is_symlink():
        raise Fault("proposal_path",tr("Keep proposals inside the project"))
    return root


def _dir(key):
    folder = _root() / key
    if not ID.fullmatch(key) or folder.is_symlink():
        raise Fault("proposal_path",tr("Invalid proposal ID or path"))
    return folder


@contextmanager
def _exclusive(key):
    folder = _dir(key)
    folder.parent.mkdir(parents=True,exist_ok=True)
    path = folder.parent / ("." + key + ".lock")
    with os.fdopen(os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600),"r+b") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        yield folder


def _save(folder, record):
    data = json.dumps({"record":record,"sha256":state.digest(record)},ensure_ascii=False,allow_nan=False)
    fd, name = tempfile.mkstemp(dir=folder)
    try:
        with os.fdopen(fd,"w",encoding="utf8") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name,folder/"proposal.json")
    finally:
        Path(name).unlink(missing_ok=True)


def _read(key):
    path = _dir(key)/"proposal.json"
    if not path.is_file() or path.is_symlink():
        raise Fault("proposal_missing",tr("Proposal missing"),proposal_id=key)
    try:
        envelope=json.loads(path.read_bytes())
        row=envelope["record"]
        if row["proposal_id"]!=key or envelope["sha256"]!=state.digest(row):
            raise ValueError("proposal mismatch")
        if row["scene_file"] != _scene_file():
            raise Fault("proposal_project",tr("Proposal belongs to another scene"))
        return row
    except (ValueError,KeyError,TypeError) as err:
        raise Fault("proposal_invalid",tr("Damaged proposal. Regenerate."),proposal_id=key) from err


def _scene_file():
    return os.path.relpath(workspace.SOURCE,workspace.ROOT)


def _committed(row,doc):
    i=row["base_revision"]
    if i>=len(doc["history"]):
        return None
    entry=doc["history"][i]
    if (entry["request_id"] == row["transaction"]["request_id"] and
            entry["receipt"]["content_sha256"]==row["content_sha256"] and
            entry["signature"]==state.digest(["scene.transaction",row["transaction"]])):
        return dict(entry["receipt"],replayed=True,current_revision=doc["revision"],proposal_id=row["proposal_id"])


def _status(row,doc,sha):
    if row["status"] in ("failed","rejected"):
        return row["status"]
    if _committed(row,doc):
        return "accepted"
    if row["status"]=="accepted" or row["base_revision"]!=doc["revision"] or row["base_sha256"]!=sha:
        return "stale"
    return "pending"


def _public(row,doc,sha,full=True):
    item={k:row[k] for k in SUMMARY if k in row}
    item["status"]=_status(row,doc,sha)
    if item["status"]=="accepted":
        item["committed_revision"]=row["base_revision"]+1
    if full:
        folder=_dir(row["proposal_id"])
        item.update(changes=row["changes"],views=[],baseline_metrics=row["baseline_metrics"],
                    steps=row["steps"], request_id=row["request"]["request_id"])
        for index,pair in enumerate(row["views"]):
            out=dict(pair)
            for label in ("before","after"):
                image=folder / f"v{index}-{label}" / "rgb.png"
                if not image.is_file() or image.resolve()!=image:
                    raise Fault("proposal_evidence_missing",tr("Preview missing. Regenerate."))
                out[label]=str(image)
            item["views"].append(out)
        item["playtests"]=[dict(v,report=str(folder/f"r{i}"/"playtest.json"),
                               trajectory=str(folder/f"r{i}"/"trajectory.json"))
                           for i,v in enumerate(row["playtests"])]
    return item


def _capture_pair(before,after,view,index,stage):
    opts = {"width":640,"height":400,**view}
    label = opts.pop("label",opts.get("camera",tr("View {0}", f"{index + 1}")))
    minimum = opts.pop("min_visible_pixels",None)
    target = opts.pop("target",None)
    if minimum is not None and not target:
        raise Fault("invalid_params",tr("Pixel visibility needs target"))
    # Resolve named, focus and preset cameras once. Use the same projection
    # for both sides even if the camera itself moved in this edit.
    source=after
    if "camera" in opts and not any(c["id"]==opts["camera"] for c in state.cameras(after)):
        source=before
    focus=opts.get("view",{}).get("focus")
    if isinstance(focus,str) and not any(e["id"]==focus for e in after["entities"]):
        source=before
    first="after" if source is after else "before"
    info={"label":label}
    if target:
        info["target"]=target
        if not any(e["id"]==target for d in (before,after) for e in d["entities"]):
            raise Fault("entity_missing",tr("Comparison object missing from both scenes"),id=target)
    for side,doc in ((first,source),("before",before) if first=="after" else ("after",after)):
        params={**opts,"output":str(stage/f"v{index}-{side}")}
        if target and any(e["id"]==target for e in doc["entities"]):
            params["target"]=target
        shot=frames.capture(params,doc)
        spec=shot["camera_spec"]
        if side==first:
            info["camera"]=spec
            opts.pop("camera",None)
            opts["view"]={k:spec[k] for k in ("position","target","fov") if k in spec}
        info[side+"_visibility"]=shot.get("visibility",{"visible_pixels":0} if target else {})
        info[side+"_renderer"]={k:v for k,v in shot["renderer"].items()
                               if k in ("driver","gpu","drawables","stats","cpu_encode_ms") or "draw" in k or "time" in k or "gpu" in k}
        info[side+"_sha256"]=frames.hash_files(Path(shot["frame"]),["rgb.png"])["rgb.png"]
    if minimum is not None:
        info["min_visible_pixels"]=minimum
        info["passed"]=info["after_visibility"].get("visible_pixels",0)>=minimum
    return info


def _build(params,key,stage):
    request=dict(params)
    if params.get("from_proposal"):
        old=_read(params["from_proposal"])
        params={**old["intent"],**params}
    if "steps" not in params:
        raise Fault("invalid_params",tr("Provide steps or from_proposal"))
    initial=state.load()
    if initial["revision"]!=params["base_revision"]:
        raise Fault("revision_conflict",tr("Stale base revision"),current_revision=initial["revision"])
    candidate=copy.deepcopy(initial)
    tx={k:params[k] for k in ("base_revision","steps","require_full_placement") if k in params}
    tx["request_id"]="review."+key
    changes,extra=pipeline.transaction(candidate,tx)
    if not changes:
        raise Fault("no_change",tr("Proposal has no changes"))
    with state._script_transaction(initial.get("gameplay",{}).get("scripts",[]),
                                   candidate.get("gameplay",{}).get("scripts",[]),preview=True):
        pass
    tx["checks"]=params.get("checks",{})
    tx["expected_sha256"]=state.content_hash(candidate)
    checks=pipeline.inspect_scene(candidate,tx["checks"],dependencies=True)
    row=dict(proposal_id=key,scene_file=_scene_file(),request=request,intent=params,transaction=tx,
             created_at=datetime.now(timezone.utc).isoformat(),title=params.get("title",params["request_id"]),
             base_revision=initial["revision"],base_sha256=state.content_hash(initial),
             content_sha256=tx["expected_sha256"],change_count=len(changes),
             affected_ids=sorted({change["id"] for change in changes}),changes=changes,steps=extra["steps"],
             checks=checks,baseline_metrics=pipeline.inspect_scene(initial,{},dependencies=True)["metrics"],
             playtests=[],views=[],issues=checks["errors"][:])
    if params.get("from_proposal"):
        row["from_proposal"]=params["from_proposal"]
    views=params.get("views")
    if not views:
        views=[{"camera":cam["id"],"label":cam.get("name",cam["id"])} for cam in state.cameras(candidate)[:3]]
        for preset in ("overview","iso","top_down"):
            if len(views)>=3:
                break
            views.append({"view":{"preset":preset},"label":preset})
    for i,v in enumerate(views):
        pair=_capture_pair(initial,candidate,v,i,stage)
        row["views"].append(pair)
        if not pair.get("passed",True):
            row["issues"].append({"code":"visibility_below_limit","view":i,"target":pair["target"]})
    for i,route in enumerate(params.get("routes",[])):
        if not route.get("actions"):
            raise Fault("invalid_params",tr("Provide an action for every test route"),route_index=i)
        try:
            result=frames._playtest_custom(candidate,{**route,"output":str(stage/f"r{i}")},strict_moves=True)
            summary={k:result[k] for k in ("ok","distance_m","reason","duration_s","assertions","action_results") if k in result}
        except Fault as err:
            if err.info.get("code")!="playtest_failed":
                raise
            summary={k:v for k,v in err.info.items() if k in ("reason","failed_assertions","failed_actions")}
            summary["ok"]=False
            row["issues"].append({"code":"playtest_failed","route_index":i})
        files=("playtest.json","trajectory.json")
        folder=stage/f"r{i}"
        if all((folder/file).is_file() for file in files):
            summary["evidence_sha256"]=frames.hash_files(folder,files)
        else:
            row["issues"].append({"code":"proposal_evidence_missing","route_index":i})
        row["playtests"].append(summary)
    row["status"]="failed" if row["issues"] else "pending"
    return row


def _verify_evidence(folder,row):
    for i,report in enumerate(row["playtests"]):
        for name in ("playtest.json","trajectory.json"):
            path=folder/f"r{i}"/name
            if (not path.is_file() or path.resolve()!=path or
                    frames.hash_files(path.parent,[name])[name]!=report.get("evidence_sha256",{}).get(name)):
                raise Fault("proposal_evidence_missing",tr("Test report or trace changed. Preview again."),route_index=i,file=name)

    for i,view in enumerate(row["views"]):
        for label in ("before","after"):
            path=folder/f"v{i}-{label}"/"rgb.png"
            if (not path.is_file() or path.resolve()!=path or
                    frames.hash_files(path.parent,[path.name])[path.name]!=view[label+"_sha256"]):
                raise Fault("proposal_evidence_missing",tr("Preview image changed. Regenerate."))


def _review(params,key,stage):
    """Bounded repairs never remove assertions or change a route endpoint."""
    from . import api
    request = dict(params)
    row = _build(params,key,stage)
    repairs = []
    for attempt in range(2):
        if not row["intent"].get("auto_repair") or row["status"]!="failed":
            break
        updated = copy.deepcopy(row["intent"])
        updated.pop("from_proposal",None)
        allowed = set(updated.get("repair_ids",[]))
        actions = []
        for pair in row["views"]:
            if pair.get("passed",True) or len(updated["steps"]) >= 32:
                continue
            ids = [other["id"] for other in pair["after_visibility"].get("occluders",[])
                   if other["id"] in allowed]
            if ids:
                step = {"op":"scene.compose","action":"clear_sightline","target":pair["target"],
                        "ids":ids,"from_m":pair["camera"]["position"],"clearance_m":1.0+attempt*1.5}
                updated["steps"].append(step)
                actions.append(step)
        for idx, summary in enumerate(row["playtests"]):
            if summary.get("ok") or not any(a.get("type")=="move_to" for a in summary.get("failed_actions",[])):
                continue
            for act in updated["routes"][idx]["actions"]:
                if act["type"]=="move_to" and act.get("navigation","direct")=="direct":
                    act["navigation"]="ground"
                    actions.append({"route":idx,"navigation":"ground"})
        if not actions:
            break
        api.validate(updated,api.TOOLS["scene.propose"][1])
        previous = stage/("attempt-"+str(attempt+1))
        previous.mkdir()
        for child in stage.iterdir():
            if child.name.startswith(("v","r")):
                child.rename(previous/child.name)
        repairs.append({"issues":row["issues"],"actions":actions,"previous_sha256":row["content_sha256"]})
        original_base = row["base_sha256"]
        row = _build(updated,key,stage)
        if row["base_sha256"]!=original_base:
            raise Fault("revision_conflict",tr("Scene changed during repair. Review again."))
    row["request"] = request
    row["repairs"] = repairs
    return row


def dispatch(name,params):
    if name=="scene.proposals":
        doc=state.load()
        sha=state.content_hash(doc)
        if "proposal_id" in params:
            return _public(_read(params["proposal_id"]),doc,sha)
        items=[]
        invalid=[]
        for folder in _root().glob("p_*"):
            if not ID.fullmatch(folder.name):
                continue
            try:
                item=_public(_read(folder.name),doc,sha,False)
            except Fault:
                invalid.append(folder.name)
                continue
            if not params.get("status") or item["status"]==params["status"]:
                items.append(item)
        items.sort(key=lambda item:item["created_at"],reverse=True)
        return dict(items=items[:params.get("limit",40)],total=len(items),invalid=invalid,revision=doc["revision"])
    if name=="scene.propose":
        key="p_"+state.digest([_scene_file(),params["request_id"]])[:24]
        with _exclusive(key) as folder:
            if folder.exists():
                row=_read(key)
                if row["request"]!=params:
                    raise Fault("request_id_conflict",tr("Proposal request ID already used"))
            else:
                stage=Path(tempfile.mkdtemp(dir=folder.parent,prefix=".draft-"))
                try:
                    row=_review(params,key,stage)
                    _save(stage,row)
                    stage.rename(folder)
                finally:
                    if stage.exists():
                        shutil.rmtree(stage)
        doc=state.load()
        return _public(row,doc,state.content_hash(doc))
    key=params["proposal_id"]
    with _exclusive(key) as folder:
        row=_read(key)
        doc=state.load()
        status=_status(row,doc,state.content_hash(doc))
        if name=="scene.reject":
            if status=="accepted":
                raise Fault("proposal_closed",tr("Use scene.revert for committed proposals"))
            row["status"]="rejected"
            _save(folder,row)
            return {"proposal_id":key,"status":"rejected"}
        if status=="accepted":
            return _committed(row,doc)
        if status=="stale" or params.get("base_revision",doc["revision"])!=doc["revision"]:
            raise Fault("revision_conflict",tr("Proposal baseline changed. Preview again."),current_revision=doc["revision"])
        if status!="pending" or row["issues"]:
            raise Fault("proposal_not_ready",tr("Proposal cannot be submitted"),status=status,issues=row["issues"])
        _verify_evidence(folder,row)
        from . import api
        api.validate(row["transaction"],api.TOOLS["scene.transaction"][1])
        # state.mutate rechecks the base inside its write lock, recomputes
        # the candidate and verifies the preview hash before publishing.
        receipt=state.mutate("scene.transaction",row["transaction"],base_hash=row["base_sha256"])
        row.update(status="accepted",committed_revision=receipt["revision"])
        _save(folder,row)
        return dict(receipt,proposal_id=key)
