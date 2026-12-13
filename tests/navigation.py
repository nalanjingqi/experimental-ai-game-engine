"""Offline 60 Hz ground navigation checks, isolated in a temporary workspace."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import time

HOME = Path(__file__).resolve().parents[1]
ENGINE = Path(os.environ.get("VENUS_NATIVE_BIN", HOME / "native/build/VenusEngine")).resolve()


def box(name, x=0, z=0, w=6, h=4, d=1, y=0, shape="box", **extra):
    return dict(id=name, kind="primitive", tags=["no_climb"], at=[x, z], at_y=y,
                collision={"mode": "auto"}, primitive={"shape": shape, "anchor": "bottom", "size_m": [w, h, d]},
                **extra)


def gate(gap):
    return [box("left", x=-(25+gap/2), w=50), box("right", x=25+gap/2, w=50)]


def fixtures():
    ledges = [box("near", z=4, w=10, h=1, y=-1, d=5), box("far", z=-4, w=10, h=1, y=-1, d=5)]
    yes = {
        "flat": ([], {}),
        "wall": ([box("wall")], {}),
        "staggered": ([box("a", -2, 1.5, 7), box("b", 2, -1.5, 7)], {"sprint": True}),
        "rotated": ([box("diagonal", yaw=35)], {}),
        "gate": (gate(0.88), {}),
        "tunnel": ([box("roof", w=90, y=1.62)], {}),
        "steps": ([box("step", w=90, h=0.26, d=2)], {}),
        "ramp": ([box("ramp", w=90, h=1, d=4, shape="ramp"), box("upper", z=-5, w=90, h=1, d=6)], {}),
        "bridge": (ledges + [box("bridge", x=1.5, w=1.7, d=3.1, h=0.5, y=-0.5)], {"no_floor": True}),
        "entity": ([box("wall"), dict(id="beacon", kind="light", at=[0, -4])], {"entity": "beacon"}),
        "hidden_parent": ([dict(id="root", kind="light", visible=False, at=[0, 0]), box("hidden", w=90, parent="root")], {}),
        "high_step_roof": ([box("step", w=90, h=0.24, d=2), box("roof", w=90, y=1.89, d=5)], {}),
    }
    no = {
        "wall_closed": ([box("wall", w=90)], {}),
        "target_enclosed": ([box("front", z=-2, w=5), box("back", z=-6, w=5),
                             box("left", -2, -4, w=1, d=4), box("right", 2, -4, w=1, d=4)], {}),
        "narrow": (gate(0.50), {}),
        "low_tunnel": ([box("roof", w=90, y=1.35)], {}),
        "low_step_roof": ([box("step", w=90, h=0.24, d=2), box("roof", w=90, y=1.67, d=5)], {}),
        "step_too_tall": ([box("step", w=90, h=0.27, d=2)], {}),
        "cliff": ([box("cliff", w=90, h=4, d=2, shape="ramp")], {}),
        "chasm": (ledges, {"no_floor": True}),
    }
    return yes, no


def run(folder, obstacles, *, no_floor=False, direct=False, speed=4.6, **options):
    entities = [] if no_floor else [dict(id="ground", kind="blank_ground", at=[0, 0])]
    entities.append(dict(id="actor.player", kind="player", at=[0, 4], at_y=0,
                         player={"use_mannequin": False, "move_speed_mps": speed}))
    entities.extend(obstacles)
    for i, e in enumerate(entities, 1):
        e.update(name=e["id"], pick_code=i)
    snap = folder / "scene.json"
    snap.write_text(json.dumps(dict(layout="blank", entities=entities)), encoding="utf8")
    action = dict(type="move_to", tolerance_m=0.4, timeout_s=12)
    action.update(options)
    if "entity" not in action:
        action["target_xz"] = [0, -4]
    if not direct:
        action["navigation"] = "ground"
    # An unrelated passing assertion must never hide a ground navigation failure.
    job = dict(actions=[dict(type="wait", seconds=0.4), action],
               assertions=[] if direct else [dict(type="distance_min", meters=0)])
    env = {k:v for k,v in os.environ.items() if not k.startswith("VENUS_")}
    env.update(VENUS_ENGINE_HOME=str(HOME), VENUS_LIBRARY=str(HOME / "ArtLibrary"), TMPDIR=str(folder))
    out = subprocess.run([ENGINE, "--playtest-custom", snap, folder, json.dumps(job), "--headless"],
                         env=env, capture_output=True, text=True, timeout=30, check=True)
    result = json.loads(next(line.split(" ", 1)[1] for line in out.stdout.splitlines()
                             if line.startswith("VENUS_CUSTOM_PLAYTEST ")))
    samples = json.loads((folder / "trajectory.json").read_bytes())["samples"]
    move = result["action_results"][-1]
    assert result["simulation_hz"] == 60 and result["ok"] == move["ok"], result
    if not direct:
        assert result["assertions"][0]["passed"], result
    assert not any(s["swimming"] or s["climbing"] or s["gliding"] or s["crouching"]
                   or s["action_state"] in ("jump", "clamber") for s in samples), move
    # Samples every 3 ticks; reject teleports and skipped corners.
    points = [s["position_m"] for s in samples] + [result["player_end_m"]]
    assert all(math.dist(a, b) < 0.6 for a,b in zip(points, points[1:])), move
    return move, samples, result


def live_session(folder):
    # The last offline test left the wall fixture on disk. First push directly
    # against it, then request a new route without resetting or moving the actor.
    token = secrets.token_hex()
    info = folder / "session.json"
    cmd = [ENGINE, "--playtest-session", info, token, folder / "scene.json", "15", "240", "180", "--headless"]
    env = {k:v for k,v in os.environ.items() if not k.startswith("VENUS_")}
    env.update(VENUS_ENGINE_HOME=str(HOME), VENUS_LIBRARY=str(HOME / "ArtLibrary"), TMPDIR=str(folder))
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 10
        while not info.is_file():
            assert proc.poll() is None and time.monotonic() < deadline
            time.sleep(0.025)
        port = json.loads(info.read_bytes())["port"]

        def send(command, **params):
            with socket.create_connection(("127.0.0.1", port), timeout=15) as client:
                client.sendall(json.dumps(dict(token=token, cmd=command, params=params)).encode() + bytes([10]))
                with client.makefile("rb") as stream:
                    response = json.loads(stream.readline())
                assert response.get("ok"), response
                return response.get("result")

        direct = send("step", move_to=[0,-4], steps=180, auto_jump=False)
        assert not direct["reached_target"] and direct["move_reason"] == "step_limit", direct
        routed = send("step", move_to=[0,-4], steps=720, navigation="ground", tolerance_m=0.4)
        assert routed["reached_target"] and routed["move_reason"] == "reached", routed
        assert routed["tick"] == 180 + routed["steps_executed"] and routed["distance_moved_m"] > 7.0
        assert routed["navigation"]["first_obstruction"]["entity"] == "wall"
        send("shutdown")
        assert proc.wait(timeout=5) == 0
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=5)


def check(folder):
    yes, no = fixtures()
    report = {}
    for name, (obstacles, options) in {**yes, **no}.items():
        action, samples, result = run(folder, obstacles, **options)
        nav = action["navigation"]
        block = nav["first_obstruction"]
        diagnostic = name, action
        assert nav["mode"] == "ground" and action["ok"] == (name in yes), diagnostic
        if name in yes:
            assert action["reason"] == "reached" and action["final_distance_m"] <= 0.4, diagnostic
            assert len(nav["path_m"]) >= 2 and result["player_state"]["on_floor"], diagnostic
            if name in ("steps", "high_step_roof", "bridge", "ramp"):
                floor = {"steps":"step", "high_step_roof":"step"}.get(name, name)
                assert any(s["floor_entity"] == floor and s["on_floor"] for s in samples), diagnostic
            if name in ("wall", "entity", "staggered", "rotated", "bridge"):
                assert block and nav["expanded_nodes"] > 0 and len(nav["path_m"]) > 2, diagnostic
            if name in ("wall", "entity"):
                assert block["entity"] == "wall" and abs(block["position_m"][2] - 0.5) < 0.005, diagnostic
                crossing = [s["position_m"] for s in samples if abs(s["position_m"][2]) <= 0.5]
                assert crossing and min(abs(p[0]) for p in crossing) >= 3.299, diagnostic
        else:
            assert action["reason"] == "no_path" and block and len(block["position_m"]) == 3, diagnostic
            assert block["entity"] or name == "chasm", diagnostic
            assert result["distance_m"] < 0.01 and result["ticks"] == 24, diagnostic
        report[name] = dict(reason=action["reason"], duration_s=round(result["duration_s"], 3),
                            final_m=round(action["final_distance_m"], 3), **nav)
    timeout = run(folder, [], timeout_s=0.15)[0]
    assert timeout["reason"] == "timeout" and not timeout["ok"], timeout
    stuck = run(folder, [], speed=0, max_replans=1)[0]
    assert stuck["reason"] == "stuck" and stuck["navigation"]["replans"] == 1, stuck
    legacy = run(folder, [box("wall")], direct=True, auto_jump=False, timeout_s=3)[0]
    assert not legacy["ok"] and legacy["reason"] == "timeout" and "navigation" not in legacy, legacy
    long_route = run(folder, [box("wall", w=22)])[0]
    assert long_route["ok"] and len(long_route["navigation"]["path_m"]) > 2, long_route
    repeat = run(folder, [box("wall")])[0]["navigation"]
    assert repeat["path_m"] == report["wall"]["path_m"], repeat
    live_session(folder)
    return dict(ok=True, reached=len(yes), no_path=len(no),
                controls=["timeout", "stuck", "legacy", "deterministic", "wide_detour", "live_session"],
                runtime_sha256=hashlib.sha256(ENGINE.read_bytes()).hexdigest(), cases=report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path)
    args = parser.parse_args()
    if args.app:
        contents = args.app.expanduser().resolve() / "Contents"
        HOME, ENGINE = contents / "Resources/Engine", contents / "MacOS/VenusEngine"
    with tempfile.TemporaryDirectory(prefix="venus-navigation-") as tmp:
        print(json.dumps(check(Path(tmp)), ensure_ascii=False))
