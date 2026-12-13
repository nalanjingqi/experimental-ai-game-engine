#!/usr/bin/env python3
"""End-to-end verification for Phase 3: AI-native gameplay logic, script sandbox, automated & live playtesting."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent
VENUS = ROOT / "venus"
EMBEDDED_PY = Path.home() / "Applications/Venus Engine.app/Contents/Resources/Python/bin/python3.12"


class MCPClient:
    def __init__(self):
        self.proc = subprocess.Popen(
            [sys.executable, str(VENUS), "mcp"],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.seq = 0

    def rpc(self, method, params=None):
        self.seq += 1
        req = {"jsonrpc": "2.0", "id": self.seq, "method": method}
        if params is not None:
            req["params"] = params
        self.proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            err = self.proc.stderr.read()
            raise RuntimeError(f"MCP EOF on {method}: {err}")
        resp = json.loads(line)
        if "error" in resp:
            raise RuntimeError(f"MCP RPC error on {method}: {resp['error']}")
        return resp["result"]

    def call_raw(self, name, arguments=None):
        return self.rpc("tools/call", {"name": name, "arguments": arguments or {}})

    def call(self, name, arguments=None):
        res = self.call_raw(name, arguments)
        sc = res["structuredContent"]
        if not sc["ok"]:
            raise AssertionError(f"Tool {name} failed: {json.dumps(sc['error'], ensure_ascii=False)}")
        return sc["result"], res["content"]

    def close(self):
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()


def check_png(path):
    p = Path(path)
    assert p.is_file() and p.stat().st_size > 200, f"Invalid PNG: {path}"
    assert p.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", f"Bad PNG header: {path}"


def main():
    client = MCPClient()
    active_sid = None
    try:
        # 1. MCP Handshake & tool inventory
        init = client.rpc("initialize", {"protocolVersion": "2025-11-25"})
        ver = tuple(int(x) for x in init["serverInfo"]["version"].split("."))
        assert ver >= (0, 6, 0), init
        tools = {t["name"] for t in client.rpc("tools/list")["tools"]}
        assert len(tools) >= 24, f"Expected >=24 tools, got {len(tools)}: {sorted(tools)}"
        for required in ("logic.validate", "playtest.session", "playtest.run", "scene.apply"):
            assert required in tools
        print(f"[1/8] MCP v{init['serverInfo']['version']} handshake OK ({len(tools)} tools)")

        with tempfile.TemporaryDirectory(prefix="venus-phase3-") as tmp:
            tdir = Path(tmp)
            proj_dir = tdir / "GemGateProject"

            # 2. Create sandbox game & build a complete mini-game atomically
            created, _ = client.call("project.create", {
                "directory": str(proj_dir),
                "name": "Gem Gate Trial",
                "template": "sandbox",
                "open": True,
            })
            desc, _ = client.call("project.describe")
            base_sha = desc["content_sha256"]
            assert desc["available_routes"] == [], "blank/sandbox must keep available_routes empty for backward compat"
            assert desc["gameplay"]["playtest_modes"] == ["route", "custom", "session"]

            sfx_search, _ = client.call("asset.search", {"category": "sfx", "ready_only": True, "limit": 5})
            assert sfx_search["items"], "Expected at least one ready SFX in ArtLibrary"
            pickup_sfx = sfx_search["items"][0]["id"]
            pickup_sfx_file = sfx_search["items"][0]["file"]

            rev = 0
            apply_res, _ = client.call("scene.apply", {
                "base_revision": rev,
                "request_id": "p3-build-minigame",
                "operations": [
                    {
                        "op": "terrain_sculpt",
                        "id": "ground",
                        "mode": "replace",
                        "size_m": [60, 60],
                        "resolution": 48,
                        "stamps": [
                            {"type": "plateau", "center_xz": [0, -6], "radius_m": 18, "height_m": 0.4, "flat_top_ratio": 0.85},
                            {"type": "hill", "center_xz": [-14, -14], "radius_m": 8, "height_m": 3.5},
                        ],
                    },
                    {
                        "op": "add_primitive",
                        "id": "gem.1",
                        "name": "Ruby",
                        "shape": "sphere",
                        "at_xyz": [0.0, 1.15, -4.0],
                        "radius_m": 0.42,
                        "collision": "none",
                        "tags": ["gem"],
                        "material": {"base_color": "#FF3B5C", "roughness": 0.15, "emission_color": "#FF3B5C", "emission_energy": 2.2},
                    },
                    {
                        "op": "add_primitive",
                        "id": "gem.2",
                        "name": "Sapphire",
                        "shape": "sphere",
                        "at_xyz": [3.2, 1.15, -4.0],
                        "radius_m": 0.42,
                        "collision": "none",
                        "tags": ["gem"],
                        "material": {"base_color": "#38BDF8", "roughness": 0.15, "emission_color": "#38BDF8", "emission_energy": 2.2},
                    },
                    {
                        "op": "add_primitive",
                        "id": "gate.door",
                        "name": "Sealed Gate",
                        "shape": "box",
                        "at_xz": [0.0, -7.8],
                        "size_m": [4.2, 3.4, 0.55],
                        "collision": "auto",
                        "material": {"base_color": "#5B6470", "roughness": 0.78},
                    },
                    {
                        "op": "add_primitive",
                        "id": "switch.gate",
                        "name": "Gate Switch",
                        "shape": "cylinder",
                        "at_xz": [-2.4, -6.0],
                        "radius_m": 0.42,
                        "height_m": 1.15,
                        "collision": "auto",
                        "material": {"base_color": "#F59E0B", "roughness": 0.35, "emission_color": "#F59E0B", "emission_energy": 1.0},
                    },
                    {
                        "op": "add_light",
                        "id": "light.gate",
                        "name": "Rune Light",
                        "light_type": "omni",
                        "at_xyz": [0.0, 3.6, -7.8],
                        "color": "#66FFCC",
                        "energy": 0.0,
                        "range_m": 10.0,
                    },
                    {
                        "op": "add_primitive",
                        "id": "npc.guard",
                        "name": "Guard",
                        "shape": "capsule",
                        "at_xz": [6.5, -2.0],
                        "radius_m": 0.38,
                        "height_m": 1.75,
                        "collision": "none",
                        "material": {"base_color": "#9333EA", "roughness": 0.4},
                    },
                    {
                        "op": "add_primitive",
                        "id": "goal.zone",
                        "name": "Finish Platform",
                        "shape": "cylinder",
                        "at_xz": [0.0, -11.2],
                        "radius_m": 1.4,
                        "height_m": 0.25,
                        "collision": "none",
                        "material": {"base_color": "#34D399", "roughness": 0.3, "emission_color": "#34D399", "emission_energy": 1.8},
                    },
                    # Attach components
                    {"op": "component_set", "id": "gem.1", "component": {"type": "collectible", "radius_m": 1.45, "var": "gems", "delta": 1, "sfx": pickup_sfx}},
                    {"op": "component_set", "id": "gem.1", "component": {"type": "rotator", "speed_deg_s": 120.0}},
                    {"op": "component_set", "id": "gem.2", "component": {"type": "collectible", "radius_m": 1.45, "var": "gems", "delta": 1, "sfx": pickup_sfx}},
                    {"op": "component_set", "id": "gem.2", "component": {"type": "rotator", "speed_deg_s": -120.0}},
                    {"op": "component_set", "id": "gate.door", "component": {"type": "mover", "mode": "triggered", "active_offset_m": [0.0, 3.6, 0.0], "speed_mps": 4.8}},
                    {"op": "component_set", "id": "switch.gate", "component": {"type": "interactable", "radius_m": 2.6, "prompt": "Press E to open"}},
                    {"op": "component_set", "id": "npc.guard", "component": {"type": "patrol_npc", "waypoints_xz": [[6.5, -2.0], [6.5, -7.5]], "speed_mps": 2.5, "behavior": "patrol", "detect_radius_m": 3.0}},
                    {"op": "component_set", "id": "goal.zone", "component": {"type": "trigger_zone", "radius_m": 2.0, "once": True}},
                    # Gameplay variables & HUD
                    {
                        "op": "gameplay_set",
                        "variables": {"gems": 0, "gate_open": False, "script_ticks": 0},
                        "hud": {
                            "objective": "Collect 2 gems and open the gate",
                            "counters": [{"var": "gems", "label": "Gem", "max": 2}],
                        },
                    },
                    # ECA Rules
                    {
                        "op": "rule_set",
                        "rule": {
                            "id": "rule.ready_hint",
                            "once": True,
                            "when": {"event": "on_var_changed", "var": "gems"},
                            "if": [{"var": "gems", "op": ">=", "value": 2}],
                            "do": [
                                {"action": "set_objective", "text": "Press E at the gate switch"},
                                {"action": "show_banner", "text": "All gems collected!", "duration_s": 2.5},
                            ],
                        },
                    },
                    {
                        "op": "rule_set",
                        "rule": {
                            "id": "rule.gate_locked",
                            "when": {"event": "on_interact", "entity": "switch.gate"},
                            "if": [{"var": "gems", "op": "<", "value": 2}],
                            "do": [{"action": "show_banner", "text": "Need two gems!", "duration_s": 2.0}],
                        },
                    },
                    {
                        "op": "rule_set",
                        "rule": {
                            "id": "rule.open_gate",
                            "once": True,
                            "when": {"event": "on_interact", "entity": "switch.gate"},
                            "if": [{"var": "gems", "op": ">=", "value": 2}],
                            "do": [
                                {"action": "set_var", "var": "gate_open", "value": True},
                                {"action": "set_mover", "entity": "gate.door", "state": "active"},
                                {"action": "set_light", "entity": "light.gate", "energy": 8.0, "color": "#66FFCC"},
                                {"action": "show_banner", "text": "Gate open!", "duration_s": 3.0},
                                {"action": "set_objective", "text": "Reach the platform beyond the gate"},
                            ],
                        },
                    },
                    {
                        "op": "rule_set",
                        "rule": {
                            "id": "rule.win",
                            "once": True,
                            "when": {"event": "on_enter", "entity": "goal.zone"},
                            "if": [{"var": "gate_open", "op": "==", "value": True}],
                            "do": [{"action": "win_game", "message": "Trial complete!"}],
                        },
                    },
                ],
            })
            rev = apply_res["revision"]
            assert rev == 1
            print(f"[2/8] Built complete mini-game in 1 atomic commit (rev={rev}, sfx={pickup_sfx})")

            # 3. Custom JavaScriptCore sandbox + compile-check + valid mount
            bad_os = client.call_raw("scene.apply", {
                "base_revision": rev,
                "request_id": "p3-bad-os",
                "operations": [{"op": "script_set", "id": "bad.os", "code": "function venus_step(d) { fetch('https://example.com'); }\n"}],
            })["structuredContent"]
            assert not bad_os["ok"] and bad_os["error"]["code"] == "script_sandbox_violation", bad_os

            bad_file = client.call_raw("scene.apply", {
                "base_revision": rev,
                "request_id": "p3-bad-file",
                "operations": [{"op": "script_set", "id": "bad.file", "code": "function venus_step(d) { eval('1+1'); }\n"}],
            })["structuredContent"]
            assert not bad_file["ok"] and bad_file["error"]["code"] == "script_sandbox_violation", bad_file

            bad_syntax = client.call_raw("scene.apply", {
                "base_revision": rev,
                "request_id": "p3-bad-syntax",
                "operations": [{"op": "script_set", "id": "bad.syntax", "code": "function venus_step(delta) { var x = (1 + ; }\n"}],
            })["structuredContent"]
            assert not bad_syntax["ok"] and bad_syntax["error"]["code"] == "script_compile_error", bad_syntax

            valid_script = (
                "let _gp = null;\n"
                "let _n = 0;\n"
                "function venus_init(world, gameplay, entity) {\n"
                "  _gp = gameplay;\n"
                "}\n"
                "function venus_step(delta) {\n"
                "  _n += 1;\n"
                "  if (_n % 10 === 0 && _gp) {\n"
                "    _gp.add_var('script_ticks', 1.0);\n"
                "  }\n"
                "}\n"
            )
            sc_res, _ = client.call("scene.apply", {
                "base_revision": rev,
                "request_id": "p3-valid-script",
                "operations": [{"op": "script_set", "id": "script.pulse", "entity": "goal.zone", "code": valid_script}],
            })
            rev = sc_res["revision"]
            assert (proj_dir / "Scripts/script_pulse.js").is_file()
            print("[3/8] JavaScriptCore sandbox (fetch/eval blocked), syntax check, and valid mount OK")

            # 4. Static logic validator (clean pass + intentional defect detection)
            val_ok, _ = client.call("logic.validate")
            assert val_ok["ok"] and val_ok["error_count"] == 0, val_ok
            assert val_ok["summary"]["has_win_condition"] is True
            assert val_ok["summary"]["rule_count"] == 4
            assert val_ok["summary"]["script_count"] == 1

            # Inject broken rule (entity missing interactable + nonexistent target)
            bad_rule_res, _ = client.call("scene.apply", {
                "base_revision": rev,
                "request_id": "p3-inject-broken-rule",
                "operations": [{
                    "op": "rule_set",
                    "rule": {
                        "id": "rule.broken",
                        "when": {"event": "on_interact", "entity": "gate.door"},
                        "do": [{"action": "set_mover", "entity": "ghost.entity", "state": "active"}],
                    },
                }],
            })
            rev = bad_rule_res["revision"]
            val_bad, _ = client.call("logic.validate")
            assert not val_bad["ok"] and val_bad["error_count"] >= 2, val_bad
            err_codes = {e["code"] for e in val_bad["errors"]}
            assert "missing_required_component" in err_codes and "entity_missing" in err_codes, err_codes
            # Revert broken rule
            rev_res, _ = client.call("scene.revert", {"base_revision": rev, "request_id": "p3-undo-broken-rule", "to_revision": rev - 1})
            rev = rev_res["revision"]
            val_clean, _ = client.call("logic.validate")
            assert val_clean["ok"], val_clean
            print(f"[4/8] Static logic.validate OK (caught {sorted(err_codes)}, clean after revert)")

            # 5. Automated universal playtest (route='custom'): headless negative + GPU full victory
            t0 = time.monotonic()
            locked_run, _ = client.call("playtest.run", {
                "route": "custom",
                "headless": True,
                "actions": [
                    {"type": "move_to", "entity": "switch.gate", "tolerance_m": 1.6},
                    {"type": "interact"},
                ],
                "assertions": [
                    {"type": "var", "var": "gems", "op": "==", "value": 0},
                    {"type": "var", "var": "gate_open", "op": "==", "value": False},
                    {"type": "rule_fired", "rule_id": "rule.gate_locked", "min_count": 1},
                    {"type": "game_status", "value": "playing"},
                ],
            })
            t_headless = time.monotonic() - t0
            assert locked_run["ok"] and locked_run["mode"] == "headless"

            # Verify structured failure diagnostics on failing assertion
            fail_run = client.call_raw("playtest.run", {
                "route": "custom",
                "headless": True,
                "actions": [{"type": "wait", "seconds": 0.2}],
                "assertions": [{"type": "var", "var": "gems", "op": "==", "value": 99}],
            })["structuredContent"]
            assert not fail_run["ok"] and fail_run["error"]["code"] == "playtest_failed"
            assert len(fail_run["error"]["failed_assertions"]) == 1

            # Full GPU playthrough with mid-game HUD screenshots
            t0 = time.monotonic()
            win_run, win_content = client.call("playtest.run", {
                "route": "custom",
                "headless": False,
                "width": 640,
                "height": 400,
                "actions": [
                    {"type": "capture", "label": "start"},
                    {"type": "move_to", "entity": "gem.1", "tolerance_m": 0.8, "sprint": True},
                    {"type": "move_to", "entity": "gem.2", "tolerance_m": 0.8, "sprint": True},
                    {"type": "capture", "label": "gems_collected"},
                    {"type": "move_to", "entity": "switch.gate", "tolerance_m": 1.6, "sprint": True},
                    {"type": "interact"},
                    {"type": "wait", "seconds": 1.0},
                    {"type": "capture", "label": "gate_opened"},
                    {"type": "move_to", "entity": "goal.zone", "tolerance_m": 1.0, "sprint": True},
                    {"type": "capture", "label": "victory"},
                ],
                "assertions": [
                    {"type": "var", "var": "gems", "op": "==", "value": 2},
                    {"type": "var", "var": "gate_open", "op": "==", "value": True},
                    {"type": "var", "var": "script_ticks", "op": ">=", "value": 5},
                    {"type": "game_status", "value": "won"},
                    {"type": "rule_fired", "rule_id": "rule.ready_hint", "min_count": 1},
                    {"type": "rule_fired", "rule_id": "rule.open_gate", "min_count": 1},
                    {"type": "rule_fired", "rule_id": "rule.win", "min_count": 1},
                    {"type": "entity", "entity": "gate.door", "moved_min_m": 2.5},
                    {"type": "entity", "entity": "npc.guard", "moved_min_m": 1.0},
                    {"type": "entity", "entity": "gem.1", "visible": False},
                    {"type": "player_near", "entity": "goal.zone", "within_m": 2.0},
                    {"type": "distance_min", "meters": 10.0},
                ],
            })
            t_gpu = time.monotonic() - t0
            assert win_run["ok"] and win_run["gameplay"]["game_status"] == "won"
            assert any(c.get("type") == "image" for c in win_content), "Expected embedded MCP preview image"
            assert set(win_run["images"]) == {"start", "gems_collected", "gate_opened", "victory"}
            for p in win_run["images"].values():
                check_png(p)
            traj = json.loads(Path(win_run["trajectory"]).read_text(encoding="utf-8"))
            assert len(traj["samples"]) >= 20
            gate_disp = win_run["entities_moved"]["gate.door"]["displacement_m"]
            npc_disp = win_run["entities_moved"]["npc.guard"]["displacement_m"]
            script_ticks = win_run["gameplay"]["variables"]["script_ticks"]
            print(
                f"[5/8] Automated playtest.run(custom) OK: headless={t_headless:.2f}s, "
                f"GPU full win={t_gpu:.2f}s (dist={win_run['distance_m']:.1f}m, gate={gate_disp:.2f}m, npc={npc_disp:.2f}m, script_ticks={script_ticks})"
            )

            # 6. Live interactive playtest.session (start -> pause verify -> step -> interact -> live edit + reset -> stop)
            s_start, s_start_content = client.call("playtest.session", {
                "action": "start",
                "headless": False,
                "width": 640,
                "height": 400,
                "capture": True,
            })
            active_sid = s_start["session_id"]
            assert s_start["gameplay"]["variables"]["gems"] == 0
            assert any(c.get("type") == "image" for c in s_start_content), "Expected live start screenshot in MCP"
            check_png(s_start["screenshot_png"])

            # Verify simulation stays deterministically paused between AI turns
            tick0 = s_start["tick"]
            time.sleep(0.35)
            s_obs, _ = client.call("playtest.session", {"action": "observe", "session_id": active_sid})
            assert s_obs["tick"] == tick0, f"Simulation drifted while idle: {tick0} -> {s_obs['tick']}"

            # Step toward gem.1 with live screenshot
            s_g1, s_g1_content = client.call("playtest.session", {
                "action": "step",
                "session_id": active_sid,
                "move_to": "gem.1",
                "tolerance_m": 0.8,
                "sprint": True,
                "duration_s": 5.0,
                "capture": True,
            })
            assert s_g1["reached_target"] is True
            assert s_g1["changed_vars"]["gems"]["after"] == 1
            assert any(e["event"] == "on_collect" and e["entity"] == "gem.1" for e in s_g1["gameplay"]["new_events"])
            assert any(c.get("type") == "image" for c in s_g1_content)

            # Step toward gem.2, then switch, then interact
            s_g2, _ = client.call("playtest.session", {
                "action": "step",
                "session_id": active_sid,
                "move_to": "gem.2",
                "tolerance_m": 0.8,
                "sprint": True,
                "duration_s": 5.0,
            })
            assert s_g2["gameplay"]["variables"]["gems"] == 2
            assert s_g2["gameplay"]["hud"]["objective"] == "Press E at the gate switch"

            s_sw, _ = client.call("playtest.session", {
                "action": "step",
                "session_id": active_sid,
                "move_to": "switch.gate",
                "tolerance_m": 1.6,
                "sprint": True,
                "duration_s": 5.0,
            })
            assert s_sw["gameplay"]["active_interactable"] == "switch.gate"
            assert s_sw["gameplay"]["hud"]["prompt"] == "Press E to open"

            s_act, _ = client.call("playtest.session", {
                "action": "step",
                "session_id": active_sid,
                "inputs": ["interact"],
                "steps": 6,
            })
            assert s_act["changed_vars"]["gate_open"]["after"] is True
            assert s_act["gameplay"]["movers"]["gate.door"]["state"] == "active"

            # Hot-edit scene and reset session in-place!
            edit_res, _ = client.call("scene.apply", {
                "base_revision": rev,
                "request_id": "p3-live-edit-gems",
                "operations": [{"op": "gameplay_set", "variables": {"gems": 1}}],
            })
            rev = edit_res["revision"]
            t_rst = time.monotonic()
            s_rst, _ = client.call("playtest.session", {"action": "reset", "session_id": active_sid})
            rst_ms = (time.monotonic() - t_rst) * 1000.0
            assert s_rst["tick"] == 0 and s_rst["gameplay"]["variables"]["gems"] == 1

            s_list, _ = client.call("playtest.session", {"action": "list"})
            assert any(s["session_id"] == active_sid for s in s_list["sessions"])
            s_stop, _ = client.call("playtest.session", {"action": "stop", "session_id": active_sid})
            assert s_stop["stopped"] is True
            active_sid = None
            print(f"[6/8] Live playtest.session OK (pause-safe, move_to/interact/HUD/MCP image, hot reset in {rst_ms:.0f}ms)")

            # 7. Export standalone native .app with gameplay runtime + SFX and verify decoupled packaging
            # Restore gems=0 before export
            rev_pre, _ = client.call("scene.revert", {"base_revision": rev, "request_id": "p3-restore-gems0", "to_revision": rev - 1})
            rev = rev_pre["revision"]
            app_path = tdir / "GemGate.app"
            exp, _ = client.call("build.export", {"output": str(app_path)})
            assert pickup_sfx_file in exp["included_dependencies"], f"Gameplay SFX not bundled: {exp['included_dependencies']}"
            mac_dir = app_path / "Contents/MacOS"
            eng_dir = app_path / "Contents/Resources/Engine"
            assert (mac_dir / "Venus").is_file()
            assert (mac_dir / "VenusEngine").is_file()
            assert (app_path / "Contents/Resources/default.metallib").is_file()
            assert not (mac_dir / "VenusRuntime").exists(), "Legacy Godot runtime leaked into exported game!"
            assert not (eng_dir / "Station/creek_profile.json").exists(), "Station profile leaked into exported sandbox game!"
            assert not any(p.suffix in (".gd", ".tscn", ".gdshader") for p in app_path.rglob("*")), "Godot files leaked!"
            assert (eng_dir / "ArtLibrary" / pickup_sfx_file).is_file()

            # Smoke-boot exported native game window via its bundled Venus launcher
            smoke = subprocess.run(
                [str(mac_dir / "Venus"), "--quit-after", "25"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert smoke.returncode == 0, smoke.stdout + smoke.stderr
            exp_line = next((ln for ln in smoke.stdout.splitlines() if ln.startswith("VENUS_GAME_OK ")), None)
            assert exp_line is not None, smoke.stdout + smoke.stderr
            exp_data = json.loads(exp_line[len("VENUS_GAME_OK ") :])
            assert exp_data["vars"]["script_ticks"] >= 2 and "gate.door" in exp_data["movers"], exp_data
            print(f"[7/8] Exported standalone native .app OK (VenusEngine + Metal + JS + SFX bundled, zero Godot)")

            # 8. Full revert parity + embedded Python 3.12 stdlib verification
            rev0, _ = client.call("scene.revert", {"base_revision": rev, "request_id": "p3-revert-0", "to_revision": 0})
            assert rev0["content_sha256"] == base_sha, f"Revert hash mismatch: {rev0['content_sha256']} != {base_sha}"
            assert not (proj_dir / "Scripts/script_pulse.js").exists(), "Reverted script file was not cleaned up"

            if EMBEDDED_PY.is_file():
                p312 = subprocess.run(
                    [str(EMBEDDED_PY), "-I", str(VENUS), "--project", str(proj_dir), "logic.validate"],
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                assert p312.returncode == 0, p312.stdout + p312.stderr
                r312 = json.loads(p312.stdout)
                assert r312["ok"] and r312["result"]["ok"]
            print("[8/8] Full revert SHA-256 parity + embedded Python 3.12 stdlib check OK")

        print("\nALL PHASE 3 CHECKS PASSED!")
    finally:
        if active_sid:
            try:
                client.call("playtest.session", {"action": "stop", "session_id": active_sid})
            except Exception:
                pass
        client.close()


if __name__ == "__main__":
    main()
