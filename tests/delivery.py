"""A05/A09/A10. Rehearse collision, conflicting authors and a verified release from a disposable copy."""
import argparse
import os
import hashlib
import json
from pathlib import Path
import sys
import time

PLAN=json.loads(os.environ.get("VENUS_TRIAL_PLAN","{}"))
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/"tools")]
import build_coast
from build_coast import write
from verify_coast import verify_game
from engine import workspace, state, api

def run(task,source,out):
    start=time.monotonic()
    out.mkdir(parents=True)
    project=out/"project"
    events=[]
    base=api.call
    def trace(name,params):
        event={"tool":name,"args":params}
        events.append(event)
        try:
            result=base(name,params)
            event["result"]=result
            return result
        except state.Fault as exc:
            event["error"]=exc.info
            raise
        finally:
            write(out/"events.json",events)
    api.call=trace
    summary=dict(task=task,repairs=0)
    if task=="A10":
        if PLAN:
            assert PLAN["routes"]==["route","coast"] and PLAN["export"]=="build.export" and PLAN["rollback"]=="scene.revert"
            assert PLAN["max_entities"]<=180 and PLAN["max_model_triangles"]<=140000
            assert PLAN["views"]==["camera.trail","camera.fork","camera.tide"]
        result=build_coast.build(source,project,policy=PLAN)
        summary.update(result)
        with workspace.use_project(project):
            saved=state.load()
            assert state.content_hash(saved)==result["content_sha256"]
            card=trace("scene.proposals",{"proposal_id":result["proposal_id"]})
            assert card["status"]=="accepted" and len(card["views"])==3
            assert all(Path(i[mode]).is_file() for i in card["views"] for mode in ("before","after"))
            game=out/"test.app"
            trace("build.export",{"output":str(game)})
            receipt=verify_game(game,project,out/"standalone")
            assert receipt["release"]["scene_sha256"]==result["content_sha256"]
            summary["standalone"]=receipt["ok"]
            restore=trace("scene.revert",dict(base_revision=saved["revision"],to_revision=result["restore_revision"],request_id="revert"))
            assert restore["content_sha256"]==result["baseline_sha256"]==state.content_hash(state.load())
            summary["restore_verified"]=True
    else:
        workspace.create(project,task,"blank")
        with workspace.use_project(project):
            if task=="A05":
                if PLAN:
                    assert PLAN["tool"]=="model.generate" and PLAN["collision"]=="trimesh"
                    build_coast.CHALK=build_coast.paint(PLAN["material_color"])
                rec=trace(PLAN.get("tool","model.generate"),build_coast.gate_recipe())
                assert Path(rec["blend"]).stat().st_size>0 and Path(rec["glb"]).read_bytes()[:4]==b"glTF"
                assert hashlib.sha256(Path(rec["glb"]).read_bytes()).hexdigest()==rec["asset"].split(".")[1]
                trace("scene.transaction",dict(request_id="gate",base_revision=0,steps=[
                    dict(op="scene.apply",operations=[dict(op="add_player",id="actor.player",use_mannequin=False,at_xz=[0,3.5])]),
                    dict(op="asset.place",id="gate",at_xyz=[0,0,0],collision=PLAN.get("collision","trimesh"),tags=["no_climb"],**build_coast.source_params(rec))]))
                trace("frame.capture",dict(width=500,height=400,target="gate",output=str(out/"frame")))
                report={}
                last=0
                for ix,x in enumerate([0,1.72,-1.72]):
                    if ix:
                        trace("scene.apply",dict(request_id="lane-"+str(ix),base_revision=ix,operations=[
                            dict(op="translate",id="actor.player",delta_m=[x-last,0,0],space="world")]))
                    last=x
                    folder=out/("lane-"+str(ix))
                    params=dict(route="custom",headless=True,output=str(folder),actions=[
                        dict(type="wait",seconds=.35),
                        dict(type="move_to",target_xz=[x,-3.5],auto_jump=False,timeout_s=4,tolerance_m=.32)],
                        assertions=[dict(type="player_near",target_xz=[x,-3.5],within_m=.5)])
                    result=api.invoke("playtest.run",params)
                    raw=json.loads((folder/"playtest.json").read_bytes())
                    pts=[s["position_m"] for s in json.loads((folder/"trajectory.json").read_bytes())["samples"]]
                    z_min=min(p[2] for p in pts)
                    assert abs(pts[0][0]-x)<.05 and abs(pts[0][2]-3.5)<.1
                    assert result["ok"]==(ix==0)==raw["ok"]
                    assert raw["action_results"][-1]["ok"]==(ix==0)
                    assert z_min<-3 if not ix else .25<z_min<1.1
                    report[str(x)]={"through":raw["ok"],"min_z":z_min}
                summary["lanes"]=report
            else:
                if PLAN:
                    assert PLAN["actions"]==["scene.proposals","scene.propose","scene.accept"] and PLAN["retry_same_id"] is True
                def box(i,x=0):
                    return dict(op="add_primitive",id=i,shape="box",at_xyz=[x,0,0],size_m=[1,1,1])
                def another():
                    trace("scene.apply",dict(request_id="writer-B",base_revision=0,operations=[box("keep",4)]))
                old=trace("scene.propose",dict(request_id="v1",base_revision=0,steps=[
                    dict(op="scene.apply",operations=[box("arch")])]))
                another()
                protected=workspace.SOURCE.read_bytes()
                key={"proposal_id":old["proposal_id"]}
                assert api.invoke("scene.accept",key)["error"]["code"]=="revision_conflict"
                assert workspace.SOURCE.read_bytes()==protected
                rev=trace("scene.proposals",key)
                assert rev["status"]=="stale"
                fresh=trace("scene.propose",dict(request_id="v2",base_revision=state.load()["revision"],from_proposal=old["proposal_id"]))
                assert len(fresh["views"])==3 and fresh["proposal_id"]!=old["proposal_id"]
                key={"proposal_id":fresh["proposal_id"]}
                submit=trace("scene.accept",key)
                after=workspace.SOURCE.read_bytes()
                assert trace("scene.accept",key)["replayed"] and workspace.SOURCE.read_bytes()==after
                scene=state.load()
                assert submit["content_sha256"]==state.content_hash(scene)==fresh["content_sha256"]
                assert scene["revision"]==2 and {e["id"] for e in scene["entities"]}=={"ground","keep","arch"}
                assert next(e for e in scene["entities"] if e["id"]=="keep")==next(e for e in json.loads(protected)["entities"] if e["id"]=="keep")
                summary.update(stale_blocked=True,revision=scene["revision"],replayed=True)
    summary.update(ok=True,tool_calls=len(events),seconds=round(time.monotonic()-start,3))
    write(out/"summary.json",summary)
    return summary

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("task",choices=["A05","A09","A10"])
    p.add_argument("source",type=Path)
    p.add_argument("out",type=Path)
    if not __debug__:p.error("Enable assertions")
    opts=p.parse_args()
    print(json.dumps(run(opts.task,opts.source.resolve(),opts.out.resolve()),ensure_ascii=False))
