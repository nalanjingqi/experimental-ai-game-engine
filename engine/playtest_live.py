"""Manage persistent live interactive native VenusEngine playtest sessions for AI agents."""
from .i18n import tr
import json
import os
from pathlib import Path
import secrets
import shutil
import re
import socket
import subprocess
import sys
import tempfile
import time
import uuid

from . import frames, state, workspace
from .state import Fault


def session_dir():
    base = Path(tempfile.gettempdir()) / f"venus-sessions-{os.getuid()}"
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    return base


def _pid_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _send_rpc(port, request, timeout_s=60.0):
    data = (json.dumps(request, ensure_ascii=False) + "\n").encode("utf-8")
    with socket.create_connection(("127.0.0.1", int(port)), timeout=min(5.0, timeout_s)) as sock:
        sock.settimeout(timeout_s)
        sock.sendall(data)
        chunks = []
        while True:
            part = sock.recv(65536)
            if not part:
                break
            chunks.append(part)
            if b"\n" in part:
                break
    raw = b"".join(chunks).split(b"\n", 1)[0].decode("utf-8", errors="replace").strip()
    if not raw:
        raise RuntimeError("empty response from playtest session")
    return json.loads(raw)


def _record_path(sid):
    if not isinstance(sid, str) or not re.fullmatch(r"pt_[0-9a-f]{12}", sid):
        raise Fault("invalid_session_id", tr("Invalid playtest session ID"), session_id=sid)
    return session_dir() / f"{sid}.json"


def _read_record(sid):
    path = _record_path(sid)
    if not path.is_file():
        raise Fault("session_missing", tr("Playtest missing, expired or ended"), session_id=sid)
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise Fault("session_missing", tr("Cannot read playtest state"), session_id=sid) from err
    folder = session_dir() / sid
    if (not isinstance(rec, dict) or rec.get("session_id") != sid or folder.is_symlink()
            or rec.get("dir") != str(folder) or rec.get("snapshot") != str(folder / "snapshot.json")):
        raise Fault("session_invalid", tr("Mismatched playtest record"), session_id=sid)
    if not _pid_alive(rec.get("pid")):
        _cleanup_record(sid, rec)
        raise Fault("session_ended", tr("Playtest process exited"), session_id=sid)
    return rec


def _write_record(sid, rec):
    path = _record_path(sid)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(rec, out, ensure_ascii=False)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _cleanup_record(sid, rec=None):
    path = _record_path(sid)
    if rec is None and path.is_file():
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rec = None
    if rec and rec.get("token") and rec.get("port"):
        try:
            _send_rpc(rec["port"], {"token":rec["token"], "cmd":"shutdown"}, timeout_s=0.5)
        except (OSError, ValueError, RuntimeError):
            pass
    path.unlink(missing_ok=True)


def _start(params):
    doc = state.load()
    chash = state.content_hash(doc)
    sid = "pt_" + uuid.uuid4().hex[:12]
    sdir = session_dir() / sid
    sdir.mkdir(mode=0o700, parents=True, exist_ok=True)
    snap_path = sdir / "snapshot.json"
    snap_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    info_path = sdir / "ready.json"
    log_path = sdir / "session.log"
    token = secrets.token_hex(24)

    headless = bool(params.get("headless", True))
    width = int(params.get("width", 960))
    height = int(params.get("height", 600))
    idle_s = float(params.get("idle_timeout_s", 180.0))
    req_driver = params.get("rendering_driver")
    driver = "headless" if headless else (req_driver or ("metal" if sys.platform == "darwin" else "vulkan"))

    command = [
        frames.native_binary(),
        "--playtest-session",
        str(info_path),
        token,
        str(snap_path),
        str(idle_s),
        str(width),
        str(height),
    ]
    if headless:
        command.append("--headless")
    with log_path.open("wb") as logf:
        proc = subprocess.Popen(
            command,
            cwd=workspace.HOME,
            env=workspace.runtime_env(),
            stdin=subprocess.DEVNULL,
            stdout=logf,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    deadline = time.monotonic() + 20.0
    info = None
    while time.monotonic() < deadline:
        if info_path.is_file():
            try:
                cand = json.loads(info_path.read_text(encoding="utf-8"))
                if cand.get("port") and _pid_alive(cand.get("pid")):
                    info = cand
                    break
            except (OSError, ValueError):
                pass
        if proc.poll() is not None:
            break
        time.sleep(0.02)

    log_text = log_path.read_text(errors="replace") if log_path.is_file() else ""
    if not info or any(tag in log_text for tag in ("VENUS_SESSION_ERROR", "Fatal error:")):
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        shutil.rmtree(sdir, ignore_errors=True)
        raise Fault("session_start_failed", tr("Could not start playtest"), log=log_text[-2000:])

    rec = {
        "session_id": sid,
        "pid": int(info["pid"]),
        "port": int(info["port"]),
        "token": token,
        "mode": info.get("mode", "headless" if headless else "gpu"),
        "driver": info.get("driver", driver),
        "project": str(workspace.MANIFEST),
        "scene": doc["id"],
        "revision": doc["revision"],
        "content_sha256": chash,
        "dir": str(sdir),
        "snapshot": str(snap_path),
        "last_event_index": 0,
        "shot_count": 0,
    }
    _write_record(sid, rec)

    want_capture = bool(params.get("capture", not headless)) and not headless
    obs_params = {"since_event": 0, "capture": want_capture, "camera": params.get("camera", "follow")}
    if "view" in params:
        obs_params["view"] = params["view"]
    if want_capture:
        rec["shot_count"] += 1
        obs_params["output_png"] = str(sdir / f"shot_{rec['shot_count']:03d}.png")
    reply = _send_rpc(rec["port"], {"token": token, "cmd": "observe", "params": obs_params}, timeout_s=30.0)
    if not reply.get("ok"):
        _cleanup_record(sid, rec)
        raise Fault("session_observe_failed", tr("Initial observation failed"), detail=reply)
    obs = reply["result"]
    gp = obs.get("gameplay") or {}
    rec["last_event_index"] = int(gp.get("events_total", 0))
    _write_record(sid, rec)
    return {
        "session_id": sid,
        "scene": doc["id"],
        "revision": doc["revision"],
        "content_sha256": chash,
        **obs,
    }


def _observe(params):
    sid = params.get("session_id", "")
    rec = _read_record(sid)
    since = int(params.get("since_event", rec.get("last_event_index", 0)))
    want_capture = bool(params.get("capture", False))
    rpc_params = {"since_event": since, "capture": want_capture, "camera": params.get("camera", "follow")}
    if "view" in params:
        rpc_params["view"] = params["view"]
    if "width" in params:
        rpc_params["width"] = int(params["width"])
    if "height" in params:
        rpc_params["height"] = int(params["height"])
    if want_capture:
        rec["shot_count"] = int(rec.get("shot_count", 0)) + 1
        out_png = params.get("output_png") or str(Path(rec["dir"]) / f"shot_{rec['shot_count']:03d}.png")
        rpc_params["output_png"] = str(Path(out_png).expanduser().resolve())
    try:
        reply = _send_rpc(rec["port"], {"token": rec["token"], "cmd": "observe", "params": rpc_params}, timeout_s=30.0)
    except (OSError, ValueError, RuntimeError) as err:
        _cleanup_record(sid, rec)
        raise Fault("session_disconnected", tr("Playtest connection lost"), session_id=sid, reason=str(err)) from err
    if not reply.get("ok"):
        raise Fault("session_error", tr("Observation failed"), session_id=sid, detail=reply)
    obs = reply["result"]
    gp = obs.get("gameplay") or {}
    if "events_total" in gp:
        rec["last_event_index"] = int(gp["events_total"])
    _write_record(sid, rec)
    return {"session_id": sid, **obs}


def _step(params):
    if "navigation" in params or "max_replans" in params:
        target = params.get("move_to")
        if not ((isinstance(target, str) and target) or (isinstance(target, list) and len(target)==2
                and all(state.finite_number(n) and abs(n) <= 10000 for n in target))):
            raise Fault("invalid_params", tr("Provide entity ID or 2D navigation target"))
    sid = params.get("session_id", "")
    rec = _read_record(sid)
    since = int(params.get("since_event", rec.get("last_event_index", 0)))
    want_capture = bool(params.get("capture", False))
    rpc_params = {
        "since_event": since,
        "capture": want_capture,
        "camera": params.get("camera", "follow"),
    }
    for k in ("steps", "duration_s", "inputs", "move_to", "tolerance_m", "sprint", "auto_jump", "navigation", "max_replans", "look_yaw_deg", "view", "width", "height"):
        if k in params:
            rpc_params[k] = params[k]
    if want_capture:
        rec["shot_count"] = int(rec.get("shot_count", 0)) + 1
        out_png = params.get("output_png") or str(Path(rec["dir"]) / f"shot_{rec['shot_count']:03d}.png")
        rpc_params["output_png"] = str(Path(out_png).expanduser().resolve())
    try:
        reply = _send_rpc(rec["port"], {"token": rec["token"], "cmd": "step", "params": rpc_params}, timeout_s=60.0)
    except (OSError, ValueError, RuntimeError) as err:
        _cleanup_record(sid, rec)
        raise Fault("session_disconnected", tr("Playtest connection lost"), session_id=sid, reason=str(err)) from err
    if not reply.get("ok"):
        raise Fault("session_error", tr("Playtest step failed"), session_id=sid, detail=reply)
    obs = reply["result"]
    gp = obs.get("gameplay") or {}
    if "events_total" in gp:
        rec["last_event_index"] = int(gp["events_total"])
    _write_record(sid, rec)
    return {"session_id": sid, **obs}


def _reset(params):
    sid = params.get("session_id", "")
    rec = _read_record(sid)
    if rec.get("project") != str(workspace.MANIFEST):
        raise Fault("session_project_mismatch", tr("Reset within the original project"), project=rec.get("project"))
    doc = state.load()
    chash = state.content_hash(doc)
    snap_path = Path(rec["snapshot"])
    snap_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    want_capture = bool(params.get("capture", False))
    rpc_params = {"snapshot": str(snap_path), "capture": want_capture, "camera": params.get("camera", "follow")}
    if "view" in params:
        rpc_params["view"] = params["view"]
    if want_capture:
        rec["shot_count"] = int(rec.get("shot_count", 0)) + 1
        out_png = params.get("output_png") or str(Path(rec["dir"]) / f"shot_{rec['shot_count']:03d}.png")
        rpc_params["output_png"] = str(Path(out_png).expanduser().resolve())
    try:
        reply = _send_rpc(rec["port"], {"token": rec["token"], "cmd": "reset", "params": rpc_params}, timeout_s=45.0)
    except (OSError, ValueError, RuntimeError) as err:
        _cleanup_record(sid, rec)
        raise Fault("session_disconnected", tr("Connection lost during reset"), session_id=sid, reason=str(err)) from err
    if not reply.get("ok"):
        raise Fault("session_error", tr("Playtest reset failed"), session_id=sid, detail=reply)
    obs = reply["result"]
    gp = obs.get("gameplay") or {}
    rec["scene"] = doc["id"]
    rec["revision"] = doc["revision"]
    rec["content_sha256"] = chash
    rec["last_event_index"] = int(gp.get("events_total", 0))
    _write_record(sid, rec)
    return {"session_id": sid, "scene": doc["id"], "revision": doc["revision"], "content_sha256": chash, **obs}


def _stop(params):
    sid = params.get("session_id", "")
    path = _record_path(sid)
    if not path.is_file():
        return {"session_id": sid, "stopped": False, "reason": "not_found"}
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rec = None
    if rec and _pid_alive(rec.get("pid")):
        try:
            _send_rpc(rec["port"], {"token": rec["token"], "cmd": "shutdown"}, timeout_s=3.0)
        except (OSError, ValueError, RuntimeError):
            _cleanup_record(sid, rec)
    path.unlink(missing_ok=True)
    shutil.rmtree(session_dir() / sid, ignore_errors=True)
    return {"session_id": sid, "stopped": True}


def _list():
    items = []
    for path in sorted(session_dir().glob("*.json")):
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            path.unlink(missing_ok=True)
            continue
        if _pid_alive(rec.get("pid")):
            items.append({
                "session_id": rec["session_id"],
                "scene": rec.get("scene"),
                "revision": rec.get("revision"),
                "project": rec.get("project"),
                "mode": rec.get("mode"),
                "driver": rec.get("driver"),
                "pid": rec.get("pid"),
            })
        else:
            path.unlink(missing_ok=True)
            if re.fullmatch(r"pt_[0-9a-f]{12}", path.stem):
                shutil.rmtree(session_dir() / path.stem, ignore_errors=True)
    return {"sessions": items, "count": len(items)}


def stop_all():
    stopped = 0
    for path in list(session_dir().glob("*.json")):
        sid = path.stem
        if not re.fullmatch(r"pt_[0-9a-f]{12}", sid):
            continue
        res = _stop({"session_id": sid})
        if res.get("stopped"):
            stopped += 1
    return stopped


def session(params):
    action = params["action"]
    if action == "start":
        return _start(params)
    if action == "observe":
        return _observe(params)
    if action == "step":
        return _step(params)
    if action == "reset":
        return _reset(params)
    if action == "stop":
        return _stop(params)
    if action == "list":
        return _list()
    raise Fault("invalid_params", tr("Unknown playtest action"), action=action)
