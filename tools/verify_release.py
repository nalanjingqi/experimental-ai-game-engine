#!/usr/bin/env python3
"""One-command macOS regression suite with isolated workers, fixtures and build artifacts."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VENUS = ROOT / "venus"
SUITES = ("ai_core", "authoring", "gameplay", "physics", "deep_water",
          "actions", "transactions", "model_render", "step_collision", "blender", "studio",
          "proposals", "model_history", "navigation", "spatial")
ROUTES = ("bridge_to_beacon", "wade_and_drift", "raft_passage", "sail_passage", "tack_to_berth",
          "surface_braking", "crate_push", "freight_carry", "freight_voyage", "freight_balance", "freight_gust")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    if not __debug__:
        raise RuntimeError("Enable Python assertions without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New test report folder")
    parser.add_argument("--app", type=Path, help="Also verify standalone Studio")
    parser.add_argument("--app-version", choices=["2.1.0", "2.2.0", "2.3.0", "2.4.0", "2.5.0", "3.0.0"], default="3.0.0")
    parser.add_argument("--await-app-seconds",type=int,default=0,
                        help="Wait for matching packaged modules before checking signature and export")
    opts = parser.parse_args()
    if opts.await_app_seconds<0 or (opts.await_app_seconds and not opts.app):
        parser.error("Use nonnegative --await-app-seconds with --app")
    out = opts.output.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    report = {"ok":False,"tests":{}}
    tests = report["tests"]
    with tempfile.TemporaryDirectory(prefix="venus-release-") as tmp:
        env = {k:v for k,v in os.environ.items() if not k.startswith("VENUS_") and k != "PYTHONOPTIMIZE"}
        env.update(TMPDIR=tmp, VENUS_LANG="en", VENUS_SETTINGS_DIR=tmp + "/settings", VENUS_ACTION_SHOTS=tmp + "/actions",
                   PYTHONDONTWRITEBYTECODE="1")

        def run(name, command, timeout=180, validator=None, stdin=None):
            t0 = time.monotonic()
            record = tests[name] = {"ok":False}
            try:
                proc = subprocess.run(command, input=stdin, env=env, cwd=ROOT, timeout=timeout,
                                      capture_output=True, text=True)
                data = proc.stdout
                (out / (name + ".log")).write_text(data + "\n" + proc.stderr, encoding="utf8")
                if proc.returncode:
                    raise RuntimeError("exit " + str(proc.returncode))
                if validator:
                    record.update(validator(data) or {})
                record["ok"] = True
            except (OSError, ValueError, RuntimeError, KeyError, AssertionError, subprocess.TimeoutExpired, zipfile.BadZipFile) as exc:
                record["error"] = str(exc) or "validation failed"
            record["seconds"] = round(time.monotonic()-t0, 3)
            print("PASS" if record["ok"] else "FAIL", name, record["seconds"], flush=True)
            (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n")

        def compiled(data):
            build = json.loads(data)
            return {"source_sha256":build["hash"], "binary_sha256":sha(Path(build["binary"])),
                    "metal_sha256":sha(Path(build["metallib"]))}

        def route_ok(data):
            result = json.loads(data)["result"]
            assert result["ok"] and result["route"] == route
            return {"route": result["route"], "scene_sha256":result["content_sha256"]}

        def tool_ok(data, version="3.0.0"):
            result = json.loads(data)["result"]
            assert result["version"] == version and len(result["tools"]) >= (39 if version in ("2.2.0","2.3.0","2.4.0","2.5.0","3.0.0") else 32)
            if version in ("2.2.0","2.3.0","2.4.0","2.5.0","3.0.0"):
                names = {entry["name"] for entry in result["tools"]} if isinstance(result["tools"],list) and isinstance(result["tools"][0],dict) else set(result["tools"])
                assert {"scene.propose","scene.proposals","scene.accept","scene.reject","model.source","model.sources","model.reimport"} <= names
                if version in ("2.4.0","2.5.0","3.0.0"):
                    assert {"adventure.plan","adventure.create","adventure.route","adventure.verify","world.layers","model.snap"} <= names
                if version in ("2.5.0","3.0.0"):
                    assert {"camera.clearance","story.plan","story.create","story.inspect","story.route","story.verify","story.revise"} <= names
            if version=="3.0.0":
                assert {"atlas."+k for k in ("plan","create","inspect","route","verify","revise")} <= names
            return {"version":result["version"],"tools":len(result["tools"]), "scene_sha256":result["content_sha256"]}

        def exported_zip(data):
            receipt = json.loads(data)["result"]
            path = Path(receipt["archive"])
            assert path.samefile(game_zip), "Game archive path mismatch"
            assert sha(path) == receipt["archive_sha256"], "Game archive hash mismatch"
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
                assert any(n.endswith("Contents/MacOS/VenusEngine") for n in names)
                assert not any(n.endswith(".blend") or "/Models/Blender/" in n for n in names)
                if opts.app_version in ("2.4.0","2.5.0","3.0.0"):
                    entry=archive.getinfo("Test Game.app/Contents/MacOS/VenusEngine")
                    assert (entry.external_attr >> 16) & 0o111
                    assert all(name.startswith("Test Game.app/") for name in names)
                if opts.app_version == "3.0.0":
                    license_file = "Contents/Resources/Engine/LICENSE"
                    notice = (ROOT / "LICENSE").read_bytes()
                    assert notice.strip(), "Empty engine license"
                    assert (app / license_file).is_file(), "Missing editor license"
                    assert (app / license_file).read_bytes() == notice, "Editor license mismatch"
                    assert archive.read("Test Game.app/" + license_file) == notice, "Game license mismatch"
                assert archive.testzip() is None
            return {"sha256": receipt["archive_sha256"], "bytes": receipt["archive_bytes"]}

        def mcp_ok(data):
            reply = [json.loads(line) for line in data.splitlines()]
            assert len(reply) == 3
            assert reply[1]["result"]["structuredContent"]["ok"] is False
            result = reply[2]["result"]
            assert not result["isError"] and result["structuredContent"]["result"]["dry_run"]
            assert any(row["type"] == "image" for row in result["content"])
            return {"inline_preview":True, "recovered_after_invalid_step":True}

        run("native", [sys.executable,ROOT / "native/build_native.py"],validator=compiled)
        run("CLI", [VENUS,"project.describe"],validator=tool_ok)
        for name in SUITES:
            flags = ["--models","--output",out / "Studio"] if name == "studio" else []
            run(name, [sys.executable, ROOT / "tests" / (name + ".py"), *flags],timeout=420)
        for route in ROUTES:
            run("station-" + route, [VENUS,"playtest.run",json.dumps({"route":route,"output":tmp+"/"+route})],
                validator=route_ok)
        project = Path(tmp) / "mcp"
        run("new", [VENUS,"project.create",json.dumps({"name":"MCP","directory":str(project)})])
        args = {"request_id":"preview","base_revision":0,"dry_run":True,
                "preview":{"target":"test","width":240,"height":160},
                "steps":[{"op":"scene.apply","operations":[{"op":"add_primitive","shape":"box","id":"test","at_xz":[0,0]}]}]}
        rpc = [{"method":"initialize","params":{"protocolVersion":"2025-11-25"}}]
        for body in (dict(args, steps=[{"op":"bad"}]), args):
            rpc.append({"method":"tools/call","params":{"name":"scene.transaction","arguments":body}})
        lines = "".join(json.dumps(dict(item, jsonrpc="2.0", id=i+1))+"\n" for i,item in enumerate(rpc))
        run("MCP", [VENUS,"--project",project,"mcp"],stdin=lines,validator=mcp_ok)
        if opts.app:
            app = opts.app.expanduser().resolve()
            exe = app / "Contents/MacOS/Venus"
            if opts.await_app_seconds:
                start_wait=time.monotonic()
                sources={p.name:sha(p) for p in (ROOT/"engine").glob("*.py")}
                installed=app / "Contents/Resources/Engine/engine"
                while True:
                    try:
                        same=exe.is_file() and all(sha(installed/key)==digest for key,digest in sources.items())
                    except OSError:
                        same=False
                    if same or time.monotonic()-start_wait>=opts.await_app_seconds:break
                    time.sleep(2)
                report["matching_app"]=dict(ok=same,modules=len(sources),wait_seconds=round(time.monotonic()-start_wait,2))
                print("MATCH" if same else "MISMATCH",app,flush=True)

            run("app-signature", ["/usr/bin/codesign","--verify","--deep","--strict",app],timeout=600)
            run("app-CLI", [exe,"--cli","project.describe"],validator=lambda data:tool_ok(data, opts.app_version))
            run("app-MCP", [exe,"--cli","--project",project,"mcp"],stdin=lines,validator=mcp_ok)
            run("app-model", [exe,"--cli","--project",project,"model.generate",
                             json.dumps({"name":"test","parts":[{"shape":"box","size_m":[2,3,4]}]})])
            game_zip = Path(tmp) / "Test Game.zip"
            run("app-zip", [exe,"--cli","--project",project,"build.export",json.dumps({"output":str(game_zip)})],
                validator=exported_zip)
            run("zip-extract", ["/usr/bin/ditto","-x","-k",game_zip,Path(tmp)/"unpacked"])
            run("zip-signature", ["/usr/bin/codesign","--verify","--deep","--strict",Path(tmp)/"unpacked/Test Game.app"])
        run("stop", [VENUS,"worker.stop"])
    report.update(ok=all(t["ok"] for t in tests.values()) and report.get("matching_app",{}).get("ok",True), passed=sum(t["ok"] for t in tests.values()),
                  total=len(tests), seconds=round(time.monotonic()-started, 2))
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n")
    print(str(out / "report.json"))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
