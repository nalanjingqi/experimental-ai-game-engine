#!/usr/bin/env python3
"""Single-process accelerated 60 Hz soak test and live-session recovery."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
from engine import api, state

HZ = 60
MOVE = dict(navigation="ground", steps=480, tolerance_m=0.4)
GOALS = [[0,-5],[0,5]]


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+"\n",encoding="utf-8")


def wall(name, width, z):
    return dict(op="add_primitive", id=name, at_xyz=[0,0,z], anchor="bottom", shape="box",
                tags=["no_climb"], collision="auto", size_m=[width,4,1])


def rss_mib(pid):
    # On macOS ps reports resident memory in KiB, including shared resident pages.
    value = subprocess.check_output(["/bin/ps","-o","rss=","-p",str(pid)],text=True)
    return round(int(value.strip())/1024, 3)


def regression_key(row):
    p = row["player"]
    return {k:p[k] for k in ("position_m","velocity_mps","on_floor","hp","stamina_pct","floor_entity",
                              "heading_deg","capsule_height_m","action_state","climbing","swimming","gliding")}


class Run:
    def __init__(self, out, total):
        self.out, self.total = out, total
        self.sid = None
        self.started = time.monotonic()
        self.records = []
        self.metrics = dict(ok=False, api_calls=0, completed_ticks=0, walks=0, jumps=0, recoveries=[])
        self.durations = []

    def call(self, tool="playtest.session", *, expected_error=None, **params):
        if tool == "playtest.session" and params["action"] not in ("start","list"):
            params["session_id"] = self.sid
        before = time.monotonic()
        response = api.invoke(tool, params)
        ms = (time.monotonic() - before) * 1000
        self.metrics["api_calls"] += 1
        entry = dict(call=self.metrics["api_calls"], tool=tool, params=params, elapsed_ms=round(ms,3), response=response)
        with (self.out/"session.jsonl").open("a",encoding="utf8") as log:
            log.write(json.dumps(entry,ensure_ascii=False,allow_nan=False)+"\n")
        if expected_error:
            require(not response["ok"] and response["error"].get("code") == expected_error, entry)
            return response["error"]
        require(response["ok"], entry)
        if params.get("action") == "step":
            self.durations.append(ms)
        return response["result"]

    def sample(self, phase):
        self.records.append(dict(phase=phase, tick=self.metrics["completed_ticks"], rss_mib=rss_mib(self.pid),
                                 wall_s=round(time.monotonic()-self.started,3)))
        save(self.out/"rss.json",self.records)

    def advance(self, **params):
        row = self.call(action="step", **params)
        m = self.metrics
        require(0 < row["steps_executed"] <= params["steps"], "invalid step count")
        m["completed_ticks"] += row["steps_executed"]
        require(row["tick"] == m["completed_ticks"], "physics tick discontinuity")
        require(abs(row["time_s"] - row["tick"]/HZ) < 0.001, "simulation time drift")
        p = row["player"]
        require(p["hp"] == p["max_hp"] and p["on_floor"] and abs(p["position_m"][1]) < 0.02,
                ("unexpected post-action state", row["tick"], regression_key(row)))
        require(not any(p[k] for k in ("climbing","swimming","gliding","crouching")), "unexpected traversal")
        if "move_to" in params:
            require(row["reached_target"] and row["move_reason"] == "reached" and
                    math.dist(p["position_m"][::2],params["move_to"]) <= MOVE["tolerance_m"], "waypoint missed")
            require(row["navigation"]["first_obstruction"]["entity"] == "trial.wall" and
                    row["navigation"]["expanded_nodes"] > 0 and row["distance_moved_m"] > 10, "missing detour")
            m["walks"] += 1
        return row

    def execute(self):
        m = self.metrics
        self.call("project.create",directory=str(self.out/"sample"),name="Long Session",template="sandbox",open=True)
        setup = self.call("scene.apply",request_id="soak.start",base_revision=0,operations=[wall("trial.wall",6,0)])
        baseline = state.content_hash(state.load())
        require(setup["content_sha256"] == baseline, "scene mismatch")
        start = self.call(action="start",headless=True,idle_timeout_s=120)
        self.sid = start["session_id"]
        require(start["tick"]==0 and start["content_sha256"]==baseline,"stale initial state")
        sessions = self.call(action="list")["sessions"]
        require(len(sessions)==1 and sessions[0]["session_id"]==self.sid,"test isolation failed")
        self.pid = sessions[0]["pid"]
        self.sample("start")
        threshold = 3600
        injected = False
        distance = 0.0
        walk_distance = 0.0
        loop_start = time.monotonic()
        while self.total - m["completed_ticks"] >= MOVE["steps"] + 90:
            row = self.advance(move_to=GOALS[m["walks"] % 2], **MOVE)
            if m["walks"] == 1:
                first = row
            distance += row["distance_moved_m"]
            walk_distance += row["distance_moved_m"]
            if m["walks"] % 4 == 0:
                row = self.advance(inputs=["jump"], steps=90)
                require(row["distance_moved_m"] > 1.3,"jump input did not produce a full arc")
                distance += row["distance_moved_m"]
                m["jumps"] += 1
            if m["completed_ticks"] >= threshold:
                self.sample("loop")
                threshold += 3600
            if not injected and m["completed_ticks"] >= self.total // 2:
                fault = self.call(action="step",move_to="trial.missing",navigation="ground",steps=80,
                                  expected_error="session_error")
                require(fault.get("detail",{}).get("error") == "entity_missing", fault)
                observed = self.call(action="observe")
                require(observed["tick"]==row["tick"] and regression_key(observed)==regression_key(row),
                        "invalid action advanced the simulation")
                m["recoveries"].append("missing_entity_no_drift")
                injected = True
        left = self.total - m["completed_ticks"]
        if left:
            distance += self.advance(inputs=[],steps=left)["distance_moved_m"]
        wall_s = time.monotonic() - loop_start
        self.sample("end")
        require(m["completed_ticks"] == self.total and injected, "incomplete long session")
        require(state.content_hash(state.load()) == baseline, "playtest mutated the scene")
        warm = self.records[1]["rss_mib"]
        m.update(simulation_s=self.total/HZ, loop_wall_s=round(wall_s,3), speedup=round(self.total/HZ/wall_s,2),
                 distance_m=round(distance,2), walk_distance_m=round(walk_distance,2),
                 rss_start_mib=self.records[0]["rss_mib"],
                 rss_warm_mib=warm, rss_end_mib=self.records[-1]["rss_mib"],
                 rss_peak_sampled_mib=max(s["rss_mib"] for s in self.records),
                 rss_sampling_window="start through final simulation tick",
                 rss_delta_after_warm_mib=round(self.records[-1]["rss_mib"]-warm,3),
                 median_step_rpc_ms=round(statistics.median(self.durations),3),
                 p95_step_rpc_ms=round(sorted(self.durations)[math.ceil(len(self.durations)*.95)-1],3))
        # Rebuild the current snapshot inside the same session, first with a
        # blocked destination and then with the prior revision fully restored.
        new = self.call("scene.apply",base_revision=1,request_id="soak.block",operations=[wall("trial.block",90,2)])
        blocked = self.call(action="reset")
        require(blocked["tick"] == 0 and blocked["content_sha256"]==new["content_sha256"],"stale reset")
        fail = self.call(action="step",move_to=GOALS[0],**MOVE)
        require(not fail["reached_target"] and fail["move_reason"]=="no_path" and fail["tick"]==0
                and fail["navigation"]["first_obstruction"]["entity"]=="trial.block","missed obstruction")
        m["recoveries"].append("blocked_revision_diagnosed")
        revert = self.call("scene.revert",base_revision=2,request_id="soak.restore",to_revision=1)
        reset = self.call(action="reset")
        require(revert["content_sha256"] == reset["content_sha256"] == baseline and reset["tick"]==0
                and regression_key(reset)==regression_key(start), "reset state diverged")
        repeat = self.call(action="step",move_to=GOALS[0],**MOVE)
        require(repeat["tick"]==first["tick"] and regression_key(repeat)==regression_key(first)
                and repeat["navigation"]==first["navigation"], "replay diverged")
        m["recoveries"].append("reset_and_exact_replay")
        self.sample("after_recovery")
        m["rss_after_recovery_mib"] = self.records[-1]["rss_mib"]
        m["rss_peak_including_recovery_mib"] = max(s["rss_mib"] for s in self.records)
        require(self.call(action="stop")["stopped"],"stop failed")
        self.call(action="observe",expected_error="session_missing")
        self.sid = None
        require(not self.call(action="list")["sessions"],"session record retained")
        m["recoveries"].append("stop_and_reject_stale_id")
        m["ok"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--ticks", type=int, default=108000)
    parser.add_argument("--bin", type=Path, default=ROOT/"native/build/VenusEngine")
    args=parser.parse_args()
    if args.ticks < 7200:
        parser.error("At least 7200 frames")
    out=args.output.expanduser().resolve()
    out.mkdir(parents=True,exist_ok=False)
    binary=args.bin.expanduser().resolve()
    require(binary.is_file() and os.access(binary,os.X_OK),"runtime missing")
    os.environ["VENUS_NATIVE_BIN"]=str(binary)
    os.environ["VENUS_NO_WORKER"]="1"
    save(out/"params.json",dict(executable=str(binary),sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
         machine=platform.machine(),platform=platform.platform(),template="sandbox",seed=7241, headless=True,
         hz=HZ,ticks=args.ticks,concurrency=1,goals=GOALS,move=MOVE,jump_every=4,jump_steps=90,
         rss_sampling="pid resident size via ps, every 3600 simulation ticks, KiB / 1024"))
    trial=Run(out,args.ticks)
    # Scope all live-session bookkeeping to this test, including the list API.
    with tempfile.TemporaryDirectory(dir=out,prefix=".session-") as temp:
        tmp_orig=tempfile.tempdir
        tempfile.tempdir=temp
        try:
            trial.execute()
        except Exception as exc:
            trial.metrics.update(ok=False,error=str(exc)[:600])
        finally:
            if trial.sid:
                api.invoke("playtest.session",dict(action="stop",session_id=trial.sid))
            tempfile.tempdir=tmp_orig
    trial.metrics["elapsed_s"]=round(time.monotonic()-trial.started,3)
    save(out/"result.json", trial.metrics)
    print(json.dumps(trial.metrics,ensure_ascii=False))
    return 0 if trial.metrics["ok"] else 1


if __name__=="__main__":
    sys.exit(main())
