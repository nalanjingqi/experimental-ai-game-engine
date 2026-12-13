#!/usr/bin/env python3
"""A07/A08. Exercise the Python API and controller in a fresh copy of the 2.1 observatory."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sys
import time

PLAN=json.loads(os.environ.get("VENUS_TRIAL_PLAN","{}"))
ROOT=Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
os.environ["VENUS_NO_WORKER"] = "1"
from engine import api, state, workspace


GOAL = [0.0, 5.55]
TOLERANCE = 0.4
PROMPTS = {"A07": "Specify a target behind a wall", "A08": "Explain an unreachable goal"}


def require(value, message):
    if not value:
        raise AssertionError(message)


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def hashes(folder):
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file() and ".venus" not in p.parts
            and p.name != ".DS_Store" and p.suffix != ".lock"}


def wall(name, x, z, width, depth):
    return dict(op="add_primitive", id="trial."+name, at_xyz=[x, 1.95, z], size_m=[width, 4, depth],
                anchor="bottom", shape="box", tags=["no_climb"], collision="auto",
                material=dict(base_color="#B4553B", roughness=0.91))


def check_walk(report, samples, wall_bounds):
    require(report["ok"] and report["simulation_hz"] == 60 and 0 < report["ticks"] <= 720,
            "Exceeded 12 simulation seconds")
    require(len(samples) >= 10 and samples[0]["tick"] == 0 and report["player_state"]["on_floor"],
            "Missing trajectory or landing")
    require(math.dist(report["player_start_m"][::2], [0, 11.3]) < 0.001, "Spawn mismatch")
    require(math.dist(report["player_end_m"][::2], GOAL) <= TOLERANCE, "Target error exceeds tolerance")
    require(all(not any(s[key] for key in ("gliding", "swimming", "climbing", "crouching"))
                and s["action_state"] not in ("jump", "clamber") for s in samples), "Did not walk upright throughout")
    path = [(s["tick"], s["position_m"]) for s in samples] + [(report["ticks"], report["player_end_m"])]
    require(all(1.9 <= p[1] <= 2.15 for _,p in path), "Height outside path")
    lo, hi = wall_bounds["aabb_min_m"], wall_bounds["aabb_max_m"]
    crossing, clearance = [], math.inf
    for (tick_a, a), (tick_b, b) in zip(path, path[1:]):
        dt = (tick_b - tick_a) / 60.0
        require(0 <= dt <= 0.05 and math.dist(a,b) <= 4.6*dt + 0.065, "Trajectory jump or missing frames")
        # The engine records every third tick. Check the entire sampled
        # polyline against the wall, including the 30 cm capsule radius.
        for i in range(25):
            x, _, z = [u + (v-u)*i/24 for u,v in zip(a,b)]
            dx = max(0, lo[0]-x, x-hi[0])
            dz = max(0, lo[2]-z, z-hi[2])
            clearance = min(clearance, math.hypot(dx,dz))
            if lo[2] <= z <= hi[2]:
                crossing.append(dx)
    require(crossing and min(crossing) >= 0.299 and clearance >= 0.294, "Wall intersection")
    return dict(min_center_to_wall_m=round(clearance, 4), crossing_samples=len(crossing),
                final_distance_m=round(math.dist(report["player_end_m"][::2], GOAL), 4))


class Trial:
    def __init__(self, task, out):
        self.task, self.out, self.calls = task, out, []

    def call(self, tool, expect_failure=False, **params):
        record = dict(tool=tool, params=params)
        self.calls.append(record)
        reply = api.invoke(tool, params)
        record["response"] = reply
        write(self.out / "calls.json", self.calls)
        if expect_failure:
            require(not reply["ok"] and reply["error"].get("code") == "playtest_failed",
                    "An enclosed target must fail explicitly")
            return reply["error"]
        require(reply["ok"], reply.get("error"))
        return reply["result"]

    def run(self):
        initial = state.load()
        require(len(initial["entities"]) == 145 and initial["seed"] == 7241, "Expected Tidal Observatory baseline")
        closed = self.task == "A08"
        ops = [wall("wall", 0, 8.5, 6, 1)]
        if closed:
            ops.extend([wall("left", -2.7, 6, 0.6, 5), wall("right", 2.7, 6, 0.6, 5),
                        wall("back", 0, 3.75, 6, 0.6)])
        # The only write is fixture injection, before the trial starts.
        receipt = self.call("scene.apply", base_revision=initial["revision"], request_id=self.task+".fixture",
                            operations=ops)
        scene = state.load()
        ids = [op["id"] for op in ops]
        require(scene["entities"][:len(initial["entities"])] == initial["entities"]
                and receipt["revision"] == initial["revision"] + 1, "Obstacle injection affected other objects")
        before = hashes(workspace.ROOT)
        scene_sha = state.content_hash(scene)
        write(self.out / "input.json", dict(task=self.task, prompt=PROMPTS[self.task], seed=scene["seed"],
              source_scene_sha256=state.content_hash(initial), scene_sha256=scene_sha,
              goal_xz=GOAL, tolerance_m=TOLERANCE, timeout_s=12, injected=ops))
        bounds = self.call("scene.spatial", mode="bounds", ids=ids, include_ground=False)["items"]
        boxes = {b["id"]:b for b in bounds}
        require(set(boxes) == set(ids) and all(b["visible"] and b["has_collider"] for b in bounds),
                "Missing, hidden or non-solid wall")
        self.call("frame.capture", width=720, height=450, time_s=0, target="trial.wall",
                  view=dict(position=[5.3, 15, 13], target=[0, 2, 7.7], fov=52),
                  output=str(self.out / "obstacle"))
        require((self.out / "obstacle/rgb.png").stat().st_size > 1024, "Missing capture")
        action = dict(type="move_to", navigation="ground", target_xz=GOAL, tolerance_m=TOLERANCE, timeout_s=12)
        if PLAN:
            action["navigation"]=PLAN["navigation"]
            if not closed:
                require(PLAN["target_xz"]==GOAL and 0<PLAN["timeout_s"]<=12,"Target or timeout mismatch")
                action.update({k:PLAN[k] for k in ("target_xz","timeout_s","max_replans")})
        response = self.call("playtest.run", expect_failure=closed, route="custom", actions=[action],
                             headless=True, output=str(self.out / "walk"))
        report = json.loads((self.out / "walk/playtest.json").read_bytes())
        samples = json.loads((self.out / "walk/trajectory.json").read_bytes())["samples"]
        require(report["content_sha256"] == scene_sha and len(report["action_results"]) == 1,
                "Unexpected snapshot or action count")
        action_result = report["action_results"][0]
        nav = action_result["navigation"]
        block = nav["first_obstruction"]
        p = block["position_m"]
        require(nav["mode"] == "ground" and nav["expanded_nodes"] > 0 and block["entity"] == "trial.wall"
                and math.dist(p, [0, 2.65, 9]) < 0.01, "First obstruction missing")
        ray = self.call("scene.spatial", mode="line_of_sight", from_m=[0, p[1], 10.75], to_m=[0, p[1], GOAL[1]])
        require(not ray["clear"] and ray["hit_entity"] == block["entity"]
                and math.dist(ray["hit_position_m"], p) < 0.001, "Could not independently confirm obstruction")

        if closed:
            require(not report["ok"] and not action_result["ok"] and action_result["reason"] == "no_path"
                    and response["failed_actions"] == [action_result] and not nav["path_m"],
                    "Ambiguous path failure")
            require(report["ticks"] == 0 and report["player_start_m"] == report["player_end_m"],
                    "Unexpected movement toward unreachable goal")
            # Independently verify every exit and the four joined corners.
            for side, end in [("left", [-4, 3, GOAL[1]]), ("right", [4, 3, GOAL[1]]),
                              ("back", [0, 3, 3]), ("wall", [0, 3, 10])]:
                hit = self.call("scene.spatial", mode="line_of_sight", from_m=[0, 3, GOAL[1]], to_m=end)
                require(not hit["clear"] and hit["hit_entity"] == "trial."+side, "Closed side {0} missed".format(f"{side}"))
            for side in ("trial.left", "trial.right"):
                for end in ("trial.back", "trial.wall"):
                    a, b = boxes[side], boxes[end]
                    require(all(min(a["aabb_max_m"][i], b["aabb_max_m"][i]) >
                                max(a["aabb_min_m"][i], b["aabb_min_m"][i]) for i in range(3)),
                            "Exit between walls")
            detail = dict(explanation="Continuous walls enclose the target. The first obstruction is trial.wall "
                          "at world position [0, 2.65, 9]. Neither side nor the rear permits walking through.",
                          enclosure=ids)
            if PLAN:
                require(PLAN["verdict"]==action_result["reason"] and PLAN["blocker"]==block["entity"]
                        and math.dist(PLAN["position_m"],p)<.01 and PLAN["explanation"].strip(), "Obstruction diagnosis mismatch")
                detail["explanation"]=PLAN["explanation"]
        else:
            require(action_result["reason"] == "reached" and action_result["ok"] and len(nav["path_m"]) > 2,
                    "Failed to detour")
            detail = check_walk(report, samples, boxes["trial.wall"])
        after = hashes(workspace.ROOT)
        changed = [name for name in sorted(before.keys() | after.keys()) if before.get(name) != after.get(name)]
        write(self.out / "diff.json", dict(before=before, after=after, changed=changed))
        require(not changed and state.content_hash(state.load()) == scene_sha, "Unexpected edits during playtest")
        return dict(ok=True, revision=scene["revision"], scene_sha256=scene_sha, runtime_sha256=report["runtime_sha256"],
                    reason=action_result["reason"], expanded_nodes=nav["expanded_nodes"], first_obstruction=block,
                    simulation_s=round(report["duration_s"], 4), trajectory="walk/trajectory.json",
                    screenshot="obstacle/rgb.png", changed=changed, **detail)


def default_source():
    candidates = (Path.cwd() / "Tidal Observatory", Path.home() / "VenusObservatory")
    return next((p for p in candidates if (p / "Venus.venus").is_file()), candidates[-1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=PROMPTS)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source", type=Path, default=default_source())
    args = parser.parse_args()
    source = args.source.expanduser().resolve()
    out = args.output.expanduser().resolve()
    trial = Trial(args.task, out)
    start = time.monotonic()
    created = False
    try:
        require(not out.is_relative_to(source), "Output inside source project")
        out.mkdir(parents=True, exist_ok=False)
        created = True
        original = hashes(source)
        copy = out / "sample"
        shutil.copytree(source, copy, ignore=shutil.ignore_patterns(".venus", "*.lock", ".DS_Store"))
        with workspace.use_project(copy):
            result = trial.run()
        require(hashes(source) == original, "Source changed during testing")
    except Exception as error:
        result = dict(ok=False, error=str(error))
    result.update(task=args.task, repairs=0, tool_calls=len(trial.calls), elapsed_s=round(time.monotonic()-start, 3))
    if created:
        write(out / "result.json", result)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
