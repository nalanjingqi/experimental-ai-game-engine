#!/usr/bin/env python3
"""A01–A04, A06. Deterministic scene-authoring tasks run only inside fresh copies of the 2.1 sample."""
import argparse
import os
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

PLAN=json.loads(os.environ.get("VENUS_TRIAL_PLAN","{}"))
ROOT=Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
from engine import api, state, workspace


def require(ok, reason):
    if not ok:
        raise AssertionError(reason)


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def distance(point, line):
    result = math.inf
    for (x, z), (u, v) in zip(line, line[1:]):
        dx, dz = u - x, v - z
        f = max(0., min(1., ((point[0] - x) * dx + (point[1] - z) * dz) / max(1e-12, dx*dx + dz*dz)))
        result = min(result, math.dist(point, [x + dx * f, z + dz * f]))
    return result


def position(row):
    return [row["position_m"][0], row["position_m"][2]]


class Trial:
    def __init__(self, task, out):
        self.task = task
        self.out = out
        self.calls = []
        self.repairs = 0
        self.start = time.monotonic()

    def call(self, name, **params):
        self.calls.append({"tool": name, "params": params})
        result = api.invoke(name, params)
        self.calls[-1]["reply"] = result
        require(result["ok"], str(result.get("error")))
        return result["result"]

    def entity(self, eid):
        return self.call("scene.query", id=eid)["items"][0]

    def change(self, name, **params):
        return self.call(name, request_id=f"{self.task}.{len(self.calls)}",
                         base_revision=state.load()["revision"], **params)

    def edit(self, *ops):
        return self.change("scene.apply", operations=list(ops))

    def frame(self, folder, **view):
        if not view:
            view = {"view": {"position": [3, 13, 15], "target": [3, 2, 9.5], "fov": 46}}
        return self.call("frame.capture", width=720, height=450, time_s=0,
                         output=str(self.out / folder), **view)

    def ground(self, points):
        samples = self.call("scene.spatial", mode="ground", points_xz=points)["samples"]
        require(len(samples) == len(points) and all(p["hit"] for p in samples), "Ground sample missed")
        return samples

    def check_edit(self, initial, allowed):
        current = state.load()
        before = {e["id"]:e for e in initial["entities"]}
        after = {e["id"]:e for e in current["entities"]}
        changes = {eid for eid in before.keys() | after.keys() if before.get(eid) != after.get(eid)}
        require(changes == set(allowed), "Edits out of scope or missing {0}".format(f"{changes}"))
        require(current["revision"] == initial["revision"] + 1, "Expected one commit")
        require(all(current[k] == v for k,v in initial.items() if k not in ("entities","history","revision")),
                "Environment, camera or global state changed")
        delta = current["history"][-1]["receipt"]
        save(self.out / "change.json", delta)
        require(delta["content_sha256"] == state.content_hash(current), "Revision hash mismatch")
        self.last = delta
        return after

    def branch(self, points, width):
        return {"op":"add_path", "id":"trial.branch", "name":"Coastal Road", "points_xz":points,
                "width_m":width, "elevation_offset_m":.045, "collision":"auto",
                "material":{"base_color":"#E3BB72","roughness":.84}}

    def walk(self, waypoints):
        actions = [{"type":"wait","seconds":.4}]
        actions += [{"type":"move_to","navigation":"direct","target_xz":pt,"auto_jump":False,
                     "tolerance_m":.22,"timeout_s":6} for pt in waypoints]
        actions.append({"type":"wait","seconds":.3})  # Persist the final arrival in the sampled trajectory.
        result = self.call("playtest.run", route="custom", actions=actions, headless=True,
                           output=str(self.out / "walk"))
        steps = [a for a in result["action_results"] if a["type"]=="move_to"]
        require(len(steps)==len(waypoints) and all(a["ok"] and a["final_distance_m"]<=.22 for a in steps),
                "Did not reach every waypoint")
        samples = json.loads(Path(result["trajectory"]).read_bytes())["samples"]
        require(len(samples) > 10 and all(not any(s[k] for k in ("gliding","climbing","swimming"))
                  and "jump" not in s["action_state"].lower() for s in samples), "Walk violated constraints")
        require(all(math.dist(a["position_m"],b["position_m"]) < .45 for a,b in zip(samples,samples[1:])),
                "Trajectory jump")
        return samples

    def A01(self):
        view = {"camera":"camera.trail", "target":"observatory"}
        ref = self.frame("reference", **view)["visibility"]
        tree = "trial.new_fir"
        if PLAN:require(PLAN["id"]==tree,"Keep other objects unchanged")
        seed = self.entity("fir.0")
        self.change("asset.place", asset=seed["asset"]["id"], id=tree,
                    at_xz=[-.5,6.3], scale=[1.22]*3, collision="auto")
        initial = state.load()
        before = self.frame("obstructed", **view)["visibility"]
        minimum = math.ceil(.95 * ref["visible_pixels"])
        require(0 < ref["visible_pixels"] and before["visible_pixels"] < minimum and
                any(o["id"] == tree and o["pixels"] > 0 for o in before["occluders"]), "Tree failed to block target")
        proposal = self.change("scene.propose", title="Move spruce from entrance",
            steps=[{"op":"scene.compose","action":"clear_sightline", **view,
                    "ids":[PLAN.get("id",tree)],"clearance_m":PLAN.get("clearance_m",3.1),"strategy":"shift_lateral"}],
            views=[{**view,"width":720,"height":450,"time_s":0,"min_visible_pixels":minimum}],
            auto_repair=True, repair_ids=[tree])
        self.repairs = len(proposal["repairs"])
        require(proposal["status"] == "pending" and proposal["affected_ids"] == [tree], proposal["issues"])
        self.call("scene.accept", proposal_id=proposal["proposal_id"])
        current = self.check_edit(initial, [tree])
        require(current[tree].get("visible",True) and all(c["field"]=="transform.offset_m"
                for c in self.last["changes"]), "Only the selected tree may move")
        final = self.frame("restored", **view)["visibility"]
        require(final["visible_pixels"] >= minimum, "Entrance visibility below 95 percent")
        save(self.out / "visibility.json", {"baseline":ref,"blocked":before,"final":final,"threshold":minimum})
        return {"baseline_pixels":ref["visible_pixels"],"blocked_pixels":before["visible_pixels"],
                "final_pixels":final["visible_pixels"], "restored_fraction":final["visible_pixels"]/ref["visible_pixels"]}

    def A02(self):
        z=8.5
        branch=[[0,z],[5.5,z]]
        self.edit(self.branch(branch, 1.8), {"op":"terrain_sculpt","id":"ground","mode":"append","stamps":[
            {"type":"ridge","points_xz":[[1.35,z-1],[1.35,z+1]],"height_m":1.35,"width_m":2.5}]})
        initial=state.load()
        grid = [[x*.25,z+dz] for dz in (-.45,0,.45) for x in range(19)]
        protected = [[i * .5, z + dz] for dz in (-5.,5.) for i in range(11)]
        baseline = self.ground(protected)
        before=self.ground(grid)
        reference=self.ground([[0,z+2.2]])[0]
        lift=self.entity("promenade")["path"]["elevation_offset_m"]
        target=reference["y_m"] - lift
        require(max(p["y_m"] for p in before)-min(p["y_m"] for p in before)>.8,"Height mismatch not reproduced")
        self.frame("before")
        self.edit({"op":"terrain_sculpt","id":"ground","mode":"append","stamps":[
            {"type":PLAN.get("stamp","flatten_path"),"points_xz":branch,"width_m":PLAN.get("width_m",3.2),
             "target_y_m":PLAN.get("target_y_m",target),"blend_m":PLAN.get("blend_m",1.3)}]})
        self.check_edit(initial, ["ground"])
        after=self.ground(grid)
        reopened=[]
        for group in (grid,protected):
            probes = {"mode":"ground","points_xz":group}
            self.calls.append({"tool":"scene.spatial","params":probes,"reopen":True})
            raw = subprocess.run([sys.executable, str(ROOT / "venus"), "--project", str(workspace.ROOT),
                                  "scene.spatial", json.dumps(probes)], capture_output=True, text=True, timeout=60)
            self.calls[-1]["reply"] = reply = json.loads(raw.stdout)
            require(raw.returncode==0 and reply["ok"],reply)
            reopened.extend(reply["result"]["samples"])
        require(len(reopened)==len(grid)+len(protected) and all(s["hit"] for s in reopened), "Incomplete terrain after reopening")
        drift = max(abs(p["y_m"] - q["y_m"]) for p,q in zip(after, reopened))
        protected_drift = max(abs(p["y_m"] - q["y_m"]) for p,q in zip(baseline,reopened[len(grid):]))
        require(drift < .001 and protected_drift < .001, "Junction or protected height changed")
        save(self.out / "ground.json", {"reference":reference,"before":before,"after":after,
                "protected":baseline,"reopened":reopened})
        maximum=max(p["slope_deg"] for p in after)
        spread=max(p["y_m"] for p in after)-min(p["y_m"] for p in after)
        require(maximum<3 and spread<.02 and all(p["walkable"] for p in after), (maximum,spread))
        self.frame("after")
        samples=self.walk([[0,z],[4.4,z],[0,z],[0,11.3]])
        seam=[s for s in samples if .45<s["position_m"][0]<2.6]
        require(len(seam)>=12 and all(s["on_floor"] for s in seam) and
                min(s["velocity_mps"][0] for s in seam)<-1 and max(s["velocity_mps"][0] for s in seam)>1,
                "Junction not crossed in both directions")
        return {"protected_points":len(protected),"protected_drift_m":protected_drift,"reopen_drift_m":drift,
                "before_height_range_m":max(p["y_m"] for p in before)-min(p["y_m"] for p in before),
                "height_range_m":spread,"max_slope_deg":maximum,"seam_samples":len(seam),"trajectory":"walk/trajectory.json"}

    def A03(self):
        start, end = [0,11.55], [6.55,8.5]
        width=1.3
        flower=self.entity("blossom.3_13")
        initial_line=[start,flower["position_xz_m"],end]
        self.edit(self.branch(initial_line,width))
        initial=state.load()
        self.frame("before")
        ids=[e["id"] for e in initial["entities"] if e["id"].startswith(("blossom.","trail.light_"))]
        obstacles=self.call("scene.spatial", mode="bounds", ids=ids, include_ground=False,limit=len(ids))["items"]
        require({o["id"] for o in obstacles}==set(ids),"Protected objects missing")
        circles=[([o["center_m"][0],o["center_m"][2]], math.hypot(o["size_m"][0],o["size_m"][2])*.5+.12)
                 for o in obstacles]
        def margin(line):
            return min(distance(center,line)-r-width*.5 for center,r in circles)
        require(margin(initial_line)<0, "Flower overlap not reproduced")
        candidates=[]
        for i in range(27):
            for j in range(9):
                line=[start,[2+j*.35,10+i*.15],end]
                if margin(line) >= max(.03,PLAN.get("min_margin_m",.03)):
                    candidates.append((math.dist(start,line[1])+math.dist(line[1],end),line))
        require(candidates, "No route around protected zone")
        require(PLAN.get("objective","shortest") in ("shortest","widest"),"Unknown road objective")
        chosen=(max(candidates,key=lambda pair:margin(pair[1])) if PLAN.get("objective")=="widest" else min(candidates))[1]
        self.edit({"op":PLAN.get("op","update_path"),"id":"trial.branch","points_xz":chosen})
        current=self.check_edit(initial, ["trial.branch"])
        road=current["trial.branch"]["path"]
        line=road["points_xz"]
        require(line[0]==start and line[-1]==end and road["width_m"]==width and margin(line)>=0, "Road edge enters protected area")
        self.frame("after")
        save(self.out/"clearance.json",{"before":initial_line,"after":line,"width_m":width,
                                      "zones":dict(zip([o["id"] for o in obstacles],circles)),"clearance_m":margin(line)})
        samples=self.walk(line)
        require(math.dist([samples[-1]["position_m"][i] for i in (0,2)],end)<.25, "Incomplete route")
        return {"trajectory":"walk/trajectory.json","zones":len(circles),"before_margin_m":margin(initial_line),"edge_margin_m":margin(line),
                "start":start,"end":end,"bend":line[1]}

    def A04(self):
        points=[[0,11.55],[7.2,11.55]]
        self.edit(self.branch(points,1.8))
        initial=state.load()
        self.frame("before")
        road=self.entity("trial.branch")["path"]
        main=self.entity("promenade")["path"]
        lamp=self.entity("trail.light_01")["asset"]
        start,end=road["points_xz"]
        direction=[(b-a)/math.dist(start,end) for a,b in zip(start,end)]
        normal=[-direction[1],direction[0]]
        spacing, setback=3.5,1.45
        anchors=[[start[j]+direction[j]*(2.6+i*spacing)+normal[j]*setback for j in range(2)] for i in range(2)]
        if PLAN:
            require(PLAN["support"]=="ground" and len(PLAN["anchors_xz"])==2 and
                    all(math.dist(a,b)<.01 for a,b in zip(anchors,PLAN["anchors_xz"])), "Lamp direction or support mismatch")
            anchors=PLAN["anchors_xz"]
        supports=self.ground(anchors)
        ids=["trial.light.1","trial.light.2"]
        steps=[{"op":"asset.place","id":eid,"asset":lamp["id"],"collision":"auto",
                "at_xyz":[x,g["y_m"],z]} for eid,(x,z),g in zip(ids,anchors,supports)]
        self.change("scene.transaction",steps=steps)
        self.check_edit(initial,ids)
        boxes=self.call("scene.spatial",mode="bounds",ids=ids,include_ground=True)["items"]
        require(len(boxes)==2 and all(b["visible"] and b["has_collider"] for b in boxes),"Lamp count or state mismatch")
        measured=math.dist(position(boxes[0]),position(boxes[1]))
        require(abs(measured-spacing)<.01,"Spacing mismatch")
        for box in boxes:
            require(abs(distance(position(box),points)-setback)<.01, "Setback mismatch")
            require(box["ground_entity"]=="ground" and abs(box["height_above_ground_m"])<.01, "Lamps off ground")
            radius=math.hypot(box["size_m"][0],box["size_m"][2])*.5
            for path in (main,road):
                require(distance(position(box),path["points_xz"]) > radius + path["width_m"]*.5,"Lamp obstructs path")
        self.frame("after")
        save(self.out/"supports.json",{"bounds":boxes,"requested_spacing_m":spacing,"requested_setback_m":setback})
        samples=self.walk([start,[6.9,start[1]],start])
        require(any(s["position_m"][0]>=6.5 for s in samples),"Round trip incomplete")
        return {"spacing_m":measured,"setback_m":setback,"trajectory":"walk/trajectory.json",
                "max_contact_error_m":max(abs(b["height_above_ground_m"]) for b in boxes)}

    def A06(self):
        if PLAN:
            require(PLAN==dict(tool="model.reimport",op="replace_model",scope="unlocked",rollback="scene.revert"),
                    "Tool or update scope mismatch")
        from model_history import Sources
        result = Sources().exercise_bulk(workspace.ROOT, self.calls)
        receipt = result.pop("receipt")
        self.last = result.pop("undo")
        save(self.out/"change.json", receipt)
        save(self.out/"undo.json", self.last)
        return {**result, "updated_sha256":receipt["content_sha256"], "undo_sha256":self.last["content_sha256"]}

    def run(self):
        data=getattr(self,self.task)()
        require(0<=self.repairs<=2,"More than two repairs")
        return {"ok":True,"task":self.task,"repairs":self.repairs,"tool_calls":len(self.calls),
                "revision":self.last["revision"],"scene_sha256":self.last["content_sha256"],
                "elapsed_s":round(time.monotonic()-self.start,3),**data}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("task", choices=("A01","A02","A03","A04","A06"))
    parser.add_argument("source",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    source=args.source.resolve()
    out=args.output.resolve()
    require(not out.is_relative_to(source),"Output inside input project")
    out.mkdir(parents=True,exist_ok=False)
    trial=Trial(args.task,out)
    try:
        with tempfile.TemporaryDirectory(prefix="venus-creation-") as tmp:
            target=Path(tmp)/"sample"
            shutil.copytree(source,target,ignore=shutil.ignore_patterns(".venus","*.lock",".DS_Store"))
            with workspace.use_project(target):
                result=trial.run()
    except Exception as exc:
        result={"ok":False,"task":args.task,"repairs":trial.repairs,"tool_calls":len(trial.calls),"error":str(exc)}
    save(out/"calls.json",trial.calls)
    save(out/"result.json",result)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__=="__main__":
    sys.exit(main())
