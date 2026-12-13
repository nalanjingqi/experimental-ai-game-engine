"""Phase 2 verification: decoupled runtime, parametric terrain sculpting, path ribbons, playable sandbox player, all 5 scene.compose macros, smart asset search + contact sheets, and clean decoupled macOS export."""
import base64
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine import terrain as py_terrain, worker

VENUS = str(ROOT / "venus")


class MCPClient:
    def __init__(self):
        self.proc = subprocess.Popen(
            [VENUS, "mcp"],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        self.seq = 0

    def __enter__(self):
        hello = self.rpc(
            "initialize",
            {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "phase2-audit", "version": "1"}},
        )
        ver = tuple(int(x) for x in hello["serverInfo"]["version"].split("."))
        assert ver >= (0, 5, 0), hello
        self.send({"method": "notifications/initialized"})
        self.tools = [t["name"] for t in self.rpc("tools/list", {})["tools"]]
        return self

    def __exit__(self, *unused):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc.stdout.close()

    def send(self, packet):
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", **packet}) + "\n")
        self.proc.stdin.flush()

    def rpc(self, method, params):
        self.seq += 1
        self.send({"id": self.seq, "method": method, "params": params})
        line = self.proc.stdout.readline()
        assert line, "MCP server closed unexpectedly"
        reply = json.loads(line)
        assert reply["id"] == self.seq and "error" not in reply, reply
        return reply["result"]

    def tool(self, name, arguments, expect_ok=True):
        res = self.rpc("tools/call", {"name": name, "arguments": arguments})
        body = res["structuredContent"]
        assert body["ok"] == expect_ok and res["isError"] == (not expect_ok), body
        return body["result" if expect_ok else "error"], res["content"]


def run_suite(tmp: Path):
    report = {"ok": False, "checks": {}}

    with MCPClient() as agent:
        assert len(agent.tools) >= 22 and "scene.compose" in agent.tools

        # 1. Smart asset search: physical height filter, exclude_text, sort, inline details, visual contact sheet
        veg_res, veg_content = agent.tool(
            "asset.search",
            {
                "category": "vegetation",
                "text": "Tree",
                "exclude_text": "snow field",
                "ready_only": True,
                "min_height_m": 4.0,
                "max_height_m": 12.0,
                "sort": "height_desc",
                "include_details": True,
                "contact_sheet": True,
                "sheet_columns": 3,
                "limit": 6,
            },
        )
        assert veg_res["total"] >= 3 and len(veg_res["items"]) >= 3, veg_res
        heights = [item["summary"]["height_m"] for item in veg_res["items"]]
        assert all(4.0 <= h <= 12.0 for h in heights), heights
        assert heights == sorted(heights, reverse=True), heights
        for item in veg_res["items"]:
            hay = " ".join([item["id"], item["name"], *item.get("tags", [])]).casefold()
            assert "snow" not in hay and "snow" not in hay, item
        veg_imgs = [c for c in veg_content if c["type"] == "image"]
        assert len(veg_imgs) == 1 and Path(veg_res["contact_sheet_png"]).is_file()
        assert len(base64.b64decode(veg_imgs[0]["data"])) > 1000
        tree_ids = [item["id"] for item in veg_res["items"][:3]]

        sfx_res, _ = agent.tool(
            "asset.search",
            {
                "category": "sfx",
                "min_duration_s": 0.5,
                "max_duration_s": 3.0,
                "sort": "duration_asc",
                "include_details": True,
                "limit": 5,
            },
        )
        durs = [item["summary"]["duration_s"] for item in sfx_res["items"]]
        assert len(durs) == 5 and all(0.5 <= d <= 3.0 for d in durs) and durs == sorted(durs), durs
        report["checks"]["smart_asset_search"] = {
            "filtered_trees": len(veg_res["items"]),
            "heights_m": heights,
            "contact_sheet_size": [veg_res["contact_sheet"]["width"], veg_res["contact_sheet"]["height"]],
            "sfx_durations_s": durs,
        }

        # 2. Sandbox template + parametric terrain sculpting + path ribbon + exact Python/Godot height parity
        proj_dir = tmp / "sandbox_world"
        created, _ = agent.tool("project.create", {"directory": str(proj_dir), "name": "Wind Sandbox", "template": "sandbox", "open": True})
        desc0, _ = agent.tool("project.describe", {})
        assert desc0["entity_count"] == 2 and desc0["layout"] == "blank"
        sha0 = desc0["content_sha256"]

        road_pts = [[-16.0, 14.0], [-6.0, 8.0], [0.0, 2.0], [6.0, -4.0], [14.0, -14.0]]
        sculpt_res, _ = agent.tool(
            "scene.apply",
            {
                "base_revision": 0,
                "request_id": "sculpt-valley-01",
                "operations": [
                    {
                        "op": "terrain_sculpt",
                        "id": "ground",
                        "mode": "append",
                        "stamps": [
                            {"type": "hill", "center_xz": [-14.0, -12.0], "radius_m": 12.0, "height_m": 5.5, "falloff": "smooth"},
                            {"type": "plateau", "center_xz": [16.0, 10.0], "radius_m": 9.0, "height_m": 3.0, "flat_top_ratio": 0.5},
                            {"type": "basin", "center_xz": [14.0, -2.0], "radius_m": 7.0, "depth_m": 2.0},
                            {"type": "ridge", "points_xz": [[-28.0, -26.0], [0.0, -30.0], [28.0, -24.0]], "width_m": 14.0, "height_m": 7.5},
                            {"type": "flatten_path", "points_xz": road_pts, "width_m": 3.4, "blend_m": 2.8, "target_y_m": None},
                        ],
                    },
                    {
                        "op": "add_path",
                        "id": "road.main",
                        "name": "Dirt Road",
                        "points_xz": road_pts,
                        "width_m": 2.6,
                        "material": {"base_color": "#C9AD7F", "roughness": 0.88},
                    },
                ],
            },
        )
        assert sculpt_res["revision"] == 1

        # Verify exact height parity between Python engine/terrain.py and live Godot trimesh!
        scene_doc = json.loads(Path(created["source"]).read_text())
        sample_pts = [
            [-14.0, -12.0],  # hill peak (exact grid vertex)
            [16.0, 10.0],    # plateau top
            [14.0, -2.0],    # basin bottom
            [0.0, -30.0],    # ridge crest
            [0.0, 2.0],      # road midpoint
            [-6.0, 8.0],     # road bend
        ]
        sp_g, _ = agent.tool("scene.spatial", {"mode": "ground", "points_xz": sample_pts})
        max_err = 0.0
        for sample in sp_g["samples"]:
            x, z = sample["xz"]
            py_y = py_terrain.scene_ground_y(scene_doc, x, z)
            # Road ribbon sits 0.045m above terrain where entity == road.main
            expected_y = py_y + (0.045 if sample["entity"] == "road.main" else 0.0)
            err = abs(sample["y_m"] - expected_y)
            max_err = max(max_err, err)
            assert err < 0.06, (sample, py_y, expected_y, err)
        assert sp_g["samples"][0]["y_m"] > 4.5, sp_g["samples"][0]
        assert sp_g["samples"][2]["y_m"] < -1.0, sp_g["samples"][2]
        assert sp_g["samples"][4]["entity"] == "road.main", sp_g["samples"][4]
        report["checks"]["terrain_and_path"] = {
            "python_godot_max_height_err_m": round(max_err, 5),
            "hill_peak_y_m": round(sp_g["samples"][0]["y_m"], 2),
            "basin_y_m": round(sp_g["samples"][2]["y_m"], 2),
            "road_collider_hit": True,
        }

        # 3. scene.compose: scatter (dry_run + real), avoiding road + player + steep slopes
        dry_sc, _ = agent.tool(
            "scene.compose",
            {
                "base_revision": 1,
                "request_id": "scatter-forest-01",
                "dry_run": True,
                "action": "scatter",
                "prefix": "forest.tree",
                "assets": tree_ids,
                "region": {"center_xz": [0.0, 0.0], "radius_m": 26.0},
                "count": 16,
                "min_spacing_m": 4.2,
                "avoid_paths": True,
                "path_clearance_m": 2.6,
                "avoid_entities": True,
                "max_slope_deg": 22.0,
                "collision": "box",
                "seed": 42,
            },
        )
        assert dry_sc["dry_run"] is True and dry_sc["compose"]["placed"] >= 12
        assert agent.tool("project.describe", {})[0]["revision"] == 1

        real_sc, _ = agent.tool(
            "scene.compose",
            {
                "base_revision": 1,
                "request_id": "scatter-forest-01",
                "action": "scatter",
                "prefix": "forest.tree",
                "assets": tree_ids,
                "region": {"center_xz": [0.0, 0.0], "radius_m": 26.0},
                "count": 16,
                "min_spacing_m": 4.2,
                "avoid_paths": True,
                "path_clearance_m": 2.6,
                "avoid_entities": True,
                "max_slope_deg": 22.0,
                "collision": "box",
                "seed": 42,
            },
        )
        assert real_sc["revision"] == 2 and real_sc["content_sha256"] == dry_sc["content_sha256"]
        scattered_ids = real_sc["compose"]["created_ids"]
        # Verify every scattered tree respects road clearance and min spacing
        q_trees, _ = agent.tool("scene.query", {"kind": "library", "limit": 64})
        coords = [e["position_xz_m"] for e in q_trees["items"] if e["id"] in scattered_ids]
        for x, z in coords:
            d_road = py_terrain._closest_on_polyline(x, z, road_pts)[0]
            assert d_road >= 1.3 + 2.6 - 0.05, (x, z, d_road)
        for i in range(len(coords)):
            for j in range(i + 1, len(coords)):
                assert math.hypot(coords[i][0] - coords[j][0], coords[i][1] - coords[j][1]) >= 4.2 - 0.02

        # 4. scene.compose: arrange (along_path both sides + circle)
        arr_road, _ = agent.tool(
            "scene.compose",
            {
                "base_revision": 2,
                "request_id": "arrange-lanterns",
                "action": "arrange",
                "layout": "along_path",
                "path_id": "road.main",
                "prefix": "road.post",
                "spacing_m": 8.0,
                "lateral_offset_m": 2.1,
                "both_sides": True,
                "face_path": True,
                "primitive": {
                    "shape": "cylinder",
                    "radius_m": 0.14,
                    "height_m": 1.6,
                    "material": {"base_color": "#8E7355", "roughness": 0.8},
                },
            },
        )
        assert arr_road["revision"] == 3 and arr_road["compose"]["placed"] >= 8

        arr_circle, _ = agent.tool(
            "scene.compose",
            {
                "base_revision": 3,
                "request_id": "arrange-plaza-pillars",
                "action": "arrange",
                "layout": "circle",
                "center_xz": [16.0, 10.0],
                "radius_m": 3.5,
                "count": 6,
                "face_center": True,
                "prefix": "plaza.pillar",
                "primitive": {
                    "shape": "box",
                    "size_m": [0.55, 2.2, 0.55],
                    "material": {"base_color": "#D8D0C0", "roughness": 0.7},
                },
            },
        )
        assert arr_circle["revision"] == 4 and arr_circle["compose"]["placed"] == 6

        # 5. scene.compose: place_on_surface (auto flat-slope search + stack on entity top!)
        pl_base, _ = agent.tool(
            "scene.compose",
            {
                "base_revision": 4,
                "request_id": "place-pedestal-flat",
                "action": "place_on_surface",
                "id": "shrine.pedestal",
                "at_xz": [-9.0, -12.0],  # on the sloped side of the hill!
                "max_slope_deg": 8.0,
                "search_radius_m": 10.0,
                "primitive": {
                    "shape": "box",
                    "size_m": [2.0, 1.0, 2.0],
                    "material": {"base_color": "#B8AEA0", "roughness": 0.72},
                },
            },
        )
        assert pl_base["revision"] == 5 and pl_base["compose"]["slope_deg"] <= 8.0 and pl_base["compose"]["relocated_m"] > 0.0

        pl_orb, _ = agent.tool(
            "scene.compose",
            {
                "base_revision": 5,
                "request_id": "stack-relic-orb",
                "action": "place_on_surface",
                "id": "shrine.relic",
                "on_entity": "shrine.pedestal",
                "attach_as_child": True,
                "primitive": {
                    "shape": "sphere",
                    "radius_m": 0.45,
                    "material": {"base_color": "#FFD166", "roughness": 0.2, "metallic": 0.8, "emission_color": "#FF9F1C", "emission_energy": 3.0},
                },
            },
        )
        assert pl_orb["revision"] == 6 and pl_orb["compose"]["parent"] == "shrine.pedestal"
        sp_shrine, _ = agent.tool("scene.spatial", {"mode": "bounds", "ids": ["shrine.pedestal", "shrine.relic"]})
        sb = {x["id"]: x for x in sp_shrine["items"]}
        assert abs(sb["shrine.relic"]["aabb_min_m"][1] - sb["shrine.pedestal"]["aabb_max_m"][1]) < 0.02, sb

        # 6. scene.compose: align (snap floating entities flush to ground + face target)
        float_add, _ = agent.tool(
            "scene.apply",
            {
                "base_revision": 6,
                "request_id": "add-floating-crates",
                "operations": [
                    {"op": "add_primitive", "id": "box.float_a", "shape": "box", "at_xyz": [2.0, 4.5, 4.0], "size_m": [1, 1, 1]},
                    {"op": "add_primitive", "id": "box.float_b", "shape": "box", "at_xyz": [4.5, 5.2, 4.0], "size_m": [1, 1, 1]},
                ],
            },
        )
        assert float_add["revision"] == 7
        al_res, _ = agent.tool(
            "scene.compose",
            {
                "base_revision": 7,
                "request_id": "snap-and-face",
                "action": "align",
                "ids": ["box.float_a", "box.float_b"],
                "snap_to_ground": True,
                "face_target": "actor.player",
            },
        )
        assert al_res["revision"] == 8
        sp_aligned, _ = agent.tool("scene.spatial", {"mode": "bounds", "ids": ["box.float_a", "box.float_b"]})
        for item in sp_aligned["items"]:
            assert abs(item["height_above_ground_m"]) < 0.05, item

        # Put the blocker in front of any scattered canopies on the camera ray.
        # 7. scene.compose: clear_sightline (place landmark + blocker -> verify blocked -> clear_sightline -> verify clear!)
        sl_setup, _ = agent.tool(
            "scene.apply",
            {
                "base_revision": 8,
                "request_id": "sightline-setup",
                "operations": [
                    {
                        "op": "add_primitive",
                        "id": "landmark.obelisk",
                        "shape": "box",
                        "at_xz": [0.0, -10.0],
                        "size_m": [1.4, 5.0, 1.4],
                        "material": {"base_color": "#E07A5F", "roughness": 0.5},
                    },
                    {
                        "op": "add_primitive",
                        "id": "blocker.pillar",
                        "shape": "box",
                        "at_xz": [7.65, 10.4],
                        "size_m": [2.2, 8.0, 2.2],
                        "material": {"base_color": "#556068", "roughness": 0.8},
                    },
                ],
            },
        )
        assert sl_setup["revision"] == 9
        los_before, _ = agent.tool("scene.spatial", {"mode": "line_of_sight", "from_camera": "camera.origin", "to_entity": "landmark.obelisk"})
        assert los_before["clear"] is False and los_before["hit_entity"] == "blocker.pillar", los_before

        sl_clear, _ = agent.tool(
            "scene.compose",
            {
                "base_revision": 9,
                "request_id": "clear-obelisk-view",
                "action": "clear_sightline",
                "camera": "camera.origin",
                "target": "landmark.obelisk",
                "strategy": "shift_lateral",
                "clearance_m": 1.5,
            },
        )
        assert sl_clear["revision"] == 10 and sl_clear["compose"]["cleared_count"] >= 1
        los_after, _ = agent.tool("scene.spatial", {"mode": "line_of_sight", "from_camera": "camera.origin", "to_entity": "landmark.obelisk"})
        assert los_after["clear"] is True, los_after

        # Render a 4-view contact sheet of the composed sandbox world!
        grid_res, _ = agent.tool(
            "frame.capture_grid",
            {
                "orbit": {"focus": [0.0, 1.5, 0.0], "count": 4, "elevation_deg": 30, "distance_m": 26},
                "tile_width": 320,
                "tile_height": 200,
                "columns": 2,
                "output": str(tmp / "sandbox_grid"),
            },
        )
        assert Path(grid_res["grid_png"]).is_file()

        report["checks"]["compose_macros"] = {
            "scattered_trees": len(scattered_ids),
            "road_posts": arr_road["compose"]["placed"],
            "circle_pillars": arr_circle["compose"]["placed"],
            "pedestal_relocated_m": pl_base["compose"]["relocated_m"],
            "stacked_relic_gap_m": round(abs(sb["shrine.relic"]["aabb_min_m"][1] - sb["shrine.pedestal"]["aabb_max_m"][1]), 5),
            "aligned_snapped_to_ground": True,
            "sightline_cleared_count": sl_clear["compose"]["cleared_count"],
        }

        # 8. Decoupled standalone macOS export of the composed sandbox world + native VenusEngine walk/jump check!
        exp_res, _ = agent.tool("build.export", {"output": str(tmp / "Wind Sandbox.app")})
        app = Path(exp_res["app"])
        mac_dir = app / "Contents/MacOS"
        game_dir = app / "Contents/Resources/Engine/Station"
        assert (mac_dir / "Venus").is_file()
        assert (mac_dir / "VenusEngine").is_file()
        assert (app / "Contents/Resources/default.metallib").is_file()
        assert not (mac_dir / "VenusRuntime").exists(), "Legacy Godot runtime leaked into native export!"
        godot_leaks = [p for p in app.rglob("*") if p.suffix in (".gd", ".tscn", ".gdshader", ".gdshaderinc") or p.name == "project.godot"]
        assert not godot_leaks, f"Godot files leaked into native export: {godot_leaks}"
        for station_profile in ("creek_profile.json", "driftwood_profile.json", "raft_profile.json", "sail_profile.json", "steering_profile.json"):
            assert not (game_dir / station_profile).exists(), f"Station-only profile leaked into blank/sandbox export: {station_profile}"
        assert {"Rigs/PlayerRig.json", "Animation/PlayerMotion.json", "Rigs/TrailBot.glb"}.issubset(exp_res["included_dependencies"])

        # Run a live walk + jump check using the exported app's own native VenusEngine + window boot!
        pt_stage = tmp / "exported_play_stage"
        pt_stage.mkdir()
        pt_opts = json.dumps({
            "actions": [
                {"type": "input", "actions": ["north"], "duration_s": 0.75},
                {"type": "input", "actions": ["north", "jump"], "duration_s": 0.5},
            ],
            "assertions": [
                {"type": "distance_min", "meters": 1.5},
            ],
        })
        play_proc = subprocess.run(
            [str(mac_dir / "VenusEngine"), "--playtest-custom", str(game_dir / "station.json"), str(pt_stage), pt_opts, "--headless"],
            env={**os.environ, "VENUS_ENGINE_HOME": str(app / "Contents/Resources/Engine"), "VENUS_LIBRARY": str(app / "Contents/Resources/Engine/ArtLibrary")},
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert play_proc.returncode == 0, play_proc.stderr + play_proc.stdout
        play_line = next(
            (l.removeprefix("VENUS_CUSTOM_PLAYTEST ") for l in play_proc.stdout.splitlines() if l.startswith("VENUS_CUSTOM_PLAYTEST ")),
            None,
        )
        assert play_line, play_proc.stdout + play_proc.stderr
        play_data = json.loads(play_line)
        assert play_data["ok"], play_data
        traj = json.loads((pt_stage / "trajectory.json").read_text(encoding="utf-8"))
        ys = [s["position_m"][1] for s in traj["samples"]]
        jump_delta = max(ys) - ys[0]
        assert jump_delta > 0.3, f"Expected player jump height > 0.3m, got {jump_delta}"

        win_proc = subprocess.run(
            [str(mac_dir / "Venus"), "--quit-after", "15"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert win_proc.returncode == 0, win_proc.stderr + win_proc.stdout
        win_line = next((l.removeprefix("VENUS_GAME_OK ") for l in win_proc.stdout.splitlines() if l.startswith("VENUS_GAME_OK ")), None)
        assert win_line, win_proc.stdout + win_proc.stderr
        win_data = json.loads(win_line)
        assert win_data["ok"] and win_data["mannequin_parts"] == 25, win_data

        report["checks"]["decoupled_sandbox_export"] = {
            "station_files_stripped": True,
            "godot_free": True,
            "bundled_deps": len(exp_res["included_dependencies"]),
            "player_walk_m": round(play_data["distance_m"], 2),
            "player_jump_delta_y_m": round(jump_delta, 2),
            "mannequin_parts": win_data["mannequin_parts"],
        }

        # 9. Full revert back to rev 0 (undoes terrain sculpt, path, scatter, arrange, place, align, sightline!)
        rev_all, _ = agent.tool("scene.revert", {"base_revision": 10, "request_id": "revert-all-phase2", "to_revision": 0})
        assert rev_all["content_sha256"] == sha0
        assert agent.tool("project.describe", {})[0]["entity_count"] == 2
        report["checks"]["full_phase2_revert_parity"] = {"restored_sandbox_sha256": True}

        # 10. Verify add_player works on a blank project and forbids duplicate player
        blank_dir = tmp / "blank_with_player"
        agent.tool("project.create", {"directory": str(blank_dir), "name": "Add Player Test", "template": "blank", "open": True})
        add_p, _ = agent.tool(
            "scene.apply",
            {
                "base_revision": 0,
                "request_id": "add-player-1",
                "operations": [{"op": "add_player", "id": "actor.hero", "at_xz": [0, 3], "move_speed_mps": 5.5}],
            },
        )
        assert add_p["revision"] == 1
        dup_p, _ = agent.tool(
            "scene.apply",
            {
                "base_revision": 1,
                "request_id": "add-player-2",
                "operations": [{"op": "add_player", "id": "actor.hero2", "at_xz": [2, 3]}],
            },
            expect_ok=False,
        )
        assert dup_p["code"] == "player_exists"
        report["checks"]["blank_add_player"] = {"added_and_duplicate_blocked": True}

    worker.stop_all()
    report["ok"] = True
    return report


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="venus-phase2-") as folder:
        res = run_suite(Path(folder).resolve())
        print(json.dumps(res, ensure_ascii=False, indent=2))
