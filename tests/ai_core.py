"""Phase 1 AI-native engine verification: universal 3D scene, spatial queries, free/grid cameras, MCP multi-project & multimodal, persistent worker parity & speed, and stdlib Python 3.12 compatibility."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
VENUS = str(ROOT / "venus")
EMBEDDED_PY = Path.home() / "Applications/Venus Engine.app/Contents/Resources/Python/bin/python3.12"
EXPECTED_STATION_SHA = "a57a4e4b69f59a2bd6c24f312dcaed0745346215bb2172e0dc3812b8743f9058"


class MCPClient:
    def __init__(self, python_bin=None, env=None):
        cmd = [python_bin, VENUS, "mcp"] if python_bin else [VENUS, "mcp"]
        self.proc = subprocess.Popen(
            cmd,
            cwd=ROOT,
            env=env or os.environ.copy(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        self.seq = 0

    def __enter__(self):
        hello = self.rpc(
            "initialize",
            {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "phase1-audit", "version": "1"}},
        )
        assert hello["protocolVersion"] == "2025-11-25", hello
        assert hello["serverInfo"]["version"] >= "0.4.0", hello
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
        assert line, "MCP server closed stdout unexpectedly"
        reply = json.loads(line)
        assert reply["id"] == self.seq and "error" not in reply, reply
        return reply["result"]

    def call_raw(self, name, arguments):
        return self.rpc("tools/call", {"name": name, "arguments": arguments})

    def tool(self, name, arguments, expect_ok=True):
        res = self.call_raw(name, arguments)
        body = res["structuredContent"]
        assert body["ok"] == expect_ok and res["isError"] == (not expect_ok), body
        return body["result" if expect_ok else "error"], res["content"]


def run_suite(tmp: Path):
    report = {"ok": False, "checks": {}}

    with MCPClient() as agent:
        # 1. Protocol, tool discovery, baseline hash parity, and schema/error hardening
        assert len(agent.tools) >= 21, agent.tools
        assert {"project.open", "scene.spatial", "frame.capture_grid"} <= set(agent.tools)
        station_desc, _ = agent.tool("project.describe", {})
        assert station_desc["content_sha256"] == EXPECTED_STATION_SHA, station_desc["content_sha256"]

        # exclusiveMinimum validation fix
        err_prim, _ = agent.tool(
            "scene.apply",
            {
                "base_revision": station_desc["revision"],
                "request_id": "bad-radius",
                "operations": [{"op": "add_primitive", "id": "bad.s", "shape": "sphere", "at_xz": [0, 0], "radius_m": 0}],
            },
            expect_ok=False,
        )
        assert err_prim["code"] == "invalid_params" and err_prim.get("exclusiveMinimum") == 0, err_prim

        # Actionable recovery hints + fuzzy suggestions
        err_miss, _ = agent.tool(
            "scene.apply",
            {
                "base_revision": station_desc["revision"],
                "request_id": "typo-entity",
                "operations": [{"op": "set", "id": "tower.rof", "field": "visible", "value": False}],
            },
            expect_ok=False,
        )
        assert err_miss["code"] == "entity_missing" and "tower.roof" in err_miss.get("suggestions", []) and err_miss.get("hint"), err_miss

        # Asset thumbnail inline in MCP
        asset_desc, asset_content = agent.tool(
            "asset.describe", {"id": "veg.ridge_pine", "include_thumbnail": True}
        )
        asset_imgs = [c for c in asset_content if c["type"] == "image"]
        assert len(asset_imgs) == 1 and len(base64.b64decode(asset_imgs[0]["data"])) > 500
        report["checks"]["baseline_and_schema"] = {
            "tools": len(agent.tools),
            "station_sha256_preserved": True,
            "exclusiveMinimum_enforced": True,
            "fuzzy_suggestions": err_miss["suggestions"],
            "mcp_asset_thumbnail_bytes": len(base64.b64decode(asset_imgs[0]["data"])),
        }

        # 2. Dynamic multi-project switching inside a single MCP session
        proj_a_dir = tmp / "proj_a"
        proj_b_dir = tmp / "proj_b"
        created_a, _ = agent.tool("project.create", {"directory": str(proj_a_dir), "name": "AI Plaza", "template": "blank", "open": True})
        assert created_a["opened"] is True
        desc_a, _ = agent.tool("project.describe", {})
        assert desc_a["name"] == "AI Plaza" and desc_a["layout"] == "blank"
        blank_sha0 = desc_a["content_sha256"]

        created_b, _ = agent.tool("project.create", {"directory": str(proj_b_dir), "name": "Alternate Scene", "template": "blank", "open": False})
        # Active project is still A, while per-call project override reads B
        desc_b_override, _ = agent.tool("project.describe", {"project": created_b["project"]})
        desc_a_still, _ = agent.tool("project.describe", {})
        assert desc_b_override["name"] == "Alternate Scene" and desc_a_still["name"] == "AI Plaza"
        agent.tool("project.open", {"project": created_b["project"]})
        assert agent.tool("project.describe", {})[0]["name"] == "Alternate Scene"
        agent.tool("project.open", {"project": created_a["project"]})
        assert agent.tool("project.describe", {})[0]["name"] == "AI Plaza"
        report["checks"]["mcp_multi_project"] = {"switched_and_isolated": True}

        # 3. Universal 3D scene authoring: primitives, lights, parenting, rotation, scale, collision, cameras, duplicate, remove, revert
        build_receipt, _ = agent.tool(
            "scene.apply",
            {
                "base_revision": 0,
                "request_id": "build-courtyard-01",
                "operations": [
                    {
                        "op": "add_primitive",
                        "id": "stage.plinth",
                        "name": "Platform",
                        "shape": "box",
                        "at_xz": [0, 0],
                        "size_m": [4.0, 0.8, 4.0],
                        "material": {"base_color": "#A89F91", "roughness": 0.75},
                        "collision": "auto",
                    },
                    {
                        "op": "add_primitive",
                        "id": "stage.pillar",
                        "name": "Main Pillar",
                        "shape": "cylinder",
                        "at_xyz": [-1.2, 0.8, -1.2],
                        "radius_m": 0.35,
                        "height_m": 2.4,
                        "parent": "stage.plinth",
                        "material": {"base_color": "#D4C9B8", "roughness": 0.65},
                        "collision": "auto",
                    },
                    {
                        "op": "duplicate_entity",
                        "source_id": "stage.pillar",
                        "id": "stage.pillar_east",
                        "name": "East Pillar",
                        "offset_delta_m": [2.4, 0.0, 0.0],
                    },
                    {
                        "op": "add_primitive",
                        "id": "ramp.entry",
                        "name": "Ramp Up",
                        "shape": "ramp",
                        "at_xz": [0, 3.5],
                        "size_m": [2.2, 0.8, 3.0],
                        "material": {"base_color": "#8C7A65", "roughness": 0.85},
                    },
                    {
                        "op": "add_primitive",
                        "id": "orb.beacon",
                        "name": "Orb",
                        "shape": "sphere",
                        "at_xyz": [0, 2.8, 0],
                        "anchor": "center",
                        "radius_m": 0.45,
                        "material": {
                            "base_color": "#FFD166",
                            "roughness": 0.2,
                            "metallic": 0.85,
                            "emission_color": "#FF9F1C",
                            "emission_energy": 3.5,
                        },
                    },
                    {
                        "op": "add_primitive",
                        "id": "wall.blocker",
                        "name": "Barrier Wall",
                        "shape": "box",
                        "at_xz": [0, 7.0],
                        "size_m": [4.0, 3.0, 0.5],
                        "material": {"base_color": "#6D7B82", "roughness": 0.8},
                    },
                    {
                        "op": "add_primitive",
                        "id": "block.clipping",
                        "name": "Overlap Block",
                        "shape": "box",
                        "at_xz": [1.5, 0.0],
                        "size_m": [1.5, 1.0, 1.5],
                    },
                    {
                        "op": "add_primitive",
                        "id": "block.sunk",
                        "name": "Buried Block",
                        "shape": "box",
                        "at_xyz": [-5.0, -0.5, 0.0],
                        "size_m": [1.0, 1.0, 1.0],
                    },
                    {
                        "op": "add_primitive",
                        "id": "prop.capsule",
                        "shape": "capsule",
                        "at_xz": [4.5, 2.0],
                        "radius_m": 0.3,
                        "height_m": 1.2,
                        "body": "rigid",
                        "mass_kg": 18.0,
                    },
                    {
                        "op": "add_light",
                        "id": "light.beacon",
                        "light_type": "omni",
                        "at_xyz": [0, 3.4, 0],
                        "color": "#FFD280",
                        "energy": 4.0,
                        "range_m": 14.0,
                        "shadow": True,
                    },
                    {
                        "op": "add_light",
                        "id": "light.spot",
                        "light_type": "spot",
                        "at_xyz": [4, 5, 4],
                        "rotation_deg": [-40, 45, 0],
                        "color": "#A6D8FF",
                        "energy": 3.0,
                        "range_m": 18.0,
                        "spot_angle_deg": 40.0,
                    },
                    {
                        "op": "camera_set",
                        "id": "camera.courtyard",
                        "name": "Plaza View",
                        "position": [8.0, 5.5, 10.0],
                        "target": [0.0, 1.4, 0.0],
                        "fov": 46.0,
                    },
                ],
            },
        )
        assert build_receipt["revision"] == 1 and "camera.courtyard" in build_receipt["affected_cameras"]

        # Place library asset with custom id, rotation, scale, and auto/box collision
        tree_receipt, _ = agent.tool(
            "asset.place",
            {
                "base_revision": 1,
                "request_id": "place-courtyard-tree",
                "asset": "veg.ridge_pine",
                "id": "courtyard.apple",
                "name": "Plaza Tree",
                "at_xz": [-6.0, -4.0],
                "rotation_deg": [0, 45, 0],
                "scale": [1.15, 1.15, 1.15],
                "collision": "box",
                "tags": ["landmark"],
            },
        )
        assert tree_receipt["revision"] == 2 and tree_receipt["changes"][0]["id"] == "courtyard.apple"

        # Parent cycle protection
        err_cycle, _ = agent.tool(
            "scene.apply",
            {
                "base_revision": 2,
                "request_id": "cycle-check",
                "operations": [{"op": "set", "id": "stage.plinth", "field": "parent", "value": "stage.pillar"}],
            },
            expect_ok=False,
        )
        assert err_cycle["code"] == "invalid_value", err_cycle

        # 4. 3D Spatial Awareness (all 5 modes!)
        t_sp0 = time.monotonic()
        sp_bounds, _ = agent.tool("scene.spatial", {"mode": "bounds", "ids": ["stage.plinth", "stage.pillar", "orb.beacon", "courtyard.apple"]})
        t_sp1 = time.monotonic()
        by_id = {x["id"]: x for x in sp_bounds["items"]}
        assert by_id["stage.plinth"]["has_bounds"] and by_id["stage.plinth"]["has_collider"]
        assert abs(by_id["stage.plinth"]["size_m"][1] - 0.8) < 0.02
        assert abs(by_id["stage.pillar"]["aabb_min_m"][1] - 0.8) < 0.02, by_id["stage.pillar"]
        assert by_id["orb.beacon"]["height_above_ground_m"] > 1.5
        assert by_id["courtyard.apple"]["has_bounds"] and by_id["courtyard.apple"]["has_collider"]

        sp_overlaps, _ = agent.tool("scene.spatial", {"mode": "overlaps"})
        inter_pairs = {tuple(sorted((x["a"], x["b"]))) for x in sp_overlaps["intersections"]}
        floating_ids = {x["id"] for x in sp_overlaps["floating"]}
        sunk_ids = {x["id"] for x in sp_overlaps["sunk"]}
        assert ("block.clipping", "stage.plinth") in inter_pairs, inter_pairs
        assert "orb.beacon" in floating_ids, floating_ids
        assert "block.sunk" in sunk_ids, sunk_ids

        sp_los_blocked, _ = agent.tool("scene.spatial", {"mode": "line_of_sight", "from_m": [0, 2.0, 11.0], "to_entity": "orb.beacon"})
        assert sp_los_blocked["clear"] is False and sp_los_blocked["hit_entity"] == "wall.blocker", sp_los_blocked

        # Remove blocker + clipping/sunk blocks, rotate plinth, check children follow & LOS clears!
        cleanup_receipt, _ = agent.tool(
            "scene.apply",
            {
                "base_revision": 2,
                "request_id": "clean-courtyard",
                "operations": [
                    {"op": "remove_entity", "id": "wall.blocker"},
                    {"op": "remove_entity", "id": "block.clipping"},
                    {"op": "remove_entity", "id": "block.sunk"},
                    {"op": "rotate", "id": "stage.plinth", "delta_deg": [0, 30, 0]},
                ],
            },
        )
        assert cleanup_receipt["revision"] == 3
        sp_los_clear, _ = agent.tool("scene.spatial", {"mode": "line_of_sight", "from_m": [0, 2.0, 11.0], "to_entity": "orb.beacon"})
        assert sp_los_clear["clear"] is True, sp_los_clear

        sp_ground, _ = agent.tool("scene.spatial", {"mode": "ground", "points_xz": [[0, 3.5], [10, 10]]})
        ramp_sample = sp_ground["samples"][0]
        flat_sample = sp_ground["samples"][1]
        assert ramp_sample["entity"] == "ramp.entry" and ramp_sample["slope_deg"] > 10.0, ramp_sample
        assert flat_sample["entity"] == "ground" and flat_sample["slope_deg"] < 1.0, flat_sample

        sp_nearby, _ = agent.tool("scene.spatial", {"mode": "nearby", "entity": "stage.plinth", "radius_m": 6.0})
        assert any(x["id"] == "ramp.entry" for x in sp_nearby["items"]), sp_nearby

        # Physics probe directly on placed apple tree collider
        tree_box = by_id["courtyard.apple"]
        probe_tree, _ = agent.tool("physics.probe", {"origin_m": [tree_box["center_m"][0], tree_box["aabb_max_m"][1] + 2.0, tree_box["center_m"][2]]})
        assert probe_tree["hit"] and probe_tree["entity"] == "courtyard.apple", probe_tree

        report["checks"]["universal_3d_and_spatial"] = {
            "spatial_bounds_ms": round((t_sp1 - t_sp0) * 1000, 1),
            "detected_overlap": ("block.clipping", "stage.plinth") in inter_pairs,
            "detected_floating": "orb.beacon" in floating_ids,
            "detected_sunk": "block.sunk" in sunk_ids,
            "los_blocked_then_clear": True,
            "ramp_slope_deg": round(ramp_sample["slope_deg"], 2),
            "placed_tree_has_physics_collider": True,
        }

        # 5. Free-form cameras, diagnostic MCP images, and multi-view capture_grid
        shot_focus, focus_content = agent.tool(
            "frame.capture",
            {
                "view": {"focus": "courtyard.apple", "azimuth_deg": 40, "elevation_deg": 24, "fov": 45},
                "target": "courtyard.apple",
                "width": 640,
                "height": 400,
                "include_diagnostic_images": True,
                "output": str(tmp / "shot_apple"),
            },
        )
        focus_imgs = [c for c in focus_content if c["type"] == "image"]
        assert len(focus_imgs) == 2, f"Expected RGB + target_mask, got {len(focus_imgs)}"
        assert shot_focus["visibility"]["visible_pixels"] > 2000, shot_focus["visibility"]

        shot_overview, _ = agent.tool(
            "frame.capture",
            {"view": {"preset": "overview"}, "width": 640, "height": 400, "output": str(tmp / "shot_overview")},
        )
        assert shot_overview["visible_entities"] >= 5

        t_g0 = time.monotonic()
        grid, grid_content = agent.tool(
            "frame.capture_grid",
            {
                "orbit": {"focus": "stage.plinth", "count": 4, "elevation_deg": 28, "include_top": True},
                "tile_width": 320,
                "tile_height": 200,
                "columns": 3,
                "output": str(tmp / "courtyard_grid"),
            },
        )
        t_g1 = time.monotonic()
        grid_imgs = [c for c in grid_content if c["type"] == "image"]
        assert len(grid_imgs) == 1 and Path(grid["grid_png"]).is_file()
        assert len(grid["views"]) == 5 and grid["columns"] == 3 and grid["rows"] == 2
        report["checks"]["free_camera_and_grid"] = {
            "apple_auto_framed_visible_pixels": shot_focus["visibility"]["visible_pixels"],
            "mcp_diagnostic_images_count": len(focus_imgs),
            "overview_visible_entities": shot_overview["visible_entities"],
            "grid_views": len(grid["views"]),
            "grid_size": [grid["width"], grid["height"]],
            "grid_ms": round((t_g1 - t_g0) * 1000, 1),
        }

        # 6. Full revert back to clean rev 0 and exact content hash match
        rev_res, _ = agent.tool("scene.revert", {"base_revision": 3, "request_id": "revert-to-blank-0", "to_revision": 0})
        assert rev_res["content_sha256"] == blank_sha0
        assert agent.tool("project.describe", {})[0]["entity_count"] == 1
        report["checks"]["full_revert_parity"] = {"restored_blank_sha256": True}

    # 7. Persistent Worker vs Cold Capture bit-exact parity + speedup benchmark on Station
    from engine import api, worker, workspace
    workspace.reload_from_env()
    worker.stop_all()

    t_w0 = time.monotonic()
    w1 = api.invoke("frame.capture", {"output": str(tmp / "bench_w1"), "target": "tower.roof"})["result"]
    t_w1 = time.monotonic()
    w2 = api.invoke("frame.capture", {"output": str(tmp / "bench_w2"), "target": "tower.roof"})["result"]
    t_w2 = time.monotonic()

    env_cold = os.environ.copy()
    env_cold["VENUS_NO_WORKER"] = "1"
    t_c0 = time.monotonic()
    cold_proc = subprocess.run(
        [VENUS, "frame.capture", json.dumps({"output": str(tmp / "bench_cold"), "target": "tower.roof"})],
        cwd=ROOT,
        env=env_cold,
        capture_output=True,
        text=True,
        check=True,
    )
    t_c1 = time.monotonic()
    cold = json.loads(cold_proc.stdout)["result"]

    m_w1 = json.loads(Path(w1["manifest"]).read_text())
    m_w2 = json.loads(Path(w2["manifest"]).read_text())
    m_cold = json.loads(Path(cold["manifest"]).read_text())
    assert m_w1["sha256"] == m_w2["sha256"] == m_cold["sha256"], (m_w1["sha256"], m_cold["sha256"])

    # Headless warm vs cold physics probe benchmark
    t_p0 = time.monotonic()
    p1 = api.invoke("physics.probe", {"origin_m": [-2.35, 4, 1.8], "time_s": 0})["result"]
    t_p1 = time.monotonic()
    p2 = api.invoke("physics.probe", {"origin_m": [-2.35, 4, 1.8], "time_s": 0})["result"]
    t_p2 = time.monotonic()
    assert p1["entity"] == p2["entity"] == "bridge.deck"

    report["checks"]["worker_parity_and_speed"] = {
        "worker_cold_start_ms": round((t_w1 - t_w0) * 1000, 1),
        "worker_warm_capture_ms": round((t_w2 - t_w1) * 1000, 1),
        "cold_no_worker_capture_ms": round((t_c1 - t_c0) * 1000, 1),
        "capture_speedup_x": round((t_c1 - t_c0) / max(t_w2 - t_w1, 1e-4), 1),
        "byte_exact_parity_with_cold": True,
        "warm_physics_probe_ms": round((t_p2 - t_p1) * 1000, 1),
    }

    # 8. Embedded Python 3.12 stdlib-only compatibility check (no numpy/PIL)
    if EMBEDDED_PY.is_file():
        env_std = os.environ.copy()
        env_std["PYTHONDONTWRITEBYTECODE"] = "1"
        env_std["PYTHONNOUSERSITE"] = "1"
        out_std = tmp / "stdlib_cap"
        proc_std = subprocess.run(
            [str(EMBEDDED_PY), "-I", "-B", VENUS, "frame.capture", json.dumps({"output": str(out_std), "target": "tower.roof"})],
            cwd=ROOT,
            env=env_std,
            capture_output=True,
            text=True,
            check=True,
        )
        std_cap = json.loads(proc_std.stdout)["result"]
        m_std = json.loads(Path(std_cap["manifest"]).read_text())
        assert m_std["sha256"] == m_cold["sha256"], "Stdlib Python 3.12 encoding differs from numpy encoding!"

        out_std_grid = tmp / "stdlib_grid"
        proc_grid = subprocess.run(
            [
                str(EMBEDDED_PY),
                "-I",
                "-B",
                VENUS,
                "frame.capture_grid",
                json.dumps({"orbit": {"focus": "tower.roof", "count": 2}, "tile_width": 240, "tile_height": 150, "output": str(out_std_grid)}),
            ],
            cwd=ROOT,
            env=env_std,
            capture_output=True,
            text=True,
            check=True,
        )
        std_grid = json.loads(proc_grid.stdout)["result"]
        assert Path(std_grid["grid_png"]).is_file() and std_grid["width"] > 480
        report["checks"]["embedded_python312_stdlib"] = {
            "byte_exact_parity_with_numpy": True,
            "pure_stdlib_grid_stitch_ok": True,
        }

    report["ok"] = True
    return report


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="venus-phase1-") as folder:
        res = run_suite(Path(folder).resolve())
        print(json.dumps(res, ensure_ascii=False, indent=2))
