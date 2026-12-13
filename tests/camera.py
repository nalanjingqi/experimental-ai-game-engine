"""Regress the occluded approach cameras and cross-floor camera editing."""
import copy
import json
from pathlib import Path
import shutil
import statistics
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from engine import api,camera25,frames,state,workspace,story_world25,islands24,terrain


def exercise(project,out):
    out.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="v25shot-") as folder:
        tmp=Path(folder)
        copy_to=tmp/"sample"
        shutil.copytree(project,copy_to,ignore=shutil.ignore_patterns(".venus","Proof"))
        with workspace.use_project(copy_to):
            doc=state.load()
            baseline=state.content_hash(doc)
            fresh=api.call("camera.clearance",{})
            assert fresh["blocked"]==0 and len(fresh["checks"])==10
            def set_op(key,pos):
                cam=next(c for c in doc["cameras"] if c["id"]=="view."+key)
                return dict(id=cam["id"],op="camera_set",position=pos,target=cam["target"])
            bad=[]
            for k in ("seal1","seal2"):
                x,z=doc["adventure"]["nodes"][k]["xz"]
                # A fixed height can clear both hills on another seed. Put each
                # eye inside its own terrain to exercise the same obstruction.
                eye_x,eye_z=x-10,z+11
                eye_y=terrain.scene_ground_y(doc,eye_x,eye_z,0)-1
                bad.append(set_op(k,[eye_x,eye_y,eye_z]))
            def update(request,operations,rev):
                return api.call("scene.apply",dict(request_id=request,operations=operations,base_revision=rev))
            update("reproduce",bad+[set_op("vault",[2,-11,10])],0)
            assert next(c for c in state.load()["cameras"] if c["id"]=="view.vault")["layer"]==-1
            first=api.call("camera.clearance",{})
            assert first["blocked"]==2 and len(first["operations"])==2
            assert {op["id"] for op in first["operations"]}=={"view.seal1","view.seal2"}
            assert state.load()["revision"]==1
            def render(name):
                r=frames._playtest_custom(state.load(),dict(width=960,height=540,actions=[
                    dict(type="capture",camera="view."+k,label=k) for k in ["seal1","seal2"]],
                    output=str(out/name)))
                def spread(path):
                    w,h,data=frames.read_png_rgb(path)
                    return round(statistics.pstdev([sum(data[(y*w+x)*3:(y*w+x+1)*3])/3
                         for y in range(h//4,h*3//4,8) for x in range(w//4,w*3//4,8)]),2)
                return {k:spread(v) for k,v in r["images"].items()}
            before=render("before")
            update("correct",first["operations"],first["base_revision"])
            corrected=api.call("camera.clearance",{})
            assert not corrected["blocked"] and not corrected["operations"]
            repaired=render("repaired")
            assert min(repaired.values())>8 and repaired["seal1"]>before["seal1"],(repaired,before)
            api.call("scene.revert",dict(request_id="undo",base_revision=2,to_revision=0))
            assert state.content_hash(state.load())==baseline
            after=render("after")
            assert min(after.values())>8 and after["seal1"]>before["seal1"]
        # Check multiple terrain/seed extremes against production terrain stamps.
        scans=[]
        for seed in range(24):
            graph=story_world25.plan(dict(seed=seed,preset="echoes" if seed%2 else "letters",radius_m=(36,64,92)[seed%3]))
            folder=tmp/("case"+str(seed))
            workspace.create(folder,"Retest","sandbox")
            with workspace.use_project(folder):
                d=islands24.compile_world(graph,"Retest")
                scan=camera25.scan(d,d["cameras"])
                scans.append(dict(seed=seed,checks=len(scan["checks"]),blocked=scan["blocked"]))
                assert scan["blocked"]==0,(seed,scan)
        summary=dict(ok=True,fresh=fresh,reproduced=first,corrected=corrected,contrast_before=before,contrast_after=after,contrast_repaired=repaired,
                     cases=scans,samples=sum(r["checks"] for r in scans),undo=True,floor_preserved=True)
        (out/"report.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2))
        print(before,after,summary["samples"],flush=True)


if __name__=="__main__":exercise(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
