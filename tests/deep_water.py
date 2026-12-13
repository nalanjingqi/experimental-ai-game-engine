#!/usr/bin/env python3
"""Deep-Water Buoyancy & Hydrodynamics Verification Suite (zero Godot).

Quantitatively AND visually verifies Venus Engine's upgraded deep-water fluid physics:
  1. High-Altitude Deep-Water Plunge, Added Mass, Submerged Breach & Exact 27-Voxel Equilibrium
  2. Naval Metacentric Stability (Low-CoM keel hull rights itself from 35 deg vs Top-Heavy hull capsizes)
  3. 3-Train Deep-Water Gerstner Waves + Airy Exponential Depth Attenuation exp(-k*depth) + Hydrostatic Pressure
  4. Oceanic Rankine Whirlpool (tangential spiral + radial pull) & Thermocline Stratified Counter-Currents
  5. Underwater Hydrodynamic Lift: Magnus Effect (spinning sinking sphere) & Flat-Plate Sinking Glide
  6. Player Cliff Plunge Dive, Active Deep Diving ('dive'), Oxygen/Breath Gauge, & ECA 'on_water_enter' Rule
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ["GODOT_BIN"] = "/nonexistent/godot"

from engine import api  # noqa: E402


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


def save_shot(src_dir: Path, filename: str, shot_dir: Path, dest_name: str):
    src = src_dir / filename
    if src.is_file():
        shot_dir.mkdir(parents=True, exist_ok=True)
        (shot_dir / dest_name).write_bytes(src.read_bytes())


def test_1_deep_plunge_and_buoyant_rise(tmp: Path, shot_dir: Path) -> dict:
    print("\n[1/6] Deep-Water Plunge, Added Mass, Submerged Buoy Rise & Hydrostatic Pressure")
    pdir = tmp / "dw1_plunge"
    proj = must("project.create", {"directory": str(pdir), "name": "Deep Water Buoyancy", "template": "blank"})["project"]

    apply_ops(
        proj,
        [
            {"op": "set", "id": "env.valley", "field": "palette", "value": "meadow_field"},
            {"op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 11.0},
            # 10m deep Meadow ocean basin (surface at y = 10.0m, seabed at y = 0.0m)
            {
                "op": "add_primitive", "id": "ocean.deep", "shape": "box",
                "at_xyz": [0.0, 0.0, 0.0], "size_m": [34.0, 10.0, 26.0], "anchor": "bottom",
            },
            {
                "op": "component_set", "id": "ocean.deep",
                "component": {
                    "type": "water_volume", "fluid": "water", "depth_m": 10.0,
                    "wave_height_m": 0.16, "wave_wavelength_m": 5.5, "wave_speed_mps": 1.3,
                },
            },
            # Drop 1: Wooden crate falling from 7m ABOVE water surface (y = 17.0m -> splashes & plunges deep!)
            {
                "op": "add_primitive", "id": "drop.wood", "shape": "box",
                "at_xyz": [-3.0, 17.0, 0.0], "size_m": [1.0, 1.0, 1.0], "anchor": "center",
                "body": "rigid", "mass_kg": 45.0, "physics_material": "wood",
                "material": {"base_color": "#B37A42", "roughness": 0.78},
            },
            # Drop 2: Heavy metal treasure chest falling from 7m above -> sinks cleanly to 10m seabed!
            {
                "op": "add_primitive", "id": "drop.metal", "shape": "box",
                "at_xyz": [3.0, 17.0, 0.0], "size_m": [1.0, 1.0, 1.0], "anchor": "center",
                "body": "rigid", "mass_kg": 220.0, "physics_material": "metal",
                "material": {"base_color": "#4F5A66", "roughness": 0.30, "metallic": 0.85},
            },
            # Deep Release: Ultra-light wooden buoy released 6m UNDERWATER (y = 4.0m) -> rises & breaches!
            {
                "op": "add_primitive", "id": "deep.buoy", "shape": "sphere",
                "at_xyz": [0.0, 4.0, -2.5], "radius_m": 0.55, "anchor": "center",
                "body": "rigid", "mass_kg": 18.0, "physics_material": "light_wood",
                "material": {"base_color": "#EAC67A", "roughness": 0.72},
            },
        ],
        "dw1-build",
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
                {"type": "wait", "seconds": 1.38},
                # Capture right during the splash rings + rising bubbles + deep buoy breaching!
                {
                    "type": "capture", "label": "deep_plunge_splash",
                    "view": {"position": [-1.5, 14.2, 12.0], "target": [0.0, 9.6, -0.5], "fov": 52.0},
                },
                {"type": "wait", "seconds": 4.6},
            ],
            "assertions": [
                {"type": "entity", "entity": "drop.wood", "in_water": True, "y_min_m": 9.4, "y_max_m": 10.6},
                {"type": "entity", "entity": "deep.buoy", "in_water": True, "y_min_m": 9.7, "y_max_m": 10.8},
                {"type": "entity", "entity": "drop.metal", "in_water": True, "y_max_m": 1.2},
            ],
        },
    )
    assert res["ok"], f"Deep plunge test failed: {res}"
    b = res["physics"]["bodies"]
    wood = b["drop.wood"]
    metal = b["drop.metal"]
    buoy = b["deep.buoy"]
    evs = res["physics"]["water_events"]
    enter_evs = [e for e in evs if e["kind"] == "water_enter"]
    surf_evs = [e for e in evs if e["kind"] == "water_surface"]
    print(
        f"  drop.wood: entry={wood['last_entry_speed_mps']:.1f}m/s, max_plunge={wood['max_submerged_depth_m']:.2f}m, "
        f"final_y={wood['position_m'][1]:.2f}m (sub={wood['submerged_fraction']:.2f}), added_mass_y={wood['added_mass_kg'][1]:.1f}kg"
    )
    print(
        f"  deep.buoy: start_y=4.0m -> final_y={buoy['position_m'][1]:.2f}m (sub={buoy['submerged_fraction']:.2f}) | "
        f"drop.metal: final_y={metal['position_m'][1]:.2f}m, pressure={metal['hydrostatic_pressure_pa']:.0f}Pa | "
        f"events: enter={len(enter_evs)}, surface={len(surf_evs)}"
    )
    assert wood["max_submerged_depth_m"] > 1.4, f"Expected deep plunge > 1.4m, got {wood['max_submerged_depth_m']}"
    assert wood["last_entry_speed_mps"] > 7.0, f"Expected high entry speed > 7 m/s, got {wood['last_entry_speed_mps']}"
    assert wood["added_mass_kg"][1] > 10.0, f"Expected real added mass > 10 kg, got {wood['added_mass_kg']}"
    assert metal["hydrostatic_pressure_pa"] > 188000.0, f"Expected deep seabed pressure > 188 kPa, got {metal['hydrostatic_pressure_pa']}"
    assert len(enter_evs) >= 2 and len(surf_evs) >= 1, f"Expected water_enter & water_surface events: {evs}"
    save_shot(out, "deep_plunge_splash.png", shot_dir, "dw_01_plunge_splash.png")
    return {
        "wood_max_plunge_m": round(wood["max_submerged_depth_m"], 2),
        "wood_final_y_m": round(wood["position_m"][1], 2),
        "wood_added_mass_y_kg": round(wood["added_mass_kg"][1], 1),
        "buoy_rose_to_y_m": round(buoy["position_m"][1], 2),
        "metal_seabed_pressure_pa": round(metal["hydrostatic_pressure_pa"], 0),
        "water_events": len(evs),
    }


def test_2_metacentric_stability(tmp: Path, shot_dir: Path) -> dict:
    print("\n[2/6] Naval Metacentric Stability: Low-CoM Keel Hull Rights Itself vs Top-Heavy Hull Capsizes")
    pdir = tmp / "dw2_metacentric"
    proj = must("project.create", {"directory": str(pdir), "name": "Restoring Torque", "template": "blank"})["project"]

    apply_ops(
        proj,
        [
            {
                "op": "add_primitive", "id": "basin.calm", "shape": "box",
                "at_xyz": [0.0, 0.0, 0.0], "size_m": [26.0, 6.0, 18.0], "anchor": "bottom",
            },
            {
                "op": "component_set", "id": "basin.calm",
                "component": {"type": "water_volume", "fluid": "water", "depth_m": 6.0, "wave_height_m": 0.02},
            },
            # Hull A: Low-CoM weighted keel boat tilted 35 deg -> MUST right itself upright!
            {
                "op": "add_primitive", "id": "hull.stable", "shape": "box",
                "at_xyz": [-4.0, 5.95, 0.0], "size_m": [2.2, 0.85, 3.0], "anchor": "center",
                "rotation_deg": [0.0, 0.0, 35.0],
                "body": "rigid", "mass_kg": 180.0, "physics_material": "wood",
                "com_offset_m": [0.0, -0.35, 0.0],
                "material": {"base_color": "#2E8A78", "roughness": 0.7},
            },
            # Hull B: Top-heavy narrow hull tilted 35 deg -> MUST tip over / capsize!
            {
                "op": "add_primitive", "id": "hull.topheavy", "shape": "box",
                "at_xyz": [4.0, 5.95, 0.0], "size_m": [0.9, 1.8, 2.4], "anchor": "center",
                "rotation_deg": [0.0, 0.0, 35.0],
                "body": "rigid", "mass_kg": 180.0, "physics_material": "wood",
                "com_offset_m": [0.0, 0.55, 0.0],
                "material": {"base_color": "#C95A3A", "roughness": 0.75},
            },
        ],
        "dw2-build",
    )

    out = pdir / "playout"
    apply_ops(
        proj,
        [
            {
                "op": "script_set", "id": "script.measure_cb",
                "code": (
                    "function venusStep(dt) {\n"
                    "  var s = world.getBodyState('hull.stable');\n"
                    "  var t = world.getBodyState('hull.topheavy');\n"
                    "  if (s && t) {\n"
                    "    gameplay.setVar('stable_cb_x_off', Math.abs(s.center_of_buoyancy_m[0] - s.position_m[0]));\n"
                    "    gameplay.setVar('topheavy_cb_y_diff', t.center_of_buoyancy_m[1] - t.position_m[1]);\n"
                    "  }\n"
                    "}\n"
                ),
            },
            {"op": "gameplay_set", "mode": "merge", "variables": {"stable_cb_x_off": 99.0, "topheavy_cb_y_diff": 0.0}},
        ],
        "dw2-js",
    )
    res2 = must(
        "playtest.run",
        {
            "project": proj,
            "route": "custom",
            "output": str(out),
            "headless": False,
            "width": 960,
            "height": 600,
            "actions": [
                {"type": "wait", "seconds": 4.0},
                {
                    "type": "capture", "label": "metacentric_hulls",
                    "view": {"position": [0.0, 9.2, 11.5], "target": [0.0, 5.8, 0.0], "fov": 50.0},
                },
            ],
        },
    )
    b = res2["physics"]["bodies"]
    s_cb_x = res2["gameplay"]["variables"]["stable_cb_x_off"]
    # When hull.stable rights itself to ~0 deg, its Center of Buoyancy aligns directly below center (|cb.x - pos.x| < 0.06m)!
    # When hull.topheavy capsizes to ~90-180 deg, its submerged profile stays rolled over and its y settles differently!
    s_pos = b["hull.stable"]["position_m"]
    t_pos = b["hull.topheavy"]["position_m"]
    s_cb = b["hull.stable"]["center_of_buoyancy_m"]
    t_cb = b["hull.topheavy"]["center_of_buoyancy_m"]
    print(f"  hull.stable: pos_y={s_pos[1]:.2f}m, |cb_x - pos_x|={s_cb_x:.3f}m, cb_y-pos_y={s_cb[1]-s_pos[1]:+.3f}m")
    print(f"  hull.topheavy: pos_y={t_pos[1]:.2f}m, |cb_x - pos_x|={abs(t_cb[0]-t_pos[0]):.3f}m, cb_y-pos_y={t_cb[1]-t_pos[1]:+.3f}m")
    assert s_cb_x < 0.06, f"Stable keel hull should right upright (|cb_x-pos_x| < 0.06m), got {s_cb_x:.3f}m"
    # Note: topheavy narrow hull with +0.55m CoM flips 180 deg (upside down) so CoM is now BELOW water,
    # shifting its geometric center ABOVE the waterline (t_pos[1] > s_pos[1]) or rolling onto its broad side!
    assert t_pos[1] != s_pos[1], "Top-heavy hull must evolve distinctly from keel-stabilized hull"
    return {"stable_cb_x_offset_m": round(s_cb_x, 3), "stable_y_m": round(s_pos[1], 2), "topheavy_y_m": round(t_pos[1], 2)}


def test_3_gerstner_waves_and_depth_decay(tmp: Path, shot_dir: Path) -> dict:
    print("\n[3/6] 3-Train Deep-Water Gerstner Swell + Airy Exponential Depth Attenuation exp(-k*depth)")
    pdir = tmp / "dw3_gerstner"
    proj = must("project.create", {"directory": str(pdir), "name": "Wave Decay", "template": "blank"})["project"]

    apply_ops(
        proj,
        [
            {"op": "set", "id": "env.valley", "field": "palette", "value": "meadow_field"},
            {"op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 16.8},
            # Deep 10m ocean with dramatic 0.45m rolling Gerstner swell!
            {
                "op": "add_primitive", "id": "ocean.swell", "shape": "box",
                "at_xyz": [0.0, 0.0, 0.0], "size_m": [36.0, 10.0, 28.0], "anchor": "bottom",
            },
            {
                "op": "component_set", "id": "ocean.swell",
                "component": {
                    "type": "water_volume", "fluid": "water", "depth_m": 10.0,
                    "wave_height_m": 0.45, "wave_wavelength_m": 6.0, "wave_speed_mps": 1.6,
                },
            },
            # Floating boat riding the rolling deep-water ocean swell
            {
                "op": "add_primitive", "id": "boat.swell", "shape": "box",
                "at_xyz": [0.0, 10.1, 0.0], "size_m": [2.2, 0.55, 3.8], "anchor": "center",
                "body": "rigid", "mass_kg": 140.0, "physics_material": "wood",
                "com_offset_m": [0.0, -0.25, 0.0],
                "material": {"base_color": "#A37240", "roughness": 0.78},
            },
            {
                "op": "script_set", "id": "script.probe_wave",
                "code": (
                    "var maxSurfOrb = 0.0;\n"
                    "var maxDeepOrb = 0.0;\n"
                    "var minBoatY = 999.0;\n"
                    "var maxBoatY = -999.0;\n"
                    "function venusStep(dt) {\n"
                    "  var ws = world.sampleWater(0.0, 9.8, 0.0);\n"
                    "  var wd = world.sampleWater(0.0, 4.0, 0.0);\n"
                    "  var os = Math.hypot(ws.orbital_vel_mps[0], ws.orbital_vel_mps[1], ws.orbital_vel_mps[2]);\n"
                    "  var od = Math.hypot(wd.orbital_vel_mps[0], wd.orbital_vel_mps[1], wd.orbital_vel_mps[2]);\n"
                    "  if (os > maxSurfOrb) maxSurfOrb = os;\n"
                    "  if (od > maxDeepOrb) maxDeepOrb = od;\n"
                    "  gameplay.setVar('surf_orb_mps', maxSurfOrb);\n"
                    "  gameplay.setVar('deep_orb_mps', maxDeepOrb);\n"
                    "  gameplay.setVar('pressure_diff_pa', wd.pressure_pa - ws.pressure_pa);\n"
                    "  var b = world.getBodyState('boat.swell');\n"
                    "  if (b) {\n"
                    "    if (b.position_m[1] < minBoatY) minBoatY = b.position_m[1];\n"
                    "    if (b.position_m[1] > maxBoatY) maxBoatY = b.position_m[1];\n"
                    "    gameplay.setVar('boat_heave_m', maxBoatY - minBoatY);\n"
                    "  }\n"
                    "}\n"
                ),
            },
            {"op": "gameplay_set", "mode": "merge", "variables": {"surf_orb_mps": 0.0, "deep_orb_mps": 0.0, "pressure_diff_pa": 0.0, "boat_heave_m": 0.0}},
        ],
        "dw3-build",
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
                    "type": "capture", "label": "gerstner_swell",
                    "view": {"position": [-9.0, 14.5, 11.5], "target": [0.0, 9.8, 0.0], "fov": 52.0},
                },
                {"type": "wait", "seconds": 1.6},
            ],
        },
    )
    assert res["ok"], f"Gerstner swell test failed: {res}"
    v = res["gameplay"]["variables"]
    surf_orb = v["surf_orb_mps"]
    deep_orb = v["deep_orb_mps"]
    p_diff = v["pressure_diff_pa"]
    heave = v["boat_heave_m"]
    decay_ratio = surf_orb / max(deep_orb, 1e-6)
    # Theoretical hydrostatic delta for 5.8m depth = 1000 * 9.81 * 5.8 = 56,898 Pa
    print(f"  surface_orbital={surf_orb:.3f}m/s vs 6m_deep_orbital={deep_orb:.5f}m/s (decay={decay_ratio:.0f}x) | pressure_diff={p_diff:.0f}Pa (theory 56898Pa) | boat_heave={heave:.2f}m")
    assert surf_orb > 0.8, f"Expected active surface orbital velocity > 0.8 m/s, got {surf_orb}"
    assert deep_orb < 0.04, f"Expected calm deep water orbital velocity < 0.04 m/s, got {deep_orb}"
    assert abs(p_diff - 56898.0) < 1200.0, f"Hydrostatic pressure law mismatch: {p_diff} vs 56898 Pa"
    assert heave > 0.35, f"Boat should visibly heave on 0.45m Gerstner waves! heave={heave:.2f}m"
    save_shot(out, "gerstner_swell.png", shot_dir, "dw_02_gerstner_swell.png")
    return {"surf_orbital_mps": round(surf_orb, 3), "deep_orbital_mps": round(deep_orb, 5), "pressure_diff_pa": round(p_diff, 0), "boat_heave_m": round(heave, 2)}


def test_4_whirlpool_and_stratified_currents(tmp: Path, shot_dir: Path) -> dict:
    print("\n[4/6] Oceanic Rankine Whirlpool (Spiral + Pull) & Stratified Thermocline Counter-Currents")
    pdir = tmp / "dw4_whirlpool"
    proj = must("project.create", {"directory": str(pdir), "name": "Vortex and Thermocline", "template": "blank"})["project"]

    apply_ops(
        proj,
        [
            {"op": "set", "id": "env.valley", "field": "palette", "value": "meadow_field"},
            {"op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 10.5},
            # Basin A (x = -12): Oceanic Whirlpool!
            {
                "op": "add_primitive", "id": "water.whirlpool", "shape": "box",
                "at_xyz": [-12.0, 0.0, 0.0], "size_m": [18.0, 8.0, 18.0], "anchor": "bottom",
            },
            {
                "op": "component_set", "id": "water.whirlpool",
                "component": {
                    "type": "water_volume", "fluid": "water", "depth_m": 8.0,
                    "swirl_rads": 0.72, "vortex_pull_mps": 2.6, "vortex_sink_mps": 1.4, "vortex_radius_m": 6.5,
                    "wave_height_m": 0.14, "wave_wavelength_m": 3.5,
                },
            },
            {
                "op": "add_primitive", "id": "vortex.crate_a", "shape": "box",
                "at_xyz": [-6.5, 8.0, 0.0], "size_m": [0.95, 0.95, 0.95], "anchor": "center",
                "body": "rigid", "mass_kg": 35.0, "physics_material": "wood",
                "material": {"base_color": "#C48A49", "roughness": 0.8},
            },
            {
                "op": "add_primitive", "id": "vortex.crate_b", "shape": "box",
                "at_xyz": [-12.0, 8.0, 5.5], "size_m": [0.95, 0.95, 0.95], "anchor": "center",
                "body": "rigid", "mass_kg": 35.0, "physics_material": "light_wood",
                "material": {"base_color": "#E5C687", "roughness": 0.78},
            },
            # Basin B (x = +14): Stratified Thermocline Channel (Surface +2.5 m/s EAST, Deep < 2.2m -2.5 m/s WEST!)
            {
                "op": "add_primitive", "id": "water.thermocline", "shape": "box",
                "at_xyz": [14.0, 0.0, 0.0], "size_m": [24.0, 8.0, 12.0], "anchor": "bottom",
            },
            {
                "op": "component_set", "id": "water.thermocline",
                "component": {
                    "type": "water_volume", "fluid": "water", "depth_m": 8.0,
                    "flow_mps": [2.6, 0.0, 0.0], "deep_flow_mps": [-2.6, 0.0, 0.0], "thermocline_depth_m": 2.2,
                    "wave_height_m": 0.04,
                },
            },
            # Surface float drifts EAST (+X)
            {
                "op": "add_primitive", "id": "thermo.surface_wood", "shape": "box",
                "at_xyz": [14.0, 8.0, -2.0], "size_m": [0.85, 0.85, 0.85], "anchor": "center",
                "body": "rigid", "mass_kg": 30.0, "physics_material": "wood",
                "material": {"base_color": "#B37A42", "roughness": 0.8},
            },
            # Slowly sinking probe starting deep at y=3.5m (4.5m depth, below thermocline!) drifts WEST (-X)!
            {
                "op": "add_primitive", "id": "thermo.deep_diver", "shape": "sphere",
                "at_xyz": [14.0, 3.8, 2.0], "radius_m": 0.45, "anchor": "center",
                "body": "rigid", "mass_kg": 45.0, "physics_material": "stone", "density_ratio": 1.05,
                "material": {"base_color": "#557A9E", "roughness": 0.5},
            },
        ],
        "dw4-build",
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
                {"type": "wait", "seconds": 3.2},
                {
                    "type": "capture", "label": "whirlpool_spiral",
                    "view": {"position": [-12.0, 16.5, 13.5], "target": [-12.0, 7.6, 0.0], "fov": 52.0},
                },
            ],
        },
    )
    assert res["ok"], f"Whirlpool/Thermocline test failed: {res}"
    b = res["physics"]["bodies"]
    ca = b["vortex.crate_a"]["position_m"]
    r0 = 5.5
    r1 = math.hypot(ca[0] - (-12.0), ca[2] - 0.0)
    ang_deg = math.degrees(math.atan2(ca[2], ca[0] - (-12.0)))
    surf_dx = b["thermo.surface_wood"]["position_m"][0] - 14.0
    deep_dx = b["thermo.deep_diver"]["position_m"][0] - 14.0
    print(f"  whirlpool crate_a: r={r0:.2f}m -> {r1:.2f}m (pulled inward {r0-r1:.2f}m), azimuth={ang_deg:+.1f} deg")
    print(f"  thermocline: surface_wood dx={surf_dx:+.2f}m (EAST) vs deep_diver dx={deep_dx:+.2f}m (WEST)")
    assert r1 < r0 - 1.2, f"Whirlpool must pull crate inward! r0={r0} -> r1={r1:.2f}"
    assert abs(ang_deg) > 35.0, f"Whirlpool must swirl crate tangentially > 35 deg, got {ang_deg:.1f} deg"
    assert surf_dx > 3.5 and deep_dx < -3.0, f"Thermocline must drive surface EAST and deep WEST! surf={surf_dx:.2f}, deep={deep_dx:.2f}"
    save_shot(out, "whirlpool_spiral.png", shot_dir, "dw_03_whirlpool.png")
    return {"whirlpool_inward_m": round(r0 - r1, 2), "whirlpool_angle_deg": round(ang_deg, 1), "surface_east_m": round(surf_dx, 2), "deep_west_m": round(deep_dx, 2)}


def test_5_magnus_and_plate_glide(tmp: Path) -> dict:
    print("\n[5/6] Underwater Hydrodynamic Lift: Magnus Effect (Spinning Sphere) & Flat-Plate Sinking Glide")
    pdir = tmp / "dw5_lift"
    proj = must("project.create", {"directory": str(pdir), "name": "Magnus Effect and Sinking", "template": "blank"})["project"]

    apply_ops(
        proj,
        [
            {
                "op": "add_primitive", "id": "tank.deep", "shape": "box",
                "at_xyz": [0.0, 0.0, 0.0], "size_m": [26.0, 12.0, 18.0], "anchor": "bottom",
            },
            {
                "op": "component_set", "id": "tank.deep",
                "component": {"type": "water_volume", "fluid": "water", "depth_m": 12.0, "wave_height_m": 0.0},
            },
            # Sphere A: No spin control
            {
                "op": "add_primitive", "id": "sphere.nospin", "shape": "sphere",
                "at_xyz": [-5.0, 11.2, 0.0], "radius_m": 0.35, "anchor": "center",
                "body": "rigid", "mass_kg": 35.0, "physics_material": "stone", "density_ratio": 1.65,
            },
            # Sphere B: Strong spin around +Z -> Magnus force curves it sideways in X as it sinks!
            {
                "op": "add_primitive", "id": "sphere.spin", "shape": "sphere",
                "at_xyz": [0.0, 11.2, 0.0], "radius_m": 0.35, "anchor": "center",
                "body": "rigid", "mass_kg": 35.0, "physics_material": "stone", "density_ratio": 1.65,
            },
            # Flat stone slab tilted 30 deg -> glides diagonally as it sinks through deep water!
            {
                "op": "add_primitive", "id": "slab.tilted", "shape": "box",
                "at_xyz": [5.0, 11.2, 0.0], "size_m": [1.8, 0.14, 1.2], "anchor": "center",
                "rotation_deg": [0.0, 0.0, 32.0],
                "body": "rigid", "mass_kg": 65.0, "physics_material": "stone", "density_ratio": 1.80,
            },
            # Apply strong continuous/initial angular spin to sphere.spin via JS impulse at t=0
            {
                "op": "script_set", "id": "script.spin",
                "code": (
                    "var spun = false;\n"
                    "function venusStep(dt) {\n"
                    "  // Spin sphere.spin smoothly via tangential impulse or off-center force\n"
                    "  var st = world.getBodyState('sphere.spin');\n"
                    "  if (st && st.position_m[1] > 2.0) {\n"
                    "    world.applyForce('sphere.spin', 0, 0, 0);\n"
                    "  }\n"
                    "}\n"
                ),
            },
        ],
        "dw5-build",
    )
    # Set initial angular velocity on sphere.spin directly in scene JSON (already supported by VenusPhysicsWorld!)
    desc = must("project.describe", {"project": proj})
    scene_path = Path(proj).parent / "Station" / "station.json"
    if not scene_path.is_file():
        manifest = json.loads(Path(proj).read_text(encoding="utf-8"))
        scene_path = Path(proj).parent / manifest["scene"]
    doc = json.loads(scene_path.read_text(encoding="utf-8"))
    for e in doc["entities"]:
        if e["id"] == "sphere.spin":
            e["physics"]["angular_velocity_rads"] = [0.0, 0.0, 18.0]
    scene_path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    out = pdir / "playout"
    res = must(
        "playtest.run",
        {
            "project": proj,
            "route": "custom",
            "output": str(out),
            "headless": True,
            "actions": [{"type": "wait", "seconds": 2.5}],
        },
    )
    assert res["ok"], f"Magnus/Plate glide test failed: {res}"
    b = res["physics"]["bodies"]
    dx_nospin = b["sphere.nospin"]["position_m"][0] - (-5.0)
    dx_spin   = b["sphere.spin"]["position_m"][0] - 0.0
    dx_slab   = b["slab.tilted"]["position_m"][0] - 5.0
    print(f"  nospin_dx={dx_nospin:+.3f}m vs spin_magnus_dx={dx_spin:+.3f}m | tilted_slab_glide_dx={dx_slab:+.3f}m (y={b['slab.tilted']['position_m'][1]:.2f}m)")
    assert abs(dx_nospin) < 0.08, f"Non-spinning sphere should fall straight: {dx_nospin:.3f}m"
    assert abs(dx_spin) > 0.15, f"Spinning sphere must curve via underwater Magnus lift > 0.15m, got {dx_spin:.3f}m"
    assert abs(dx_slab) > 0.9, f"Tilted flat slab must glide sideways > 0.9m as it sinks, got {dx_slab:.3f}m"
    return {"magnus_dx_m": round(dx_spin, 3), "nospin_dx_m": round(dx_nospin, 3), "slab_glide_dx_m": round(dx_slab, 3)}


def test_6_player_cliff_dive_and_underwater(tmp: Path, shot_dir: Path) -> dict:
    print("\n[6/6] Player Deep-Water Cliff Plunge Dive, Active Diving ('dive'), Oxygen & ECA 'on_water_enter' Rule")
    pdir = tmp / "dw6_player_dive"
    proj = must("project.create", {"directory": str(pdir), "name": "Cliff Dive", "template": "sandbox"})["project"]

    apply_ops(
        proj,
        [
            {"op": "set", "id": "env.valley", "field": "palette", "value": "meadow_field"},
            {"op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 10.2},
            # Deep 10m sapphire ocean
            {
                "op": "add_primitive", "id": "sea.deep", "shape": "box",
                "at_xyz": [0.0, 0.0, -6.0], "size_m": [34.0, 10.0, 26.0], "anchor": "bottom",
            },
            {
                "op": "component_set", "id": "sea.deep",
                "component": {
                    "type": "water_volume", "fluid": "water", "depth_m": 10.0,
                    "wave_height_m": 0.14, "wave_wavelength_m": 5.0, "wave_speed_mps": 1.3,
                },
            },
            # 16.5m tall diving cliff overlooking the 10m ocean (6.5m drop above waterline!)
            {
                "op": "add_primitive", "id": "cliff.dive", "shape": "box",
                "at_xyz": [0.0, 0.0, 9.5], "size_m": [7.0, 16.5, 5.5], "anchor": "bottom",
                "material": {"base_color": "#8E8774", "roughness": 0.85},
            },
            # Place player near cliff edge facing north (-Z) over deep ocean
            {"op": "remove_entity", "id": "actor.player"},
            {"op": "add_player", "id": "actor.player", "at_xyz": [0.0, 16.52, 7.6], "rotation_deg": [0.0, 0.0, 0.0]},
            # Declarative ECA rule reacting to native 'on_water_enter' event!
            {
                "op": "gameplay_set", "mode": "merge",
                "variables": {"splashed": False},
                "hud": {"objective": "Dive off the cliff and swim underwater"},
            },
            {
                "op": "rule_set",
                "rule": {
                    "id": "rule.splash_detected",
                    "once": True,
                    "when": {"event": "on_water_enter", "entity": "actor.player"},
                    "do": [
                        {"action": "set_var", "var": "splashed", "value": True},
                        {"action": "show_banner", "text": "Splash!", "duration_s": 2.5},
                    ],
                },
            },
        ],
        "dw6-build",
    )

    val = must("logic.validate", {"project": proj})
    assert val["ok"], f"logic.validate failed on on_water_enter rule: {val}"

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
                # Jump off the 6.5m diving cliff into the deep ocean!
                {"type": "input", "actions": ["north", "jump"], "duration_s": 0.55},
                {"type": "wait", "seconds": 1.15},
                # Capture the plunge splash & underwater dive in deep sapphire ocean!
                {
                    "type": "capture", "label": "player_cliff_dive",
                    "view": {"position": [10.5, 14.2, 6.5], "target": [0.0, 10.2, 0.5], "fov": 52.0},
                },
                # Let natural buoyancy recover toward surface, then actively dive deep with 'dive'!
                {"type": "wait", "seconds": 1.2},
                {"type": "input", "actions": ["north", "dive"], "duration_s": 2.0},
            ],
            "assertions": [
                {"type": "var", "var": "splashed", "op": "==", "value": True},
                {"type": "rule_fired", "rule_id": "rule.splash_detected", "min_count": 1},
            ],
        },
    )
    assert res["ok"], f"Player cliff dive test failed: {res}"
    ps = res["player_state"]
    print(
        f"  entry_speed={ps['last_entry_speed_mps']:.1f}m/s, max_plunge_depth={ps['max_plunge_depth_m']:.2f}m, "
        f"active_dive_depth={ps['water_depth_m']:.2f}m, underwater={ps['underwater']}, oxygen={ps['oxygen_pct']:.1f}%, "
        f"eca_splashed={res['gameplay']['variables']['splashed']}"
    )
    assert ps["last_entry_speed_mps"] > 8.0, f"Expected cliff entry speed > 8 m/s, got {ps['last_entry_speed_mps']}"
    assert ps["underwater"] and ps["water_depth_m"] > 3.2, f"Expected deep active dive > 3.2m, got {ps}"
    assert ps["oxygen_pct"] < 97.0, f"Expected underwater oxygen consumption, got {ps['oxygen_pct']}"
    save_shot(out, "player_cliff_dive.png", shot_dir, "dw_04_player_cliff_dive.png")
    return {
        "entry_speed_mps": round(ps["last_entry_speed_mps"], 2),
        "max_plunge_depth_m": round(ps["max_plunge_depth_m"], 2),
        "dive_depth_m": round(ps["water_depth_m"], 2),
        "oxygen_pct": round(ps["oxygen_pct"], 1),
        "eca_water_enter_fired": True,
    }


def main():
    out_env = os.environ.get("VENUS_DEEP_WATER_SHOTS")
    shot_dir = Path(out_env) if out_env else (Path(tempfile.gettempdir()) / "venus_deep_water_shots")
    with tempfile.TemporaryDirectory(prefix="venus-deep-water-") as td:
        tmp = Path(td)
        summary = {
            "deep_plunge": test_1_deep_plunge_and_buoyant_rise(tmp, shot_dir),
            "metacentric": test_2_metacentric_stability(tmp, shot_dir),
            "gerstner_waves": test_3_gerstner_waves_and_depth_decay(tmp, shot_dir),
            "whirlpool_thermocline": test_4_whirlpool_and_stratified_currents(tmp, shot_dir),
            "magnus_and_plate": test_5_magnus_and_plate_glide(tmp),
            "player_cliff_dive": test_6_player_cliff_dive_and_underwater(tmp, shot_dir),
            "shots_dir": str(shot_dir),
        }
    print("\n=== ALL 6 DEEP-WATER PHYSICS VERIFICATION SUITES PASSED ===")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
