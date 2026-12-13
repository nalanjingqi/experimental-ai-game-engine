"""Manage persistent local native VenusEngine worker daemons for low-latency rendering, physics, and spatial queries."""
from .i18n import tr
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import threading
import tempfile
import time

from . import workspace


def worker_dir():
    base = Path(tempfile.gettempdir()) / f"venus-workers-{os.getuid()}"
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    return base


def enabled():
    return os.environ.get("VENUS_NO_WORKER", "").strip() not in ("1", "true", "yes")


def idle_timeout_s():
    raw = os.environ.get("VENUS_WORKER_IDLE_S", "120")
    try:
        return max(10.0, float(raw))
    except ValueError:
        return 120.0


def worker_key(mode, driver, executable, runtime_sha):
    payload = [mode, driver, str(executable), str(workspace.GAME), str(workspace.LIBRARY), str(workspace.MANIFEST), runtime_sha]
    return hashlib.sha256(json.dumps(payload).encode()).hexdigest()[:20]


def pid_alive(pid):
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
        raise RuntimeError("empty response from worker")
    return json.loads(raw)


def _read_info(info_path):
    try:
        data = json.loads(info_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _cleanup_info(info_path):
    # A stale PID may have been reassigned. Only ask an authenticated
    # daemon to exit. Unreachable daemons have their own idle timeout.
    info = _read_info(info_path)
    if info and info.get("token") and info.get("port"):
        try:
            _send_rpc(info["port"], {"token":info["token"], "cmd":"shutdown"}, timeout_s=0.5)
        except (OSError, ValueError, RuntimeError):
            pass
    info_path.unlink(missing_ok=True)


def _spawn_worker(info_path, log_path, mode, driver, executable, token):
    info_path.unlink(missing_ok=True)
    command = [
        str(executable),
        "--daemon",
        str(info_path),
        token,
        str(idle_timeout_s()),
    ]
    if mode == "headless":
        command.append("--headless")
    log_path.parent.mkdir(parents=True, exist_ok=True)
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
    while time.monotonic() < deadline:
        if info_path.is_file():
            info = _read_info(info_path)
            if info and info.get("port") and pid_alive(info.get("pid")):
                log_text = log_path.read_text(errors="replace") if log_path.is_file() else ""
                if any(s in log_text for s in ("VENUS_WORKER_ERROR", "Fatal error:")):
                    _cleanup_info(info_path)
                    return None
                info["token"] = token
                fd = os.open(str(info_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as out:
                    json.dump(info, out)
                # Long-lived MCP hosts must reap idle child processes. The
                # daemon thread will not keep short CLI invocations alive.
                threading.Thread(target=proc.wait,daemon=True).start()
                return info
        if proc.poll() is not None:
            break
        time.sleep(0.02)
    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass
    info_path.unlink(missing_ok=True)
    return None


def request(mode, driver, executable, runtime_sha, cmd, snapshot_path, content_sha256, output_dir="", params=None, timeout_s=90.0):
    if not enabled():
        return None
    from .state import Fault
    directory = worker_dir()
    key = worker_key(mode, driver, executable, runtime_sha)
    lock_path = directory / f"{key}.lock"
    info_path = directory / f"{key}.json"
    log_path = directory / f"{key}.log"
    with lock_path.open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            for attempt in range(2):
                info = _read_info(info_path)
                if not info or not info.get("token") or not pid_alive(info.get("pid")):
                    token = secrets.token_hex(24)
                    info = _spawn_worker(info_path, log_path, mode, driver, executable, token)
                    if not info:
                        return None
                payload = {
                    "token": info["token"],
                    "cmd": cmd,
                    "snapshot": str(snapshot_path),
                    "content_sha256": content_sha256,
                    "output": str(output_dir),
                    "params": params or {},
                }
                try:
                    reply = _send_rpc(info["port"], payload, timeout_s=timeout_s)
                    if isinstance(reply, dict) and reply.get("ok"):
                        return reply["result"]
                    if isinstance(reply, dict) and reply.get("error") == "model_load_failed":
                        raise Fault("model_load_failed", tr("Project model failed to load"), detail=reply.get("detail"))
                    if isinstance(reply, dict) and reply.get("error") in ("camera_missing", "entity_missing", "invalid_mode", "focus_missing"):
                        return {"_venus_error": reply}
                    _cleanup_info(info_path)
                except (OSError, ValueError, RuntimeError):
                    _cleanup_info(info_path)
                    if attempt == 1:
                        return None
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
    return None


def stop_all():
    directory = worker_dir()
    stopped = 0
    for info_path in directory.glob("*.json"):
        info = _read_info(info_path)
        if info and info.get("port") and info.get("token") and pid_alive(info.get("pid")):
            try:
                _send_rpc(info["port"], {"token": info["token"], "cmd": "shutdown"}, timeout_s=2.0)
                stopped += 1
            except (OSError, ValueError, RuntimeError):
                _cleanup_info(info_path)
                stopped += 1
        info_path.unlink(missing_ok=True)
    return stopped
