#!/usr/bin/env python3
"""Comprehensive zero-Godot verification suite for Venus Engine's Venus Physics Engine.

Verifies quantitatively AND visually (capturing Metal screenshots):
  1. Aerodynamics — Paraglider glide + Fire Thermal Updraft climb + Water extinguishes fire
  2. Aerodynamics — Ancient Wing true airfoil lift + Ultrahand Welded Fan takeoff & glide
  3. Aero-Hydro Coupling — Stationary Ancient Fan physical jet stream driving a floating Sailboat
  4. Fluid Mechanics — Archimedes Buoyancy density hierarchy (light_wood > wood > ice > stone/metal) + River advection
  5. Fluid Mechanics — Underwater Hydrofoil rudder steering (JS API) + Player deep-water swimming
  6. Rigid-Body Dynamics & Chemistry — Venus Dynamics Ice vs Stone friction, Dynamic OBB/Sphere collision & stacking,
     and Hot-Air Balloon + Campfire thermal liftoff (welded gondola)
  7. AI Schema & Logic Audit — `project.describe`, `logic.validate` positive & negative checks, JS physics bindings
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Enforce strict zero-Godot runtime
os.environ["GODOT_BIN"] = "/nonexistent/godot"

from engine import api, state  # noqa: E402


def must(tool: str, params: dict) -> dict:
    res = api.invoke(tool, params)
    if not res.get("ok"):
        raise AssertionError(f"{tool} FAILED: {json.dumps(res, ensure_ascii=False)}")
    return res["result"]


def apply_ops(project: str, ops: list[dict], req_id: str) -> dict:
    desc = must("project.describe", {"project": project})
    return must(
        "scene.apply",
        {
            "project": project,
            "base_revision": desc["revision"],
            "request_id": req_id,
            "operations": ops,
        },
    )


def save_showcase_shot(src_dir: Path, filename: str, out_dir: Path, dest_name: str):
    src = src_dir / filename
    if src.is_file():
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / dest_name).write_bytes(src.read_bytes())


def test_1_paraglider_and_thermal(tmp: Path, shot_dir: Path) -> dict:
    print("\n[1/7] Aerodynamics: Paraglider Glide + Campfire Thermal Updraft + Water Extinguishes Fire")
    pdir = tmp / "p1_paraglider"
    proj = must("project.create", {"directory": str(pdir), "name": "Gliding and Thermals", "template": "sandbox"})["project"]

    apply_ops(
        proj,
        [
            {"op": "set", "id": "env.valley", "field": "palette", "value": "sky_island"},
            {"op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 10.5},
            {"op": "set", "id": "env.valley", "field": "wind_speed_mps", "value": 1.8},
            {"op": "set", "id": "env.valley", "field": "wind_direction_deg", "value": 0.0},
            # Launch cliff platform at z = +6, y = 7.5m
            {
                "op": "add_primitive", "id": "cliff.launch", "shape": "box",
                "at_xyz": [0.0, 0.0, 6.0], "size_m": [6.0, 7.5, 6.0], "anchor": "bottom",
                "material": {"base_color": "#8B8472", "roughness": 0.85},
            },
            # Place player on top of launch cliff facing north (-Z)
            {"op": "remove_entity", "id": "actor.player"},
            {
                "op": "add_player", "id": "actor.player",
                "at_xyz": [0.0, 7.52, 4.2], "rotation_deg": [0.0, 0.0, 0.0],
            },
            # Blazing Venus campfire at z = -6.0 creating rising thermal updraft!
            {
                "op": "add_primitive", "id": "prop.campfire", "shape": "cylinder",
                "at_xz": [0.0, -6.0], "radius_m": 0.65, "height_m": 0.35,
                "material": {"base_color": "#5C4028", "roughness": 0.88},
            },
            {
                "op": "component_set", "id": "prop.campfire",
                "component": {
                    "type": "fire_source", "active": True, "radius_m": 4.8,
                    "updraft_height_m": 18.0, "updraft_speed_mps": 9.2, "intensity": 1.2,
                },
            },
            # Visual wind updraft guide around thermal
            {
                "op": "add_primitive", "id": "fx.thermal_marker", "shape": "cylinder",
                "at_xz": [0.0, -6.0], "radius_m": 0.12, "height_m": 0.1, "collision": "none",
                "material": {"base_color": "#6EECE6", "roughness": 0.4},
            },
            {
                "op": "component_set", "id": "fx.thermal_marker",
                "component": {
                    "type": "wind_zone", "mode": "updraft", "speed_mps": 2.5,
                    "radius_m": 4.2, "height_m": 16.0, "active": True,
                },
            },
            # Underwater campfire test (must extinguish!)
            {
                "op": "add_primitive", "id": "water.pond", "shape": "box",
                "at_xyz": [14.0, 0.0, -4.0], "size_m": [6.0, 2.0, 6.0], "anchor": "bottom",
            },
            {
                "op": "component_set", "id": "water.pond",
                "component": {"type": "water_volume", "fluid": "water", "depth_m": 2.0},
            },
            {
                "op": "add_primitive", "id": "prop.drowned_fire", "shape": "cylinder",
                "at_xyz": [14.0, 0.4, -4.0], "radius_m": 0.4, "height_m": 0.3,
                "material": {"base_color": "#4A3626", "roughness": 0.9},
            },
            {
                "op": "component_set", "id": "prop.drowned_fire",
                "component": {"type": "fire_source", "active": True, "radius_m": 3.5, "updraft_height_m": 10.0, "updraft_speed_mps": 8.0},
            },
            # Add scenic stone pillars as depth landmarks
            {
                "op": "add_primitive", "id": "ruin.pillar_l", "shape": "box",
                "at_xz": [-7.5, -9.0], "size_m": [1.4, 6.5, 1.4],
                "material": {"base_color": "#B8AE94", "roughness": 0.82},
            },
            {
                "op": "add_primitive", "id": "ruin.pillar_r", "shape": "box",
                "at_xz": [7.5, -11.0], "size_m": [1.4, 7.8, 1.4],
                "material": {"base_color": "#B8AE94", "roughness": 0.82},
            },
            # JS script verifying underwater fire was extinguished (zero updraft over pond!)
            {
                "op": "script_set", "id": "script.check_extinguish",
                "code": (
                    "var ticked = 0;\n"
                    "function venusStep(dt) {\n"
                    "  ticked++;\n"
                    "  if (ticked === 30) {\n"
                    "    var w = world.sampleWind(14.0, 3.0, -4.0);\n"
                    "    gameplay.setVar('drowned_updraft_y', w[1]);\n"
                    "  }\n"
                    "}\n"
                ),
            },
            {
                "op": "gameplay_set", "mode": "merge",
                "variables": {"drowned_updraft_y": 99.0},
                "hud": {"objective": "Glide from the cliff and rise in a thermal."},
            },
        ],
        "p1-build",
    )

    val = must("logic.validate", {"project": proj})
    assert val["ok"], f"logic.validate failed: {val}"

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
                # Run off cliff edge & jump north
                {"type": "input", "actions": ["north", "jump"], "duration_s": 0.45},
                # Deploy paraglider and glide straight over the campfire thermal!
                {"type": "input", "actions": ["north", "glide"], "duration_s": 1.15},
                {
                    "type": "capture", "label": "paraglider_thermal",
                    "view": {"position": [10.5, 12.2, 4.5], "target": [0.0, 8.6, -5.8], "fov": 54.0},
                },
                # Continue gliding through the thermal to prove strong climb!
                {"type": "input", "actions": ["north", "glide"], "duration_s": 1.1},
            ],
            "assertions": [
                {"type": "var", "var": "drowned_updraft_y", "op": "<", "value": 0.2},
            ],
        },
    )
    assert res["ok"], f"Paraglider test failed: {res}"
    traj = json.loads((out / "trajectory.json").read_text(encoding="utf-8"))["samples"]
    gliding_samples = [s for s in traj if s.get("gliding")]
    assert len(gliding_samples) >= 20, f"Expected >=20 gliding samples, got {len(gliding_samples)}"
    # Find minimum Y before thermal vs peak Y inside/after thermal!
    ys_glide = [s["position_m"][1] for s in gliding_samples]
    pre_min_y = min(ys_glide[: max(1, len(ys_glide) // 2)])
    post_max_y = max(ys_glide[len(ys_glide) // 3 :])
    climb_m = post_max_y - pre_min_y
    end_z = res["player_end_m"][2]
    drowned_y = res["gameplay"]["variables"]["drowned_updraft_y"]
    print(f"  gliding_samples={len(gliding_samples)}, pre_min_y={pre_min_y:.2f}m -> thermal_peak_y={post_max_y:.2f}m (climb={climb_m:+.2f}m), end_z={end_z:.2f}m, drowned_fire_updraft_y={drowned_y:.3f}")
    assert climb_m > 1.8, f"Expected thermal updraft climb > 1.8m, got {climb_m:.2f}m"
    assert end_z < -9.0, f"Expected forward glide past z=-9m, got {end_z:.2f}m"
    save_showcase_shot(out, "paraglider_thermal.png", shot_dir, "01_paraglider_thermal.png")
    return {"climb_m": round(climb_m, 2), "end_z": round(end_z, 2), "drowned_updraft_y": round(drowned_y, 3)}


def test_2_alloy_wing_glider(tmp: Path, shot_dir: Path) -> dict:
    print("\n[2/7] Aerodynamics: Ancient Wing Airfoil + Ultrahand Welded Fan Takeoff & Stable Flight")
    pdir = tmp / "p2_alloy_wing"
    proj = must("project.create", {"directory": str(pdir), "name": "Wing Trial", "template": "blank"})["project"]

    apply_ops(
        proj,
        [
            {"op": "set", "id": "env.valley", "field": "palette", "value": "sky_island"},
            {"op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 9.5},
            # Sky-island launch runway (12m high)
            {
                "op": "add_primitive", "id": "sky.runway", "shape": "box",
                "at_xyz": [0.0, 0.0, 4.0], "size_m": [6.0, 10.0, 14.0], "anchor": "bottom",
                "material": {"base_color": "#CFC6A8", "roughness": 0.78},
            },
            # Ancient Wing (true airfoil with forward CoM & inherent pitch/roll stability!)
            {
                "op": "add_primitive", "id": "alloy.wing", "shape": "box",
                "at_xyz": [0.0, 10.35, 3.0], "size_m": [3.8, 0.22, 2.2], "anchor": "center",
                "body": "rigid", "mass_kg": 42.0, "physics_material": "alloy",
                "linear_velocity_mps": [0.0, 0.0, -7.0],
                "material": {"base_color": "#D4C9A4", "roughness": 0.55},
            },
            {
                "op": "component_set", "id": "alloy.wing",
                "component": {
                    "type": "aerofoil", "preset": "wing", "area_m2": 8.4,
                    "chord_axis": [0, 0, -1], "normal_axis": [0, 1, 0],
                    "cl_zero": 0.45, "cl_slope": 5.4, "cl_max": 1.65, "cd0": 0.04,
                    "pitch_stability": 3.0, "roll_dihedral": 2.2, "yaw_weathervane": 1.6,
                },
            },
            # Ancient Fan welded to rear of wing (rotationX=-90 points local +Y forward along -Z!)
            {
                "op": "add_primitive", "id": "alloy.fan", "shape": "cylinder",
                "at_xyz": [0.0, 10.65, 4.0], "radius_m": 0.36, "height_m": 0.42, "anchor": "center",
                "rotation_deg": [-90.0, 0.0, 0.0],
                "body": "rigid", "mass_kg": 12.0, "physics_material": "alloy",
                "linear_velocity_mps": [0.0, 0.0, -7.0],
                "material": {"base_color": "#4E6860", "roughness": 0.48, "metallic": 0.35},
            },
            {
                "op": "component_set", "id": "alloy.fan",
                "component": {
                    "type": "thruster", "kind": "fan", "direction": [0, 1, 0],
                    "thrust_n": 340.0, "active": True, "emit_jet": True, "max_speed_mps": 16.0,
                },
            },
            # Ultrahand WELD joint fusing Wing + Fan into one flying contraption!
            {
                "op": "component_set", "id": "alloy.fan",
                "component": {"type": "joint", "kind": "weld", "target_entity": "alloy.wing"},
            },
            # Control ballistic stone block launched from same spot & speed with NO airfoil and NO fan!
            {
                "op": "add_primitive", "id": "control.ballistic", "shape": "box",
                "at_xyz": [4.5, 10.35, 3.0], "size_m": [0.8, 0.4, 0.8], "anchor": "center",
                "body": "rigid", "mass_kg": 54.0, "physics_material": "stone",
                "linear_velocity_mps": [0.0, 0.0, -7.0],
                "material": {"base_color": "#7E7A72", "roughness": 0.88},
            },
        ],
        "p2-build",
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
                {"type": "wait", "seconds": 1.6},
                {
                    "type": "capture", "label": "alloy_wing_flight",
                    "view": {"position": [-11.0, 14.5, 1.0], "target": [-0.5, 11.2, -10.0], "fov": 54.0},
                },
                {"type": "wait", "seconds": 1.2},
            ],
            "assertions": [
                {"type": "entity", "entity": "alloy.wing", "moved_min_m": 18.0},
            ],
        },
    )
    assert res["ok"], f"Ancient Wing test failed: {res}"
    bodies = res["physics"]["bodies"]
    wing = bodies["alloy.wing"]
    fan = bodies["alloy.fan"]
    ctrl = bodies["control.ballistic"]
    wing_pos = wing["position_m"]
    fan_pos = fan["position_m"]
    ctrl_pos = ctrl["position_m"]
    weld_dist = sum((a - b) ** 2 for a, b in zip(wing_pos, fan_pos)) ** 0.5
    lift_y = wing["aero_lift_n"][1]
    print(f"  wing_pos={wing_pos}, lift_y={lift_y:.1f}N, control_ballistic_pos={ctrl_pos}, weld_dist={weld_dist:.3f}m (init ~1.04m)")
    assert wing_pos[1] > ctrl_pos[1] + 5.0, f"Wing should stay WAY higher than ballistic block! wing_y={wing_pos[1]:.2f} vs ctrl_y={ctrl_pos[1]:.2f}"
    assert abs(wing_pos[2]) > abs(ctrl_pos[2]) + 8.0, f"Wing should glide much farther than ballistic block!"
    assert lift_y > 150.0, f"Expected real positive aerodynamic lift > 150 N, got {lift_y:.1f} N"
    assert abs(weld_dist - 1.044) < 0.25, f"Ultrahand weld separated too much: {weld_dist:.3f}m"
    save_showcase_shot(out, "alloy_wing_flight.png", shot_dir, "02_alloy_wing_flight.png")
    return {"wing_y_m": round(wing_pos[1], 2), "ballistic_y_m": round(ctrl_pos[1], 2), "lift_n": round(lift_y, 1), "weld_dist_m": round(weld_dist, 3)}


def test_3_fan_jet_drives_sailboat(tmp: Path, shot_dir: Path) -> dict:
    print("\n[3/7] Aero-Hydro Coupling: Stationary Ancient Fan Wind Jet Stream Driving Floating Sailboat")
    pdir = tmp / "p3_fan_sailboat"
    proj = must("project.create", {"directory": str(pdir), "name": "Fan Sail Trial", "template": "blank"})["project"]

    apply_ops(
        proj,
        [
            {"op": "set", "id": "env.valley", "field": "palette", "value": "meadow_field"},
            {"op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 16.5},
            # Lake water volume
            {
                "op": "add_primitive", "id": "lake.water", "shape": "box",
                "at_xyz": [0.0, 0.0, 0.0], "size_m": [28.0, 3.0, 18.0], "anchor": "bottom",
            },
            {
                "op": "component_set", "id": "lake.water",
                "component": {"type": "water_volume", "fluid": "water", "depth_m": 3.0, "wave_height_m": 0.04},
            },
            # Shore dock holding a stationary Ancient Fan blower pointing +X across the lake!
            {
                "op": "add_primitive", "id": "shore.dock", "shape": "box",
                "at_xyz": [-9.5, 0.0, 0.0], "size_m": [2.2, 3.3, 4.0], "anchor": "bottom",
                "material": {"base_color": "#8E6B47", "roughness": 0.82},
            },
            {
                "op": "add_primitive", "id": "shore.fan", "shape": "cylinder",
                "at_xyz": [-8.4, 3.9, 0.0], "radius_m": 0.55, "height_m": 0.5, "anchor": "center",
                "rotation_deg": [0.0, 0.0, -90.0],
                "material": {"base_color": "#45635B", "roughness": 0.45, "metallic": 0.4},
            },
            {
                "op": "component_set", "id": "shore.fan",
                "component": {
                    "type": "thruster", "kind": "fan", "direction": [0, 1, 0],
                    "active": True, "emit_jet": True, "jet_speed_mps": 20.0, "jet_radius_m": 2.8, "jet_reach_m": 16.0,
                },
            },
            # Floating wooden raft hull with low weighted keel (prevents capsize under strong fan gusts!)
            {
                "op": "add_primitive", "id": "boat.hull", "shape": "box",
                "at_xyz": [-4.5, 2.95, 0.0], "size_m": [2.8, 0.45, 2.0], "anchor": "center",
                "body": "rigid", "mass_kg": 95.0, "physics_material": "wood",
                "com_offset_m": [0.0, -0.55, 0.0],
                "material": {"base_color": "#A37444", "roughness": 0.80},
            },
            # Vertical sail rigidly welded to hull catching the Fan's wind jet!
            {
                "op": "add_primitive", "id": "boat.sail", "shape": "box",
                "at_xyz": [-4.5, 4.25, 0.0], "size_m": [0.12, 2.0, 1.9], "anchor": "center",
                "body": "rigid", "mass_kg": 8.0, "physics_material": "cloth",
                "material": {"base_color": "#F5EAD2", "roughness": 0.85},
            },
            {
                "op": "component_set", "id": "boat.sail",
                "component": {
                    "type": "aerofoil", "preset": "sail", "area_m2": 4.4,
                    "chord_axis": [0, 0, -1], "normal_axis": [1, 0, 0],
                },
            },
            {
                "op": "component_set", "id": "boat.sail",
                "component": {"type": "joint", "kind": "weld", "target_entity": "boat.hull"},
            },
        ],
        "p3-build",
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
                {"type": "wait", "seconds": 3.5},
                {
                    "type": "capture", "label": "fan_sailboat",
                    "view": {"position": [-2.0, 6.2, 11.5], "target": [-1.5, 3.6, 0.0], "fov": 52.0},
                },
            ],
            "assertions": [
                {"type": "entity", "entity": "boat.hull", "moved_min_m": 3.5, "in_water": True},
            ],
        },
    )
    assert res["ok"], f"Fan->Sailboat test failed: {res}"
    hull = res["physics"]["bodies"]["boat.hull"]
    sail = res["physics"]["bodies"]["boat.sail"]
    dx = hull["position_m"][0] - (-4.5)
    print(f"  boat.hull dx={dx:+.2f}m, y={hull['position_m'][1]:.2f}m, submerged={hull['submerged_fraction']:.2f}, sail_aero_lift_x={sail['aero_lift_n'][0]:.1f}N")
    assert dx > 3.5, f"Expected Fan jet stream to blow sailboat +X by > 3.5m, got {dx:.2f}m"
    assert 0.15 <= hull["submerged_fraction"] <= 0.85, f"Hull should float cleanly! submerged={hull['submerged_fraction']:.2f}"
    save_showcase_shot(out, "fan_sailboat.png", shot_dir, "03b_fan_sailboat.png")
    return {"boat_dx_m": round(dx, 2), "submerged": round(hull["submerged_fraction"], 2)}


def test_4_buoyancy_and_river_flow(tmp: Path, shot_dir: Path) -> dict:
    print("\n[4/7] Fluid Mechanics: Archimedes Buoyancy Density Ordering (LightWood > Wood > Ice > Stone/Metal) + River Current")
    pdir = tmp / "p4_buoyancy_river"
    proj = must("project.create", {"directory": str(pdir), "name": "Buoyancy and Advection", "template": "blank"})["project"]

    apply_ops(
        proj,
        [
            {"op": "set", "id": "env.valley", "field": "palette", "value": "meadow_field"},
            {"op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 11.2},
            # Flowing Venus river channel (water surface at y = 3.2m, bed at y = 0.0m, flowing +X at 2.4 m/s!)
            {
                "op": "add_primitive", "id": "river.water", "shape": "box",
                "at_xyz": [0.0, 0.0, 0.0], "size_m": [34.0, 3.2, 12.0], "anchor": "bottom",
            },
            {
                "op": "component_set", "id": "river.water",
                "component": {
                    "type": "water_volume", "fluid": "water", "depth_m": 3.2,
                    "flow_mps": [2.4, 0.0, 0.0], "wave_height_m": 0.05, "wave_wavelength_m": 2.6,
                },
            },
            # River banks for visual framing
            {
                "op": "add_primitive", "id": "bank.north", "shape": "box",
                "at_xyz": [0.0, 0.0, -7.5], "size_m": [34.0, 3.8, 3.2], "anchor": "bottom",
                "material": {"base_color": "#6E9A54", "roughness": 0.88},
            },
            {
                "op": "add_primitive", "id": "bank.south", "shape": "box",
                "at_xyz": [0.0, 0.0, 7.5], "size_m": [34.0, 3.8, 3.2], "anchor": "bottom",
                "material": {"base_color": "#6E9A54", "roughness": 0.88},
            },
            # 5 identical 0.9m cubes with 5 authentic Venus materials dropped at x = -6.0!
            {
                "op": "add_primitive", "id": "cube.light_wood", "shape": "box",
                "at_xyz": [-6.0, 3.8, -3.6], "size_m": [0.9, 0.9, 0.9], "anchor": "center",
                "body": "rigid", "mass_kg": 18.0, "physics_material": "light_wood",
                "material": {"base_color": "#E5C687", "roughness": 0.78},
            },
            {
                "op": "add_primitive", "id": "cube.wood", "shape": "box",
                "at_xyz": [-6.0, 3.8, -1.8], "size_m": [0.9, 0.9, 0.9], "anchor": "center",
                "body": "rigid", "mass_kg": 32.0, "physics_material": "wood",
                "material": {"base_color": "#9E6A3A", "roughness": 0.82},
            },
            {
                "op": "add_primitive", "id": "cube.ice", "shape": "box",
                "at_xyz": [-6.0, 3.8, 0.0], "size_m": [0.9, 0.9, 0.9], "anchor": "center",
                "body": "rigid", "mass_kg": 48.0, "physics_material": "ice",
                "material": {"base_color": "#A6E3F5", "roughness": 0.14},
            },
            {
                "op": "add_primitive", "id": "cube.stone", "shape": "box",
                "at_xyz": [-6.0, 3.8, 1.8], "size_m": [0.9, 0.9, 0.9], "anchor": "center",
                "body": "rigid", "mass_kg": 120.0, "physics_material": "stone",
                "material": {"base_color": "#737068", "roughness": 0.90},
            },
            {
                "op": "add_primitive", "id": "cube.metal", "shape": "box",
                "at_xyz": [-6.0, 3.8, 3.6], "size_m": [0.9, 0.9, 0.9], "anchor": "center",
                "body": "rigid", "mass_kg": 160.0, "physics_material": "metal",
                "material": {"base_color": "#58626C", "roughness": 0.32, "metallic": 0.85},
            },
        ],
        "p4-build",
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
                {"type": "wait", "seconds": 3.5},
                {
                    "type": "capture", "label": "buoyancy_river",
                    "view": {"position": [-2.5, 7.6, 11.2], "target": [-1.2, 2.4, 0.0], "fov": 50.0},
                },
            ],
            "assertions": [
                {"type": "entity", "entity": "cube.light_wood", "in_water": True, "y_min_m": 3.0},
                {"type": "entity", "entity": "cube.wood", "in_water": True, "y_min_m": 2.8},
                {"type": "entity", "entity": "cube.stone", "in_water": True, "y_max_m": 0.85},
                {"type": "entity", "entity": "cube.metal", "in_water": True, "y_max_m": 0.85},
            ],
        },
    )
    assert res["ok"], f"Buoyancy river test failed: {res}"
    b = res["physics"]["bodies"]
    ylw = b["cube.light_wood"]["position_m"][1]
    yw  = b["cube.wood"]["position_m"][1]
    yi  = b["cube.ice"]["position_m"][1]
    ys  = b["cube.stone"]["position_m"][1]
    ym  = b["cube.metal"]["position_m"][1]
    dx_wood = b["cube.wood"]["position_m"][0] - (-6.0)
    print(f"  Equilibrium Y: light_wood={ylw:.2f}m > wood={yw:.2f}m > ice={yi:.2f}m > stone={ys:.2f}m, metal={ym:.2f}m | wood river drift dx={dx_wood:+.2f}m")
    assert ylw > yw > yi > ys, f"Expected strict Archimedes density order light_wood > wood > ice > stone!"
    assert yi > ym + 1.5, f"Ice (0.90) should float cleanly well above sunk metal (2.60)!"
    assert dx_wood > 3.5, f"Expected flowing river to advect wood downstream > 3.5m, got {dx_wood:.2f}m"
    save_showcase_shot(out, "buoyancy_river.png", shot_dir, "03_buoyancy_river.png")
    return {"y_light_wood": round(ylw, 2), "y_wood": round(yw, 2), "y_ice": round(yi, 2), "y_stone": round(ys, 2), "y_metal": round(ym, 2), "wood_drift_m": round(dx_wood, 2)}


def test_5_hydrofoil_and_swimming(tmp: Path, shot_dir: Path) -> dict:
    print("\n[5/7] Fluid Mechanics: Underwater Hydrofoil Steering (JS API) + Player Deep-Water Swimming")
    pdir = tmp / "p5_hydrofoil_swim"
    proj = must("project.create", {"directory": str(pdir), "name": "Rudder and Swimming", "template": "sandbox"})["project"]

    apply_ops(
        proj,
        [
            {"op": "add_primitive", "id": "lake.main", "shape": "box", "at_xyz": [0.0, 0.0, -4.0], "size_m": [36.0, 3.0, 32.0], "anchor": "bottom"},
            {"op": "component_set", "id": "lake.main", "component": {"type": "water_volume", "fluid": "water", "depth_m": 3.0, "flow_mps": [0.4, 0.0, 0.0]}},
            # Boat A: Straight rudder (0 deg)
            {
                "op": "add_primitive", "id": "boat.straight", "shape": "box",
                "at_xyz": [-5.0, 2.9, 6.0], "size_m": [1.3, 0.4, 2.6], "anchor": "center",
                "body": "rigid", "mass_kg": 70.0, "physics_material": "wood",
                "material": {"base_color": "#A37444", "roughness": 0.8},
            },
            {"op": "component_set", "id": "boat.straight", "component": {"type": "thruster", "kind": "fan", "direction": [0, 0, -1], "thrust_n": 680.0, "active": True, "emit_jet": False}},
            {"op": "component_set", "id": "boat.straight", "component": {"type": "hydrofoil", "area_m2": 0.55, "offset_m": [0, -0.15, 1.05], "rudder_angle_deg": 0.0}},
            # Boat B: Steered rudder (+28 deg via JavaScriptCore world.setRudderAngle!)
            {
                "op": "add_primitive", "id": "boat.turn", "shape": "box",
                "at_xyz": [3.0, 2.9, 6.0], "size_m": [1.3, 0.4, 2.6], "anchor": "center",
                "body": "rigid", "mass_kg": 70.0, "physics_material": "wood",
                "material": {"base_color": "#2E8A78", "roughness": 0.72},
            },
            {"op": "component_set", "id": "boat.turn", "component": {"type": "thruster", "kind": "fan", "direction": [0, 0, -1], "thrust_n": 680.0, "active": True, "emit_jet": False}},
            {"op": "component_set", "id": "boat.turn", "component": {"type": "hydrofoil", "area_m2": 0.55, "offset_m": [0, -0.15, 1.05], "rudder_angle_deg": 0.0}},
            # Place player in the lake to test swimming!
            {"op": "remove_entity", "id": "actor.player"},
            {"op": "add_player", "id": "actor.player", "at_xyz": [10.0, 2.2, 4.0]},
            # JS script sets rudder angle & queries sampleWater + getBodyState!
            {
                "op": "script_set", "id": "script.helm",
                "code": (
                    "function venusInit(w, g, eid) {\n"
                    "  w.setRudderAngle('boat.turn', 28.0);\n"
                    "  var ws = w.sampleWater(3.0, 2.0, 6.0);\n"
                    "  g.setVar('water_detected', ws.in_water);\n"
                    "}\n"
                    "function venusStep(dt) {\n"
                    "  var st = world.getBodyState('boat.turn');\n"
                    "  if (st) { gameplay.setVar('boat_turn_speed', st.speed_mps); }\n"
                    "}\n"
                ),
            },
            {"op": "gameplay_set", "mode": "merge", "variables": {"water_detected": False, "boat_turn_speed": 0.0}},
        ],
        "p5-build",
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
                {"type": "input", "actions": ["north"], "duration_s": 4.2},
            ],
            "assertions": [
                {"type": "var", "var": "water_detected", "op": "==", "value": True},
                {"type": "var", "var": "boat_turn_speed", "op": ">", "value": 1.5},
            ],
        },
    )
    assert res["ok"], f"Hydrofoil/Swim test failed: {res}"
    b = res["physics"]["bodies"]
    dx_straight = b["boat.straight"]["position_m"][0] - (-5.0)
    dx_turn     = b["boat.turn"]["position_m"][0] - 3.0
    dz_straight = b["boat.straight"]["position_m"][2] - 6.0
    lateral_sep = abs(dx_turn - dx_straight)
    ps = res["player_state"]
    p_end = res["player_end_m"]
    print(f"  straight(dx={dx_straight:+.2f}, dz={dz_straight:+.2f}) vs steered(dx={dx_turn:+.2f}) -> lateral_diff={lateral_sep:.2f}m | player swimming={ps['swimming']}, depth={ps['water_depth_m']:.2f}m, z={p_end[2]:.2f}m")
    assert lateral_sep > 2.2, f"Expected hydrofoil rudder steering lateral divergence > 2.2m, got {lateral_sep:.2f}m"
    assert ps["swimming"] and ps["in_water"], f"Expected player swimming in deep lake! got {ps}"
    assert p_end[2] < -2.0, f"Expected player to swim north past z=-2m, got {p_end[2]:.2f}m"
    return {"hydrofoil_turn_diff_m": round(lateral_sep, 2), "player_swimming": ps["swimming"], "swim_z_m": round(p_end[2], 2)}


def test_6_friction_stacking_and_balloon(tmp: Path, shot_dir: Path) -> dict:
    print("\n[6/7] Rigid Dynamics & Chemistry: Ice vs Stone Friction + Boulder-Crate Collision + Hot-Air Balloon Thermal Ascent")
    pdir = tmp / "p6_rigid_balloon"
    proj = must("project.create", {"directory": str(pdir), "name": "Friction and Balloon", "template": "blank"})["project"]

    apply_ops(
        proj,
        [
            {"op": "set", "id": "env.valley", "field": "palette", "value": "pasture"},
            {"op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 17.8},
            # 6a. Ice vs Stone sliding race (identical initial velocity +6.5 m/s along +X)
            {
                "op": "add_primitive", "id": "slide.ice", "shape": "box",
                "at_xyz": [-8.0, 0.35, 3.0], "size_m": [0.7, 0.7, 0.7], "anchor": "center",
                "body": "rigid", "mass_kg": 25.0, "physics_material": "ice",
                "linear_velocity_mps": [6.5, 0.0, 0.0],
                "material": {"base_color": "#9FE2F7", "roughness": 0.12},
            },
            {
                "op": "add_primitive", "id": "slide.stone", "shape": "box",
                "at_xyz": [-8.0, 0.35, 5.0], "size_m": [0.7, 0.7, 0.7], "anchor": "center",
                "body": "rigid", "mass_kg": 25.0, "physics_material": "stone",
                "linear_velocity_mps": [6.5, 0.0, 0.0],
                "material": {"base_color": "#78746D", "roughness": 0.90},
            },
            # 6b. Stacked wooden crates + rolling heavy stone boulder collision!
            {
                "op": "add_primitive", "id": "crate.bottom", "shape": "box",
                "at_xyz": [2.0, 0.45, 2.0], "size_m": [0.9, 0.9, 0.9], "anchor": "center",
                "body": "rigid", "mass_kg": 18.0, "physics_material": "wood",
                "material": {"base_color": "#B6844C", "roughness": 0.80},
            },
            {
                "op": "add_primitive", "id": "crate.top", "shape": "box",
                "at_xyz": [2.0, 1.36, 2.0], "size_m": [0.9, 0.9, 0.9], "anchor": "center",
                "body": "rigid", "mass_kg": 16.0, "physics_material": "wood",
                "material": {"base_color": "#C7975A", "roughness": 0.78},
            },
            {
                "op": "add_primitive", "id": "boulder.heavy", "shape": "sphere",
                "at_xyz": [-2.2, 0.7, 2.0], "radius_m": 0.65, "anchor": "center",
                "body": "rigid", "mass_kg": 180.0, "physics_material": "stone",
                "linear_velocity_mps": [7.5, 0.0, 0.0],
                "material": {"base_color": "#64605B", "roughness": 0.88},
            },
            # 6c. Ultrahand Hot-Air Balloon + Welded Wooden Gondola over a blazing Campfire!
            {
                "op": "add_primitive", "id": "balloon.fire", "shape": "cylinder",
                "at_xz": [0.0, -4.5], "radius_m": 0.55, "height_m": 0.32,
                "material": {"base_color": "#5B3F26", "roughness": 0.9},
            },
            {
                "op": "component_set", "id": "balloon.fire",
                "component": {"type": "fire_source", "active": True, "radius_m": 4.3, "updraft_height_m": 18.0, "updraft_speed_mps": 7.5, "intensity": 1.2},
            },
            {
                "op": "add_primitive", "id": "balloon.gondola", "shape": "box",
                "at_xyz": [0.0, 1.2, -4.5], "size_m": [1.8, 0.25, 1.8], "anchor": "center",
                "body": "rigid", "mass_kg": 22.0, "physics_material": "wood",
                "material": {"base_color": "#A87946", "roughness": 0.82},
            },
            {
                "op": "add_primitive", "id": "balloon.envelope", "shape": "sphere",
                "at_xyz": [0.0, 3.0, -4.5], "radius_m": 1.15, "anchor": "center",
                "body": "rigid", "mass_kg": 14.0, "physics_material": "alloy",
                "material": {"base_color": "#E6B84C", "roughness": 0.65},
            },
            {
                "op": "component_set", "id": "balloon.envelope",
                "component": {"type": "thruster", "kind": "balloon", "thrust_n": 540.0, "active": True, "require_heat": True, "max_speed_mps": 2.6},
            },
            {
                "op": "component_set", "id": "balloon.envelope",
                "component": {"type": "joint", "kind": "weld", "target_entity": "balloon.gondola"},
            },
            # Unheated control balloon far from fire -> must NOT rise!
            {
                "op": "add_primitive", "id": "balloon.cold", "shape": "sphere",
                "at_xyz": [9.0, 1.15, -4.5], "radius_m": 1.0, "anchor": "center",
                "body": "rigid", "mass_kg": 14.0, "physics_material": "alloy",
                "material": {"base_color": "#8E9AA0", "roughness": 0.72},
            },
            {
                "op": "component_set", "id": "balloon.cold",
                "component": {"type": "thruster", "kind": "balloon", "thrust_n": 680.0, "active": True, "require_heat": True},
            },
        ],
        "p6-build",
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
                {"type": "wait", "seconds": 2.4},
                {
                    "type": "capture", "label": "balloon_and_rigid",
                    "view": {"position": [-9.5, 6.8, 10.5], "target": [1.0, 4.2, -2.0], "fov": 54.0},
                },
            ],
            "assertions": [
                {"type": "entity", "entity": "balloon.gondola", "y_min_m": 4.5},
                {"type": "entity", "entity": "balloon.cold", "y_max_m": 1.6},
                {"type": "entity", "entity": "crate.bottom", "moved_min_m": 1.0},
                {"type": "entity", "entity": "crate.top", "moved_min_m": 0.8},
            ],
        },
    )
    assert res["ok"], f"Rigid/Balloon test failed: {res}"
    b = res["physics"]["bodies"]
    dx_ice = b["slide.ice"]["position_m"][0] - (-8.0)
    dx_stone = b["slide.stone"]["position_m"][0] - (-8.0)
    gondola_y = b["balloon.gondola"]["position_m"][1]
    cold_y = b["balloon.cold"]["position_m"][1]
    crate_hit = b["crate.bottom"]["position_m"][0] - 2.0
    print(f"  ice_slide={dx_ice:.2f}m vs stone_slide={dx_stone:.2f}m (ratio={dx_ice / max(dx_stone, 0.1):.1f}x) | boulder knocked crate dx={crate_hit:+.2f}m | heated gondola_y={gondola_y:.2f}m vs cold_balloon_y={cold_y:.2f}m")
    assert dx_ice > dx_stone * 2.5, f"Ice must slide far farther than Stone! ice={dx_ice:.2f} vs stone={dx_stone:.2f}"
    assert gondola_y > 4.5 and cold_y < 1.6, f"Only heated balloon should ascend! heated={gondola_y:.2f}, cold={cold_y:.2f}"
    save_showcase_shot(out, "balloon_and_rigid.png", shot_dir, "04_balloon_and_rigid.png")
    return {
        "ice_slide_m": round(dx_ice, 2),
        "stone_slide_m": round(dx_stone, 2),
        "crate_knock_dx_m": round(crate_hit, 2),
        "balloon_gondola_y_m": round(gondola_y, 2),
        "cold_balloon_y_m": round(cold_y, 2),
    }


def test_7_ai_schema_and_validation(tmp: Path) -> dict:
    print("\n[7/7] AI-Native Schema, Project Describe, Live Session 'glide', & Logic Audit")
    pdir = tmp / "p7_schema"
    proj = must("project.create", {"directory": str(pdir), "name": "Physics API", "template": "sandbox"})["project"]
    desc = must("project.describe", {"project": proj})
    assert "venus_physics" in desc, "project.describe missing venus_physics metadata"
    zp = desc["venus_physics"]
    for comp in ("water_volume", "wind_zone", "aerofoil", "hydrofoil", "thruster", "joint", "fire_source", "buoyancy"):
        assert comp in desc["gameplay"]["component_types"], f"Missing component_type {comp}"
    for mat in ("wood", "light_wood", "stone", "metal", "ice", "alloy"):
        assert mat in zp["materials"], f"Missing material {mat}"

    # Verify logic.validate catches broken joint target cleanly
    apply_ops(
        proj,
        [
            {"op": "add_primitive", "id": "bad.box", "shape": "box", "at_xz": [0, 0], "body": "rigid"},
            {"op": "component_set", "id": "bad.box", "component": {"type": "joint", "kind": "weld", "target_entity": "nonexistent.entity"}},
        ],
        "p7-bad-joint",
    )
    bad_val = must("logic.validate", {"project": proj})
    assert not bad_val["ok"] and any(e["code"] == "entity_missing" for e in bad_val["errors"]), f"Expected logic.validate to catch missing joint target: {bad_val}"

    # Verify station.json content_sha256 is 100% preserved!
    station_desc = must("project.describe", {"project": str(ROOT / "Venus.venus")})
    expected_sha = "a57a4e4b69f59a2bd6c24f312dcaed0745346215bb2172e0dc3812b8743f9058"
    assert station_desc["content_sha256"] == expected_sha, f"station.json hash drifted! {station_desc['content_sha256']}"
    print(f"  venus_physics materials={len(zp['materials'])}, components={len(zp['components'])}, bad_joint caught=True, station_sha256=EXACT MATCH")
    return {"materials": len(zp["materials"]), "components": len(zp["components"]), "station_sha256_preserved": True}


def main():
    out_env = os.environ.get("VENUS_PHYSICS_SHOTS")
    shot_dir = Path(out_env) if out_env else (Path(tempfile.gettempdir()) / "venus_physics_shots")
    with tempfile.TemporaryDirectory(prefix="venus-venus-physics-") as td:
        tmp = Path(td)
        summary = {
            "paraglider_thermal": test_1_paraglider_and_thermal(tmp, shot_dir),
            "alloy_wing": test_2_alloy_wing_glider(tmp, shot_dir),
            "fan_sailboat": test_3_fan_jet_drives_sailboat(tmp, shot_dir),
            "buoyancy_river": test_4_buoyancy_and_river_flow(tmp, shot_dir),
            "hydrofoil_swim": test_5_hydrofoil_and_swimming(tmp, shot_dir),
            "rigid_balloon": test_6_friction_stacking_and_balloon(tmp, shot_dir),
            "ai_schema": test_7_ai_schema_and_validation(tmp),
            "shots_dir": str(shot_dir),
        }
    print("\n=== ALL 7 VENUS PHYSICS VERIFICATION SUITES PASSED ===")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
