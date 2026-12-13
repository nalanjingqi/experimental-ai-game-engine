#!/usr/bin/env python3
"""Venus Engine — Venus Action & Starter Skeletal Animation Verification Suite (Zero Godot).

Covers 7 end-to-end pillars:
  1. Starter VSKA Streaming Bank, BAEV Footstep Events & JS playAnimation/playerState
  2. Free Climbing, Climb-Jump Burst, Stamina Wheel & Automatic Ledge Clamber (Screenshot 1)
  3. Stealth Crouch (Dynamic Capsule 1.55m -> 1.05m Under Low Beam + 60% Patrol Stealth)
  4. 4-Hit Sword Combo, 360° Charged Spin Attack & Rigid-Body Physics Knockback (Screenshot 2)
  5. Perfect Dodge -> Flurry Rush (0.22x Focus Time Bullet-Time) & Rush Strikes (Screenshot 3)
  6. Perfect Shield Parry (Enemy Melee Stagger + Incoming Boulder Deflection)
  7. Shield Surfing Downhill Carving -> Ramp Jump -> Paraglider + AI Schema & SHA-256 Audit (Screenshot 4)
"""
from __future__ import annotations

import json
import math
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["GODOT_BIN"] = "/nonexistent/godot"

from engine import api  # noqa: E402

EXPECTED_STATION_SHA256 = "a57a4e4b69f59a2bd6c24f312dcaed0745346215bb2172e0dc3812b8743f9058"


def must(tool: str, params: dict) -> dict:
    try:
        res = api.call(tool, params)
    except Exception as exc:
        info = getattr(exc, "info", None)
        raise AssertionError(f"{tool} RAISED {exc}: {json.dumps(info, ensure_ascii=False)}") from exc
    if isinstance(res, dict) and res.get("ok") is False:
        raise AssertionError(f"{tool} FAILED: {json.dumps(res, ensure_ascii=False)}")
    return res["result"] if isinstance(res, dict) and "result" in res and "ok" in res else res


def apply_ops(proj: str, ops: list[dict], rid: str) -> dict:
    info = must("project.describe", {"project": proj})
    return must(
        "scene.apply",
        {
            "project": proj,
            "base_revision": info["revision"],
            "request_id": rid,
            "operations": ops,
        },
    )


def save_shot(src_dir: Path, name: str, dst_dir: Path, dst_name: str):
    sp = src_dir / name
    if sp.is_file():
        dst_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sp, dst_dir / dst_name)


def test_1_vska_bank_and_js_anim(tmp: Path) -> dict:
    print("\n[1/7] Starter VSKA Skeletal Bank, BAEV Footsteps & JS playAnimation / playerState")
    pdir = tmp / "a1_vska_bank"
    proj = must("project.create", {"directory": str(pdir), "name": "Skeletal animation and JavaScript", "template": "blank"})["project"]
    apply_ops(
        proj,
        [
            {"op": "add_player", "id": "player.hero", "at_xz": [0.0, 4.0], "equip_weapons": True},
            {
                "op": "gameplay_set",
                "variables": {"script_clip_ok": False, "observed_state": ""},
            },
            {
                "op": "script_set",
                "id": "sc.anim_driver",
                "entity": "player.hero",
                "code": """
let ticks = 0;
function venusStep(dt) {
    ticks += 1;
    if (ticks === 40) {
        const ok = world.playAnimation("player.hero", "wave", false, 1.0);
        gameplay.setVar("script_clip_ok", !!ok);
    }
    if (ticks === 48) {
        const st = world.playerState();
        gameplay.setVar("observed_state", String(st.anim_clip || ""));
    }
}
""",
            },
        ],
        "a1-build",
    )

    out = pdir / "playout"
    res = must(
        "playtest.run",
        {
            "project": proj,
            "route": "custom",
            "output": str(out),
            "headless": True,
            "actions": [
                {"type": "input", "actions": ["north", "sprint"], "duration_s": 0.6},
                {"type": "wait", "seconds": 0.4},
            ],
            "assertions": [
                {"type": "var", "var": "script_clip_ok", "op": "==", "value": True},
            ],
        },
    )
    ps = res["player_state"]
    obs_clip = res["gameplay"]["variables"].get("observed_state", "")
    bank_count = int(ps.get("anim_bank_clips", 0))
    footsteps = int(ps.get("total_footstep_events", 0))
    print(f"  bank_clips={bank_count}, footsteps={footsteps}, js_played_clip={obs_clip}, stamina={ps['stamina_pct']:.1f}%")
    assert bank_count == len(json.loads((ROOT / "ArtLibrary/Animation/PlayerClipIndex.json").read_bytes())["clips"]) >= 12
    assert obs_clip == "wave", f"JS playAnimation clip mismatch: {obs_clip}"
    assert footsteps >= 1, f"Expected BAEV FloorContact footstep events > 0, got {footsteps}"
    return {"bank_clips": bank_count, "footsteps": footsteps, "js_clip": obs_clip}


def test_2_free_climb_and_clamber(tmp: Path, shot_dir: Path) -> dict:
    print("\n[2/7] Free Climbing, Climb-Jump Burst, Stamina Wheel & Automatic Ledge Clamber")
    pdir = tmp / "a2_climb"
    proj = must("project.create", {"directory": str(pdir), "name": "Climbing Trial", "template": "blank"})["project"]
    apply_ops(
        proj,
        [
            {"op": "set", "id": "env.valley", "field": "palette", "value": "meadow_field"},
            {"op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 10.5},
            # 3.6m tall sheer Meadow cliff wall with flat top!
            {
                "op": "add_primitive", "id": "cliff.wall", "shape": "box",
                "at_xyz": [0.0, 0.0, -3.5], "size_m": [10.0, 3.6, 5.0], "anchor": "bottom",
                "material": {"base_color": "#756C5C", "roughness": 0.88},
            },
            # Treasure pedestal on cliff summit
            {
                "op": "add_primitive", "id": "cliff.beacon", "shape": "cylinder",
                "at_xyz": [0.0, 3.6, -2.5], "radius_m": 0.45, "height_m": 0.9, "anchor": "bottom",
                "material": {"base_color": "#E5B94C", "roughness": 0.35, "metallic": 0.6},
            },
            {"op": "add_player", "id": "player.hero", "at_xz": [0.0, 0.2]},
            {
                "op": "gameplay_set",
                "hud": {"objective": "Climb the cliff and cross the ledge"},
                "variables": {"clambered": False},
            },
            {
                "op": "rule_set",
                "rule": {
                    "id": "r.clamber",
                    "when": {"event": "on_player_action"},
                    "do": [{"action": "set_var", "var": "clambered", "value": True}],
                },
            },
        ],
        "a2-build",
    )

    out = pdir / "playout"
    res = must(
        "playtest.run",
        {
            "project": proj,
            "route": "custom",
            "output": str(out),
            "headless": False,
            "width": 960,
            "height": 600,
            "actions": [
                # Walk north into cliff wall & grab climb
                {"type": "input", "actions": ["north", "climb"], "duration_s": 1.1},
                {
                    "type": "capture", "label": "act_01_cliff_climb",
                    "view": {"position": [3.2, 2.5, 1.4], "target": [0.0, 2.0, -1.2], "fov": 52.0},
                },
                # Climb-jump burst + continue climbing straight up to ledge clamber!
                {"type": "input", "actions": ["north", "jump"], "duration_s": 0.4},
                {"type": "input", "actions": ["north"], "duration_s": 1.4},
                {"type": "wait", "seconds": 0.4},
            ],
            "assertions": [
                {"type": "var", "var": "clambered", "op": "==", "value": True},
            ],
        },
    )
    traj = json.loads((out / "trajectory.json").read_text())["samples"]
    climbed_samples = [s for s in traj if s.get("climbing")]
    climb_clips = sorted({s.get("anim_clip", "") for s in climbed_samples})
    min_stamina = min(s.get("stamina_pct", 100.0) for s in traj)
    end_pos = res["player_end_m"]
    ps = res["player_state"]
    print(f"  climbed_samples={len(climbed_samples)}, clips={climb_clips}, min_stamina={min_stamina:.1f}%, clambers={ps['total_clambers']}, summit_y={end_pos[1]:.2f}m (on_floor={ps['on_floor']})")
    assert len(climbed_samples) >= 5, f"Expected active climbing samples, got {len(climbed_samples)}"
    assert min_stamina < 85.0, f"Expected stamina wheel to drain during climb/climb-jump, min={min_stamina:.1f}%"
    assert ps["total_clambers"] >= 1, f"Expected automatic ledge clamber at cliff top, got {ps['total_clambers']}"
    assert end_pos[1] >= 3.45 and ps["on_floor"], f"Expected player standing atop 3.6m cliff, got y={end_pos[1]:.2f}m on_floor={ps['on_floor']}"
    save_shot(out, "act_01_cliff_climb.png", shot_dir, "act_01_cliff_climb.png")
    return {"climbed_samples": len(climbed_samples), "min_stamina": round(min_stamina, 1), "clambers": ps["total_clambers"], "summit_y_m": round(end_pos[1], 2)}


def test_3_stealth_crouch(tmp: Path) -> dict:
    print("\n[3/7] Stealth Crouch: Dynamic Capsule (1.55m -> 1.05m) Under Low Beam + 60% Patrol Stealth")
    pdir = tmp / "a3_crouch"
    proj = must("project.create", {"directory": str(pdir), "name": "Crouch and crawl", "template": "blank"})["project"]
    apply_ops(
        proj,
        [
            # Low stone archway lintel with bottom at y=1.32m (blocks 1.55m standing, lets 1.05m crouch pass!)
            {
                "op": "add_primitive", "id": "arch.lintel", "shape": "box",
                "at_xyz": [0.0, 1.32, -2.5], "size_m": [4.0, 1.0, 1.4], "anchor": "bottom",
                "material": {"base_color": "#807A70", "roughness": 0.85},
            },
            # Patrol sentry 5.5m away with detect_radius_m=7.5m (spots standing, misses crouching at 0.40x=3.0m!)
            {
                "op": "add_primitive", "id": "sentry.guard", "shape": "cylinder",
                "at_xyz": [5.5, 0.0, -2.5], "radius_m": 0.4, "height_m": 1.8, "anchor": "bottom",
                "material": {"base_color": "#B34234", "roughness": 0.7},
            },
            {
                "op": "component_set", "id": "sentry.guard",
                "component": {
                    "type": "patrol_npc",
                    "waypoints_xz": [[5.5, -2.5], [5.5, -4.0]],
                    "speed_mps": 0.6,
                    "detect_radius_m": 7.5,
                    "behavior": "patrol",
                },
            },
            {"op": "add_player", "id": "player.hero", "at_xz": [0.0, 3.2]},
            {
                "op": "gameplay_set",
                "variables": {"spotted": False},
            },
            {
                "op": "rule_set",
                "rule": {
                    "id": "r.spot",
                    "when": {"event": "on_spot_player", "entity": "sentry.guard"},
                    "do": [{"action": "set_var", "var": "spotted", "value": True}],
                },
            },
        ],
        "a3-build",
    )

    out = pdir / "playout"
    res = must(
        "playtest.run",
        {
            "project": proj,
            "route": "custom",
            "output": str(out),
            "headless": True,
            "actions": [
                # Hold crouch from outside sentry radius (7.92m > 7.5m) and sneak straight under 1.32m beam past sentry (5.5m)!
                {"type": "input", "actions": ["crouch", "north"], "duration_s": 3.4},
            ],
        },
    )
    end_z = res["player_end_m"][2]
    ps = res["player_state"]
    spotted = res["gameplay"]["variables"].get("spotted", False)
    traj = json.loads((out / "trajectory.json").read_text())["samples"]
    crouch_clips = sorted({s.get("anim_clip", "") for s in traj if s.get("crouching")})
    print(f"  crouch end_z={end_z:.2f}m (past lintel z=-2.5m), capsule_h={ps['capsule_height_m']:.2f}m, spotted={spotted}, clips={crouch_clips}")
    assert end_z < -3.6, f"Expected crouching player to sneak cleanly under 1.32m lintel past z=-3.6m, got z={end_z:.2f}m"
    assert ps["capsule_height_m"] <= 1.15, f"Expected shrunk crouch capsule <= 1.15m, got {ps['capsule_height_m']:.2f}m"
    assert not spotted, "Expected stealth crouch (0.40x detect radius) to avoid spotting by sentry 5.5m away!"
    assert "crouch" in crouch_clips, f"Expected crouch clip, got {crouch_clips}"
    return {"end_z_m": round(end_z, 2), "capsule_h_m": round(ps["capsule_height_m"], 2), "undetected": not spotted}


def test_4_sword_combo_spin_and_physics(tmp: Path, shot_dir: Path) -> dict:
    print("\n[4/7] 4-Hit Sword Combo, 360° Charged Spin Attack & Rigid-Body Physics Knockback")
    pdir = tmp / "a4_combat"
    proj = must("project.create", {"directory": str(pdir), "name": "Combo and knockback", "template": "blank"})["project"]
    apply_ops(
        proj,
        [
            {"op": "set", "id": "env.valley", "field": "palette", "value": "pasture"},
            {"op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 16.2},
            # Combat training dummy directly north (-Z)
            {
                "op": "add_primitive", "id": "dummy.target", "shape": "cylinder",
                "at_xyz": [0.0, 0.0, -2.0], "radius_m": 0.42, "height_m": 1.65, "anchor": "bottom",
                "material": {"base_color": "#B86E3C", "roughness": 0.78},
            },
            {
                "op": "component_set", "id": "dummy.target",
                "component": {"type": "combatant", "faction": "dummy", "max_hp": 110.0, "knockback_resist": 0.65},
            },
            # Dynamic wooden physics crate to test sword-to-rigidbody knockback impulse!
            {
                "op": "add_primitive", "id": "crate.prop", "shape": "box",
                "at_xyz": [-1.2, 0.45, -1.7], "size_m": [0.85, 0.85, 0.85], "anchor": "center",
                "body": "rigid", "mass_kg": 22.0, "physics_material": "wood",
                "material": {"base_color": "#A37242", "roughness": 0.82},
            },
            {"op": "add_player", "id": "player.hero", "at_xz": [0.0, 0.0], "equip_weapons": True},
            {
                "op": "gameplay_set",
                "hud": {"objective": "Use a combo and spin to knock down the training dummy"},
                "variables": {"hits": 0, "defeated": False},
            },
            {
                "op": "rule_set",
                "rule": {
                    "id": "r.hit",
                    "when": {"event": "on_hit", "entity": "dummy.target"},
                    "do": [{"action": "add_var", "var": "hits", "delta": 1}],
                },
            },
            {
                "op": "rule_set",
                "rule": {
                    "id": "r.defeat",
                    "when": {"event": "on_defeat", "entity": "dummy.target"},
                    "do": [
                        {"action": "set_var", "var": "defeated", "value": True},
                        {"action": "show_banner", "text": "Break the target!"},
                    ],
                },
            },
        ],
        "a4-build",
    )

    out = pdir / "playout"
    res = must(
        "playtest.run",
        {
            "project": proj,
            "route": "custom",
            "output": str(out),
            "headless": False,
            "width": 960,
            "height": 600,
            "actions": [
                {"type": "look_at", "entity": "dummy.target"},
                # 4-hit sword combo chain (S1 -> S2 -> S3 -> S4 Finisher)
                {"type": "input", "actions": ["attack"], "duration_s": 0.36},
                {"type": "input", "actions": ["attack"], "duration_s": 0.36},
                {"type": "input", "actions": ["attack"], "duration_s": 0.36},
                {"type": "input", "actions": ["attack"], "duration_s": 0.72},
                # Finish with dramatic 360° Charged Spin Attack (Sword_Attack_Charge)!
                {"type": "input", "actions": ["spin_attack"], "duration_s": 0.22},
                {
                    "type": "capture", "label": "act_02_sword_spin_combat",
                    "view": {"position": [3.6, 2.8, 2.2], "target": [-0.3, 1.0, -1.6], "fov": 52.0},
                },
                {"type": "wait", "seconds": 0.6},
            ],
            "assertions": [
                {"type": "var", "var": "defeated", "op": "==", "value": True},
            ],
        },
    )
    hits = int(res["gameplay"]["variables"].get("hits", 0))
    dummy = res["combatants"]["dummy.target"]
    crate = res["physics"]["bodies"]["crate.prop"]
    crate_disp = math.hypot(crate["position_m"][0] - (-1.2), crate["position_m"][2] - (-1.7))
    ps = res["player_state"]
    print(f"  total_attacks={ps['total_attacks']}, dummy_hits={hits}, dummy_alive={dummy['alive']}, crate_knockback_m={crate_disp:.2f}m")
    assert ps["total_attacks"] >= 4, f"Expected >=4 sword attacks, got {ps['total_attacks']}"
    assert hits >= 3 and not dummy["alive"], f"Expected dummy defeated in >=3 hits, hits={hits} alive={dummy['alive']}"
    assert crate_disp >= 1.2, f"Expected sword strikes to physically knock crate >=1.2m, got {crate_disp:.2f}m"
    save_shot(out, "act_02_sword_spin_combat.png", shot_dir, "act_02_sword_spin_combat.png")
    return {"total_attacks": ps["total_attacks"], "dummy_hits": hits, "crate_knockback_m": round(crate_disp, 2)}


def test_5_flurry_rush_bullet_time(tmp: Path, shot_dir: Path) -> dict:
    print("\n[5/7] Perfect Dodge -> Flurry Rush (0.22x Focus Time Bullet-Time) & Rapid Rush Strikes")
    pdir = tmp / "a5_flurry"
    proj = must("project.create", {"directory": str(pdir), "name": "Dodge Trial", "template": "blank"})["project"]
    apply_ops(
        proj,
        [
            {"op": "set", "id": "env.valley", "field": "palette", "value": "blood_moon"},
            {
                "op": "add_primitive", "id": "enemy.guardian", "shape": "cylinder",
                "at_xyz": [0.0, 0.0, -2.2], "radius_m": 0.50, "height_m": 1.9, "anchor": "bottom",
                "material": {"base_color": "#444B57", "roughness": 0.5, "metallic": 0.4},
            },
            {
                "op": "component_set", "id": "enemy.guardian",
                "component": {
                    "type": "combatant", "faction": "striker", "max_hp": 180.0,
                    "attack_damage": 20.0, "attack_range_m": 2.8, "attack_telegraph_s": 0.65, "attack_cooldown_s": 1.5,
                },
            },
            {"op": "add_player", "id": "player.hero", "at_xz": [0.0, 0.0], "equip_weapons": True},
            {
                "op": "gameplay_set",
                "hud": {"objective": "Time a dodge and counter"},
                "variables": {"flurry_fired": False},
            },
            {
                "op": "rule_set",
                "rule": {
                    "id": "r.flurry",
                    "when": {"event": "on_flurry_rush"},
                    "do": [{"action": "set_var", "var": "flurry_fired", "value": True}],
                },
            },
        ],
        "a5-build",
    )

    sess = must("playtest.session", {"project": proj, "action": "start", "headless": False, "width": 960, "height": 600})
    sid = sess["session_id"]
    try:
        # Wait until guardian enters crimson telegraph wind-up!
        in_telegraph = False
        for _ in range(15):
            st = must("playtest.session", {"project": proj, "action": "step", "session_id": sid, "duration_s": 0.1})
            if st["combatants"]["enemy.guardian"]["in_telegraph"]:
                in_telegraph = True
                break
        assert in_telegraph, "Guardian never entered attack telegraph window!"

        # Execute Perfect Backflip Dodge during telegraph -> triggers Flurry Rush (0.22x bullet-time)!
        st = must(
            "playtest.session",
            {
                "project": proj, "action": "step", "session_id": sid,
                "inputs": ["dodge"], "duration_s": 0.25,
            },
        )
        p_rush = st["player"]
        assert p_rush["flurry_rush"], f"Expected Flurry Rush active after perfect dodge! player={p_rush}"
        assert abs(p_rush["flurry_rush_time_scale"] - 0.22) < 0.05, f"Expected 0.22x bullet-time, got {p_rush['flurry_rush_time_scale']}"

        # Chain 3 ultra-fast Flurry Rush strikes in bullet-time and capture mid-slash screenshot!
        must("playtest.session", {"project": proj, "action": "step", "session_id": sid, "inputs": ["attack"], "duration_s": 0.26})
        shot_step = must(
            "playtest.session",
            {
                "project": proj, "action": "step", "session_id": sid,
                "inputs": ["attack"], "duration_s": 0.12,
                "capture": True,
                "view": {"position": [3.8, 2.5, 1.8], "target": [0.0, 1.1, -1.6], "fov": 52.0},
            },
        )
        if shot_step.get("screenshot_png"):
            shot_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(shot_step["screenshot_png"], shot_dir / "act_03_flurry_rush.png")
        must("playtest.session", {"project": proj, "action": "step", "session_id": sid, "inputs": ["attack"], "duration_s": 0.30})
        end = must("playtest.session", {"project": proj, "action": "observe", "session_id": sid})

        g = end["combatants"]["enemy.guardian"]
        flurry_var = end["gameplay"]["variables"].get("flurry_fired", False)
        hp_lost = g["max_hp"] - g["hp"]
        print(f"  flurry_fired={flurry_var}, time_scale={p_rush['flurry_rush_time_scale']}x, rush_dmg_dealt={hp_lost:.1f} (hp={g['hp']:.1f}/{g['max_hp']:.1f}), player_hp={end['player']['hp']:.1f}")
        assert flurry_var, "Expected on_flurry_rush ECA rule to fire!"
        assert hp_lost >= 55.0, f"Expected Flurry Rush 1.5x strikes to deal >=55 dmg, got {hp_lost:.1f}"
        assert end["player"]["hp"] == 100.0, f"Expected zero player damage during i-frame dodge, got hp={end['player']['hp']}"
        return {"time_scale": p_rush["flurry_rush_time_scale"], "rush_dmg": round(hp_lost, 1), "flurry_eca": flurry_var}
    finally:
        must("playtest.session", {"project": proj, "action": "stop", "session_id": sid})


def test_6_perfect_parry_and_projectile_deflect(tmp: Path) -> dict:
    print("\n[6/7] Perfect Shield Parry (Enemy Melee Stagger + Incoming Boulder Deflection)")
    # Part A: Parry melee strike from Striker enemy
    pdir_a = tmp / "a6a_parry_melee"
    proj_a = must("project.create", {"directory": str(pdir_a), "name": "Parry Trial", "template": "blank"})["project"]
    apply_ops(
        proj_a,
        [
            {
                "op": "add_primitive", "id": "enemy.knight", "shape": "cylinder",
                "at_xyz": [0.0, 0.0, -2.0], "radius_m": 0.45, "height_m": 1.85, "anchor": "bottom",
            },
            {
                "op": "component_set", "id": "enemy.knight",
                "component": {
                    "type": "combatant", "faction": "striker", "max_hp": 100.0,
                    "attack_damage": 25.0, "attack_range_m": 2.6, "attack_telegraph_s": 0.40, "attack_cooldown_s": 1.5,
                },
            },
            {"op": "add_player", "id": "player.hero", "at_xz": [0.0, 0.0], "equip_weapons": True},
            {"op": "gameplay_set", "variables": {"parry_fired": False}},
            {
                "op": "rule_set",
                "rule": {
                    "id": "r.parry",
                    "when": {"event": "on_parry"},
                    "do": [{"action": "set_var", "var": "parry_fired", "value": True}],
                },
            },
        ],
        "a6a-build",
    )
    sess = must("playtest.session", {"project": proj_a, "action": "start", "headless": True})
    sid = sess["session_id"]
    try:
        # Note: 10 settle ticks (~0.17s) already elapsed inside 0.40s telegraph; step 0.15s then pop Parry!
        must("playtest.session", {"project": proj_a, "action": "step", "session_id": sid, "duration_s": 0.15})
        end_a = must("playtest.session", {"project": proj_a, "action": "step", "session_id": sid, "inputs": ["parry"], "duration_s": 0.35})
        kn = end_a["combatants"]["enemy.knight"]
        parried_melee = kn["times_parried"] >= 1 and kn["state"] == "stagger"
        parry_var = end_a["gameplay"]["variables"].get("parry_fired", False)
        assert parried_melee, f"Expected enemy staggered by Perfect Parry, got {kn}"
        assert end_a["player"]["hp"] == 100.0, f"Expected zero damage taken on parry, got hp={end_a['player']['hp']}"
        assert parry_var, "Expected on_parry ECA rule to fire!"
    finally:
        must("playtest.session", {"project": proj_a, "action": "stop", "session_id": sid})

    # Part B: Parry & reflect a fast incoming 30 kg rigid-body boulder!
    pdir_b = tmp / "a6b_parry_boulder"
    proj_b = must("project.create", {"directory": str(pdir_b), "name": "Deflect the boulder", "template": "blank"})["project"]
    apply_ops(
        proj_b,
        [
            {
                "op": "add_primitive", "id": "rock.shot", "shape": "sphere",
                "at_xyz": [0.0, 1.0, -3.2], "radius_m": 0.45, "anchor": "center",
                "body": "rigid", "mass_kg": 30.0, "physics_material": "stone",
            },
            {"op": "add_player", "id": "player.hero", "at_xz": [0.0, 0.0], "equip_weapons": True},
            {
                "op": "gameplay_set",
                "variables": {"launched": False},
            },
            {
                "op": "script_set",
                "id": "sc.throw",
                "entity": "rock.shot",
                "code": """
let done = false;
function venusStep(dt) {
    if (!done) {
        done = true;
        // Launch boulder straight south (+Z) toward player at ~9 m/s!
        world.applyImpulse("rock.shot", 0, 45, 270);
    }
}
""",
            },
        ],
        "a6b-build",
    )
    out_b = pdir_b / "playout"
    res_b = must(
        "playtest.run",
        {
            "project": proj_b,
            "route": "custom",
            "output": str(out_b),
            "headless": True,
            "actions": [
                {"type": "wait", "seconds": 0.14},
                {"type": "input", "actions": ["parry"], "duration_s": 0.40},
                {"type": "wait", "seconds": 0.45},
            ],
        },
    )
    rock = res_b["physics"]["bodies"]["rock.shot"]
    vz = rock["velocity_mps"][2]
    rz = rock["position_m"][2]
    print(f"  melee_parry: knight_state={kn['state']}, times_parried={kn['times_parried']} | boulder_deflect: vz={vz:+.2f}m/s, z={rz:.2f}m, total_parries={res_b['player_state']['total_parries']}")
    assert res_b["player_state"]["total_parries"] >= 1, "Expected projectile parry counter >= 1"
    assert vz < -4.0 and rz < -3.5, f"Expected boulder reflected back -Z, got vz={vz:.2f}, z={rz:.2f}"
    return {"melee_parried": parried_melee, "boulder_reflected_vz": round(vz, 2), "boulder_z_m": round(rz, 2)}


def test_7_shield_surf_and_schema(tmp: Path, shot_dir: Path) -> dict:
    print("\n[7/7] Shield Surfing Downhill Carving -> Ramp Jump -> Paraglider + AI Schema & SHA-256 Audit")
    pdir = tmp / "a7_surf"
    proj = must("project.create", {"directory": str(pdir), "name": "Surf and Glide", "template": "blank"})["project"]
    apply_ops(
        proj,
        [
            {"op": "set", "id": "env.valley", "field": "palette", "value": "sky_island"},
            {"op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 14.0},
            # Downhill alpine ramp tilted 18 degrees descending toward -Z!
            {
                "op": "add_primitive", "id": "ski.ramp", "shape": "box",
                "at_xyz": [0.0, 3.8, -6.0], "size_m": [8.0, 0.8, 18.0], "anchor": "center",
                "rotation_deg": [-18.0, 0.0, 0.0],
                "material": {"base_color": "#E6EEF5", "roughness": 0.45},
            },
            # Player starts near upper lip of the snow slope
            {"op": "add_player", "id": "player.hero", "at_xyz": [0.0, 6.9, 1.5], "equip_weapons": True},
            {"op": "gameplay_set", "hud": {"objective": "Glide after descending the snowy slope"}},
        ],
        "a7-build",
    )
    out = pdir / "playout"
    res = must(
        "playtest.run",
        {
            "project": proj,
            "route": "custom",
            "output": str(out),
            "headless": False,
            "width": 960,
            "height": 600,
            "actions": [
                {"type": "input", "actions": ["shield_surf", "north"], "duration_s": 0.95},
                {
                    "type": "capture", "label": "act_04_shield_surf",
                    "view": {"position": [4.2, 8.2, -1.2], "target": [0.0, 4.6, -5.8], "fov": 50.0},
                },
                {"type": "input", "actions": ["north"], "duration_s": 0.35},
                # Jump off slope & deploy Paraglider!
                {"type": "input", "actions": ["jump", "north"], "duration_s": 0.25},
                {"type": "input", "actions": ["glide", "north"], "duration_s": 0.9},
            ],
        },
    )
    traj = json.loads((out / "trajectory.json").read_text())["samples"]
    surf_samples = [s for s in traj if s.get("shield_surfing")]
    max_surf_spd = max((math.hypot(s["velocity_mps"][0], s["velocity_mps"][2]) for s in surf_samples), default=0.0)
    glide_samples = [s for s in traj if s.get("gliding")]
    end_z = res["player_end_m"][2]
    save_shot(out, "act_04_shield_surf.png", shot_dir, "act_04_shield_surf.png")

    # AI Schema & logic.validate check on invalid combatant faction + Station SHA-256 parity
    desc = must("project.describe", {"project": str(ROOT / "Venus.venus")})
    assert desc["content_sha256"] == EXPECTED_STATION_SHA256, "station.json SHA-256 drifted!"
    act_sys = desc.get("venus_action_system", {})
    assert len(act_sys.get("virtual_inputs", [])) >= 18, f"Expected >=18 virtual inputs, got {act_sys}"

    # Verify logic.validate catches invalid combatant faction
    apply_ops(
        proj,
        [
            {"op": "add_primitive", "id": "bad.mob", "shape": "box", "at_xz": [3.0, 3.0], "size_m": [1, 1, 1]},
            {"op": "component_set", "id": "bad.mob", "component": {"type": "combatant", "faction": "invalid_boss", "max_hp": -5}},
        ],
        "a7-bad-mob",
    )
    audit = api.call("logic.validate", {"project": proj})
    err_codes = [e["code"] for e in audit.get("errors", [])]
    print(f"  surf_samples={len(surf_samples)}, max_surf_spd={max_surf_spd:.2f}m/s, glide_samples={len(glide_samples)}, end_z={end_z:.2f}m | audit_errs={err_codes} | station_sha256=EXACT MATCH")
    assert len(surf_samples) >= 8 and max_surf_spd >= 7.0, f"Expected fast downhill shield surf (>=7 m/s), got {max_surf_spd:.2f} m/s ({len(surf_samples)} samples)"
    assert len(glide_samples) >= 3, f"Expected seamless surf-jump -> paraglider transition, got {len(glide_samples)} glide samples"
    assert "invalid_combatant" in err_codes, f"Expected logic.validate to catch invalid_combatant, got {err_codes}"
    return {
        "max_surf_spd_mps": round(max_surf_spd, 2),
        "glide_samples": len(glide_samples),
        "end_z_m": round(end_z, 2),
        "station_sha256_preserved": True,
    }


def main():
    shot_dir = Path(os.environ.get("VENUS_ACTION_SHOTS", "/tmp/venus_action_shots"))
    with tempfile.TemporaryDirectory(prefix="venus-action-test-") as td:
        tmp = Path(td)
        summary = {
            "vska_bank": test_1_vska_bank_and_js_anim(tmp),
            "climb_clamber": test_2_free_climb_and_clamber(tmp, shot_dir),
            "stealth_crouch": test_3_stealth_crouch(tmp),
            "sword_combat": test_4_sword_combo_spin_and_physics(tmp, shot_dir),
            "flurry_rush": test_5_flurry_rush_bullet_time(tmp, shot_dir),
            "perfect_parry": test_6_perfect_parry_and_projectile_deflect(tmp),
            "shield_surf_schema": test_7_shield_surf_and_schema(tmp, shot_dir),
            "shots_dir": str(shot_dir),
        }
    print("\n=== ALL 7 VENUS ACTION SYSTEM VERIFICATION SUITES PASSED ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
