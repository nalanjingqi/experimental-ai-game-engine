"""Validate edits, grade visible checks, retain evidence and prepare human review."""
from .i18n import tr
import copy
import json
from pathlib import Path

from . import creation_plan23 as planlib
from . import creation_store23 as store
from . import pipeline, proposals, state
from .state import Fault,digest


def prepare(row,plan,selected=None):
    from . import api
    api.validate(plan,api.TOOLS["creation.offer"][1]["properties"]["plan"])
    groups=planlib.closure(plan["groups"],selected)
    steps=[step for group in groups for step in group["steps"]]
    if len(plan["views"])<2 or len({digest({k:v for k,v in view.items() if k in ("camera","view")})
                                    for view in plan["views"]})<2 or not plan["routes"]:
        raise Fault("creation_coverage",tr("Two distinct cameras and one route required"))
    for route in plan["routes"]:
        if not route.get("assertions") or not any(a["type"] in ("move_to","input","traverse") for a in route["actions"]):
            raise Fault("creation_route",tr("Include movement and acceptance assertions"))
    checks=dict(plan.get("checks",{}))
    host=row["request"].get("checks",{})
    checks["require_player"]=True
    checks["required_ids"]=sorted(set(checks.get("required_ids",[]))|set(host.get("required_ids",[])))
    checks["height_exceptions"]=host.get("height_exceptions",[])
    for key,v in host.items():
        if key.startswith("max_"):
            checks[key]=min(v,checks.get(key,v))
    body=dict(request_id="work."+digest([row["run_id"],row["generation"],plan,selected])[:32],
              base_revision=row["base_revision"],title=plan["title"],steps=steps,checks=checks,
              views=plan["views"],routes=plan["routes"]+row["request"].get("routes",[]),
              require_full_placement=True)
    api.validate(body,api.TOOLS["scene.propose"][1])
    return body


def _asset_ids(value):
    if isinstance(value,list):
        for item in value:
            yield from _asset_ids(item)
    elif isinstance(value,dict):
        if isinstance(value.get("asset"),str):
            yield value["asset"]
        for item in value.get("assets",[]):
            if isinstance(item,str):
                yield item
        for item in value.values():
            yield from _asset_ids(item)


def _in_scope(ent,bounds):
    if not ent or not bounds:
        return True
    offset=ent.get("offset_m",[0,0,0])
    points=[ent["at"]] if "at" in ent else []
    points.extend(ent.get("path",{}).get("points_xz",[]))
    return all(bounds[0]<=x+offset[0]<=bounds[2] and bounds[1]<=z+offset[2]<=bounds[3] for x,z in points)


def safety(row,body):
    """Preflight the actual transaction to catch indirect changes by compose and parent edits."""
    doc=state.load()
    ids={e["id"]:e for e in doc["entities"]}
    protected=set(row["protected"])
    bounds=row["request"].get("bounds_xz")
    if "allow_assets" in row["request"]:
        allowed=set(row["request"]["allow_assets"])|{m["asset"] for m in row["generated"].values()}
        if set(_asset_ids(body["steps"]))-allowed:
            raise Fault("creation_asset",tr("Unauthorized candidate asset"))
    for step in body["steps"]:
        if step["op"]=="asset.place" and not (step.get("id") or step.get("target")):
            raise Fault("creation_identity",tr("Set explicit instance IDs for reproducible playback"))
        for op in step.get("operations",[]):
            name=op["op"]
            if name in ("script_set","script_remove","model_lock") or (
                    name=="gameplay_set" and op.get("mode","merge")!="merge"):
                raise Fault("creation_denied",tr("Autonomous tools cannot edit scripts, locks or replace gameplay"),op=name)
            if name=="terrain_sculpt" and bounds:
                for stamp in op.get("stamps",[]):
                    p=stamp.get("center_xz")
                    r=stamp.get("radius_m",0)+stamp.get("blend_m",0)
                    if not p or not all(bounds[i]<=p[i]-r and p[i]+r<=bounds[i+2] for i in (0,1)):
                        raise Fault("creation_bounds",tr("Brush exceeds authorized area"))
            for action in op.get("rule",{}).get("do",[]):
                target=action.get("entity")
                if (action["action"] in ("teleport_player","set_stamina","heal_player") or
                        target in protected or target in ids and action["action"] in
                        ("set_collision","move_entity","apply_impulse","set_mover","damage_entity")):
                    raise Fault("creation_denied",tr("Preserve abilities, traversal and blockers"),action=action["action"])
    scene=copy.deepcopy(doc)
    changes,_=pipeline.transaction(scene,{k:body[k] for k in ("steps","request_id","require_full_placement")})
    after={e["id"]:e for e in scene["entities"]}
    changed={v["id"] for v in changes}
    for key in changed:
        before,now=ids.get(key),after.get(key)
        if key in protected:
            raise Fault("creation_protected",tr("Protected object cannot change"),id=key)
        if before:
            mode=state.effective_collision(before)
            if not now or state.effective_collision(now)!=mode or (mode!="none" and any(
                    before.get(field)!=now.get(field) for field in ("at","offset_m","rotation_deg","scale","parent","primitive"))):
                raise Fault("creation_collision",tr("Preserve existing objects, collisions and blockers"),id=key)
        if before and before.get("kind")=="blank_ground":
            continue
        if not _in_scope(now,bounds) or not _in_scope(before,bounds):
            raise Fault("creation_bounds",tr("Edit exceeds region"),id=key)
    for eid in protected:
        seen=set()
        node=ids.get(eid,{})
        while node.get("parent") and node["parent"] not in seen:
            parent=node["parent"]
            if parent in changed:
                raise Fault("creation_protected",tr("Cannot move a protected parent"),id=eid,parent=parent)
            seen.add(parent)
            node=ids.get(parent,{})
    return scene


def diagnostics(result):
    findings=[]
    for issue in result.get("issues",[]):
        code=issue["code"]
        kind="validation"
        more={}
        if code=="visibility_below_limit":
            kind="visibility"
            more=result["views"][issue["view"]]["after_visibility"]
        elif code=="playtest_failed":
            test=result["playtests"][issue["route_index"]]
            failures=test.get("failed_actions",[])
            kind="blocked" if failures or test.get("reason")=="navigation_failed" else "prerequisite"
            if any(a.get("type")=="interact" for a in failures):
                kind="timing"
            more={"first_blocked":next(iter(failures),None),"assertions":test.get("failed_assertions",[])}
        elif "budget" in code or "limit" in code:
            kind="budget"
        elif "evidence" in code:
            kind="evidence"
        elif any(x in code for x in ("asset","source","model","missing")):
            kind="dependency"
        findings.append({"category":kind,"issue":issue,"evidence":more})
    return findings


def verify(item):
    if not item.get("proposal_id"):
        return
    pid=item["proposal_id"]
    record=proposals._read(pid)
    if item["receipt_sha256"]!=digest(record):
        raise Fault("creation_evidence",tr("Candidate hash differs from review receipt"))
    proposals._verify_evidence(proposals._dir(pid),record)
    for p,expected in item["media"].items():
        if store.sha(store.clean(Path(p),proposals._dir(pid)))!=expected:
            raise Fault("creation_evidence",tr("Route screenshots changed"))


def evaluate(row,plan):
    from . import api
    body=prepare(row,plan)
    scene=safety(row,body)
    result=api.call("scene.propose",body)
    if result.get("content_sha256")!=state.content_hash(scene):
        raise Fault("creation_replay",tr("Replays differ. Fix seeds and IDs."))
    if result["status"] not in ("failed","pending"):
        raise Fault("creation_damaged",tr("Draft is unavailable for review"))
    media={}
    for route,test in zip(body["routes"],result["playtests"]):
        path=Path(test["report"])
        if not path.is_file():
            continue
        data=json.loads(path.read_bytes())
        test.update(events=data.get("gameplay",{}).get("events",[])[:32],
                    final_state={k:data.get("gameplay",{}).get(k) for k in ("variables","status")},
                    images=[])
        for label,name in data.get("photos",{}).items():
            image=store.clean(path.parent/name,path.parent)
            expected=data["sha256"].get(name)
            if not expected or store.sha(image)!=expected:
                raise Fault("creation_evidence",tr("Cannot verify live screenshots"))
            media[str(image)]=expected
            test["images"].append(dict(label=label,path=str(image),sha256=expected))
        expected=sum(a["type"]=="capture" for a in route["actions"])
        if expected and not route.get("headless",False) and len(test["images"])<expected:
            result["issues"].append({"code":"capture_evidence_missing"})
    for variant,others in row["attempts"].items():
        if variant!=plan["variant"] and variant not in row["cancelled"] and any(
                other.get("signature")==planlib.structure(body["steps"]) and other["status"]=="passed" for other in others):
            result["issues"].append({"code":"creation_duplicate_structure","variant":variant})
    visible=[view["after_visibility"].get("visible_pixels",0)/(spec.get("width",640)*spec.get("height",400))
             for view,spec in zip(result["views"],body["views"]) if spec.get("target")]
    metrics=result["checks"]["metrics"]
    passed=sum(t.get("ok",False) for t in result["playtests"])/len(result["playtests"])
    visibility=min(1,min(visible,default=0)*1500)
    cost=min(1,max(0,metrics["entities"]-result["baseline_metrics"]["entities"])/128+metrics["model_triangles"]/1000000)
    score=round(60*passed+25*visibility+15*(1-cost)-12*len(result["issues"]),2)
    pid=result["proposal_id"]
    item={key:result[key] for key in ("proposal_id","views","playtests","issues","content_sha256",
                                      "baseline_metrics","affected_ids","change_count","changes")}
    item.update(status="failed" if result["issues"] else "passed",metrics=metrics,score=score,
                signature=planlib.structure(body["steps"]),diagnostics=diagnostics(result),
                media=media,receipt_sha256=digest(proposals._read(pid)),warnings=result["checks"]["warnings"],
                score_parts=dict(route_ratio=passed,visibility=visibility,resource_penalty=cost))
    affected=set(result["affected_ids"])
    item["model_versions"]=[dict(id=e["id"],asset=e["asset"]["id"],source_id=e["asset"].get("source_id"),
                                version=e["asset"].get("version")) for e in scene["entities"]
                           if e["id"] in affected and e.get("asset",{}).get("category")=="model"]
    if row["engine_version"] in ("2.3.0","2.4.0","2.5.0","3.0.0"):
        from . import world23
        size=scene.get("cell_size_m",128)
        item["affected_cells"]=sorted({world23._owner(e,size) for e in scene["entities"] if e["id"] in affected})
    verify(item)
    return item


def best(attempts):
    # A successful refinement intentionally supersedes its cheaper greybox.
    # Keep the highest-scoring draft if no attempt met all hard conditions.
    return next((a for a in reversed(attempts) if a["status"]=="passed"),
                max(attempts,key=lambda a:(a.get("score",-1000),a["attempt"])))


def candidates(row):
    items=[]
    for v in row["variants"]:
        attempts=row["attempts"].get(v,[])
        if not attempts:
            continue
        top=best(attempts)
        plan=top["plan"]
        item={k:val for k,val in top.items() if k not in ("plan","media")}
        item.update(variant=v,title=plan["title"],summary=plan.get("summary",""),
                    groups=[dict(id=g["id"],requires=g.get("requires",[]),steps=len(g["steps"])) for g in plan["groups"]],
                    repairs=[dict(attempt=a["attempt"],before=b.get("content_sha256"),after=a.get("content_sha256"),
                                  issues_before=b.get("issues",[]),issues_after=a.get("issues",[]),
                                  score_delta=round(a["score"]-b["score"],2),changes=a.get("affected_ids",[]),
                                  actions=a.get("repair_note",tr("External changes")))
                             for b,a in zip(attempts,attempts[1:])])
        if v in row["cancelled"]:
            item["status"]="cancelled"
        items.append(item)
    return items
