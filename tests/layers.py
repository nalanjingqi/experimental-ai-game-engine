"""B5 prototype. Exercise real routes, collision floors and native save serialization in two levels."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from engine import api, state, terrain, workspace, world23, frames


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def setup(path):
    workspace.create(path,"Two-Level Ferry","blank")
    with workspace.use_project(path):
        world23.enable(64)
        api.call("world.patch",dict(request_id="surface",base_revision=0,
            operations=[dict(op="translate",space="world",id="ground",delta_m=[32,0,32]),
                        dict(op="terrain_sculpt",id="ground",size_m=[64,64],base_y_m=0,resolution=64),
                        dict(op="add_player",id="actor.player",at_xz=[60,32],use_mannequin=False)]))
        api.call("world.patch",dict(request_id="entry",base_revision=1,tiles=[
            dict(id="shore",cell_id="1,0",entrance_xz=[68,32]),
            dict(id="cave.west",cell_id="0,0,-1",base_y_m=-16,entrance_xz=[60,32]),
            dict(id="cave.east",cell_id="1,0,-1",base_y_m=-16,entrance_xz=[68,32])]))
        assert state.load()["revision"]==2


def test_routes(project,out):
    results=[]
    with workspace.use_project(project):
        raw=state.load()
        for level,expected in ((0,["ground","shore"]),(-1,["cave.west","cave.east"])):
            label="surface" if level==0 else "cave"
            ground_y=level*16
            summary=api.call("world.summary",dict(layer=level))
            picks=api.call("world.query",dict(layer=level,kind="blank_ground"))
            ids=[row["id"] for row in picks["items"]]
            assert ids==expected,ids
            assert len(summary["cells"])==2
            assert terrain.scene_ground_y(raw,60,32,layer=level)==ground_y
            assert terrain.scene_ground_y(raw,68,32,layer=level)==ground_y
            params=dict(layer=level,goal_xz=[68,32],max_seconds=45)
            plan=api.call("world.route",params)
            assert [r["xz"] for r in plan["legs"]]==[[64,32],[68,32]],plan
            r=api.call("playtest.explore",dict(params,checkpoint_return=True))
            report=json.loads(Path(r["report"]).read_bytes())
            traj=json.loads(Path(r["trajectory"]).read_bytes())["samples"]
            shutil.copy2(r["report"],out/(label+"-playtest.json"))
            shutil.copy2(r["trajectory"],out/(label+"-trajectory.json"))
            floors=sorted({p["floor_entity"] for p in traj if p["floor_entity"]})
            ys=[p["position_m"][1] for p in traj]
            end_y=report["player_end_m"][1]
            restored=(r["verified"] and r["results"][-1]["type"]=="restore" and r["results"][-1]["ok"]
                      and r["results"][-1]["tick"]==r["results"][-3]["tick"])
            clean=set(floors)==set(ids) and max(abs(y-ground_y) for y in ys+[end_y])<.12
            row=dict(layer=level,ids=ids,cells=[r["id"] for r in summary["cells"]],leg_count=len(plan["legs"]),
                     entrances=[t for e in summary["cells"] for t in e.get("entrances",[])],
                     actual_floor_ids=floors,expected_height_m=ground_y,min_y=min(ys),max_y=max(ys),
                     restored_end_m=report["player_end_m"],route_passed=r["verified"],failure=r.get("failure"),
                     restore_passed=bool(restored),floor_passed=clean)
            print(row,flush=True)
            results.append(row)
            doc={**raw,"surface_layer":level,"entities":[e for e in raw["entities"]
                    if e.get("layer",0)==level or e["kind"] in ("player","traveler")]}
            (out/(label+".json")).write_text(json.dumps(doc,ensure_ascii=False,separators=(",",":")))
        absent=api.invoke("world.route",dict(layer=-2,goal_xz=[68,32]))
        assert not absent["ok"] and absent["error"]["code"]=="unknown_region"
        return dict(native_binary_sha256=digest(Path(frames.native_binary())),unknown_layer_rejected=True,
                    world_id=raw["world_id"],routes=results,source_sha256=state.content_hash(raw))


def native_slots(folder,project,checkpoint=None):
    swift=ROOT/"native/Sources"
    sources=sorted(s for s in swift.glob("*.swift") if s.name!="main.swift")
    if checkpoint:
        sources=[checkpoint if f.name=="WorldCheckpoint.swift" else f for f in sources]
    target=folder/"probe"
    cmd=["nice","-n","10","swiftc","-j","2","-Onone","-swift-version","5","-parse-as-library",
         "-module-name","VenusEngine",*map(str,sources),str(Path(__file__).with_suffix(".swift").resolve()),"-o",str(target)]
    proc=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True,timeout=300)
    if proc.returncode:
        raise RuntimeError((proc.stdout+proc.stderr)[-2400:])
    home=folder/"home"
    home.mkdir(exist_ok=True)
    with workspace.use_project(project):
        env=workspace.runtime_env()
    env.update(VENUS_ENGINE_HOME=str(ROOT),HOME=str(home),CFFIXED_USER_HOME=str(home))
    def phase(action):
        result=subprocess.run([str(target),str(folder),action],cwd=ROOT,env=env,
                              capture_output=True,text=True,timeout=30)
        if result.returncode:
            raise RuntimeError((result.stdout+result.stderr)[-2000:])
        return json.loads(result.stdout.strip().splitlines()[-1])
    written=phase("write")
    loaded=phase("read")
    loaded["checkpoint_swift_sha256"]=digest(checkpoint or swift/"WorldCheckpoint.swift")
    print(written,loaded,flush=True)
    return loaded


def verify_slots(results):
    ok=results["slots_distinct"] and results["surface_layer"]==0 and results["cave_layer"]==-1
    for k in ("same_surface","same_cave","legacy_surface"):
        ok=ok and results[k]["accepted"]
    for k in ("surface_to_cave","cave_to_surface","retagged_cave_to_surface","legacy_to_cave"):
        ok=ok and not results[k]["accepted"] and results[k]["unchanged"]
    if results["isolated_home"]:
        ok=ok and results["f6_surface"]==[62,0,32] and results["f6_cave"]==[62,-16,32]
    return bool(ok)


def save_report(folder,project,out,route_results,slot_results,helper=world23):
    checks={}
    with workspace.use_project(project):
        for label,layer in (("surface",0),("cave",-1)):
            saved=folder/(label+".save.json")
            check=helper.dispatch("world.checkpoint",dict(path=str(saved)))
            path=folder/"home"/"Library/Application Support/Venus/Checkpoints"/check["slot_name"]
            if slot_results["isolated_home"]:
                assert path.exists(),path
                assert json.loads(path.read_bytes())==json.loads(saved.read_bytes())
            checks[label]={k:check.get(k) for k in ("slot_name","surface_layer","world_id","source_sha256","compatible")}
            shutil.copy2(saved,out/saved.name)
    ok=all(row["route_passed"] and row["restore_passed"] and row["floor_passed"] for row in route_results["routes"])
    ok=ok and verify_slots(slot_results) and checks["surface"]["slot_name"]!=checks["cave"]["slot_name"]
    report=dict(**route_results,ok=ok,checkpoint=slot_results,python_checkpoint=checks)
    (out/"B5.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    if not ok:
        raise SystemExit("B5 floor, navigation or save isolation failed")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    out=args.output.resolve()
    out.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="venus-b5-") as tmp:
        root=Path(tmp).resolve()
        project=root/"world"
        setup(project)
        route=test_routes(project,out)
        for name in ("surface.json","cave.json"):
            shutil.copy2(out/name,root/name)
        slots=native_slots(root,project)
        save_report(root,project,out,route,slots)
