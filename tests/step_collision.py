"Step, ceiling, slope and jump regression at 60 Hz using temporary files."
import json
import os
from pathlib import Path
import subprocess
import tempfile

HOME = Path(__file__).resolve().parents[1]
ENGINE = Path(os.environ.get("VENUS_NATIVE_BIN", HOME / "native/build/VenusEngine")).resolve()


def run(folder, rise, headroom=None, sprint=False, *, ramp=False, jump=False):
    def box(name, width, depth, height, y):
        return dict(id=name, kind="primitive", tags=["no_climb"], at=[0, 0], at_y=y, collision={"mode": "auto"},
                    primitive={"shape":"box", "anchor":"bottom", "size_m":[width, height, depth]})

    entities = [dict(id="ground", kind="blank_ground", at=[0, 0]),
                dict(id="actor.player", kind="player", at=[0, 3], player={"use_mannequin": False}),
                box("step", 4, 2, rise, 0)]
    if ramp:
        entities[-1]["primitive"]["shape"] = "ramp"
    if headroom is not None:
        entities.append(box("ceiling", 4, 5, 0.5, headroom))
    for i, ent in enumerate(entities, 1):
        ent["pick_code"] = i
        ent["name"] = ent["id"]
    snap = folder / "scene.json"
    snap.write_text(json.dumps(dict(layout="blank", entities=entities)), encoding="utf8")
    params = {"actions":[{"type":"wait", "duration_s":0.4},
                         {"type":"move_to", "target_xz":[0,-3], "auto_jump":False, "timeout_s":2.8,
                          "tolerance_m":0.2, "sprint":sprint}]}
    if jump:
        params["actions"][1:] = [{"type": "input", "duration_s": 0.25, "actions": ["jump"]},
                                 {"type": "wait", "duration_s": 1.25}]
    out = subprocess.run([ENGINE, "--playtest-custom", snap, folder, json.dumps(params), "--headless"],
                         env=dict(os.environ, VENUS_ENGINE_HOME=str(HOME), VENUS_LIBRARY=str(HOME / "ArtLibrary")),
                         capture_output=True, text=True, timeout=15, check=True)
    result = json.loads(next(line.split(" ", 1)[1] for line in out.stdout.splitlines() if line.startswith("VENUS_CUSTOM_PLAYTEST ")))
    samples = json.loads((folder / "trajectory.json").read_bytes())["samples"]
    return result, samples


def verify(folder, speed, rise, headroom, passable):
    result, samples = run(folder, rise, headroom, speed)
    player = result["player_state"]
    height = player["capsule_height_m"]
    feet = [s["position_m"] for s in samples] + [result["player_end_m"]]
    peak = max(p[1] for p in feet)
    furthest = min(p[2] for p in feet)
    detail = (speed, rise, headroom, peak, furthest, player)
    assert len(samples) > 10 and result["simulation_hz"] == 60, detail
    assert abs(height - 1.55) < 0.001 and not any(s["crouching"] or s["climbing"] for s in samples), detail
    assert result["ok"] == passable, detail
    if passable:
        assert any(s["floor_entity"] == "step" and s["on_floor"] for s in samples), detail
        assert abs(peak - rise) < 0.003 and furthest < -2.75, detail
        assert not any(s["action_state"] in ("jump", "clamber") for s in samples), detail
    else:
        # Front face is at z=1. Ensure the player actually approached the obstacle.
        assert 1.0 <= furthest <= 1.31, detail
        if headroom is None:
            assert furthest >= 1.29, detail
        else:
            # A rejected step must not convert forward velocity into a launch
            # or squeeze the actor into the tread under a low ceiling.
            assert peak <= 0.002, detail
            assert all(s["on_floor"] and s["floor_entity"] == "ground" and
                       abs(s["velocity_mps"][1]) < 0.01 and s["action_state"] not in ("jump", "fall")
                       for s in samples if s["tick"] >= 24), detail
    if headroom is not None:
        assert peak + height <= headroom + 0.002, detail
    return {"sprint": speed, "rise_m": rise, "headroom_m": headroom, "passed_step": passable,
            "max_feet_y_m": round(peak, 4), "min_z_m": round(furthest, 4)}


def controls(folder):
    result, samples = run(folder, 0.40, ramp=True)
    assert result["ok"] and result["player_end_m"][2] < -2.75, result["player_end_m"]
    ramp_peak = max(s["position_m"][1] for s in samples)
    assert ramp_peak >= 0.35 and any(s["floor_entity"] == "step" for s in samples), ramp_peak
    result, samples = run(folder, 0.20, jump=True)
    jump_peak = max(s["position_m"][1] for s in samples)
    assert result["ok"] and result["player_state"]["on_floor"], result["player_state"]
    assert jump_peak > 0.4 and any(s["action_state"] == "jump" for s in samples), jump_peak
    return {"ramp_peak_m": round(ramp_peak, 4), "jump_peak_m": round(jump_peak, 4)}


if __name__ == "__main__":
    # Disable auto-jump and tag boxes no_climb to isolate stepping from traversal skills.
    cases = [(0.12, None, True), (0.20, None, True), (0.26, None, True),
             (0.27, None, False), (2.50, None, False), (0.24, 1.64, False),
             (0.24, 1.90, True), (0.20, 1.73, False)]
    with tempfile.TemporaryDirectory(prefix="venus-steps-", dir="/tmp") as tmp:
        results = [verify(Path(tmp), sprint, *case) for sprint in [False, True] for case in cases]
        print(json.dumps({"ok": True, "checks": len(results) + 2, "results": results, "controls": controls(Path(tmp))}))
