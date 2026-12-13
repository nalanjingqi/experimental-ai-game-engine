#!/usr/bin/env python3
"""Build Venus Engine's standalone native Swift 6 + Metal runtime (zero Godot dependencies)."""
import fcntl
import hashlib
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import time

NATIVE = Path(__file__).resolve().parent
BUILD = NATIVE / "build"
SHADERS = NATIVE / "Shaders"
SOURCES = NATIVE / "Sources"
BIN = BUILD / "VenusEngine"
METALLIB = BUILD / "default.metallib"
STAMP = BUILD / "build_hash.json"


def compute_source_hash(root=NATIVE):
    h = hashlib.sha256(Path(__file__).read_bytes())
    for folder, pat in ((root / "Shaders", "*.metal"), (root / "Sources", "*.swift")):
        for p in sorted(folder.rglob(pat)):
            h.update(str(p.relative_to(root)).encode())
            h.update(b"\0")
            h.update(p.read_bytes())
            h.update(b"\0")
    return h.hexdigest()


def build(force=False):
    BUILD.mkdir(parents=True, exist_ok=True)
    with (BUILD / "build.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with tempfile.TemporaryDirectory(dir=BUILD, prefix=".compile-") as folder:
            return _build(Path(folder), force)


def _build(stage, force):
    src_hash = compute_source_hash()
    if not force and BIN.is_file() and METALLIB.is_file() and STAMP.is_file():
        try:
            prev = json.loads(STAMP.read_text(encoding="utf-8"))
            if prev.get("hash") == src_hash:
                return {"rebuilt": False, "binary": str(BIN), "metallib": str(METALLIB), "hash": src_hash}
        except (OSError, ValueError):
            pass

    t0 = time.monotonic()
    # Compile a single snapshot. Edits during swiftc invalidate only the next cache lookup.
    for source in (SHADERS, SOURCES):
        shutil.copytree(source, stage / source.name)
    src_hash = compute_source_hash(stage)
    # 1. Compile all Metal shaders into default.metallib
    metal_files = sorted((stage / "Shaders").rglob("*.metal"))
    if not metal_files:
        raise RuntimeError(f"No .metal shaders found in {SHADERS}")
    air_files = []
    for mf in metal_files:
        air = stage / (mf.stem + ".air")
        subprocess.run(
            ["xcrun", "metal", "-O2", "-c", str(mf), "-o", str(air)],
            check=True,
        )
        air_files.append(str(air))
    subprocess.run(["xcrun", "metallib", *air_files, "-o", str(stage / METALLIB.name)], check=True)
    for af in air_files:
        Path(af).unlink(missing_ok=True)

    # 2. Compile Swift 6 sources into VenusEngine arm64 executable
    swift_files = sorted(str(p) for p in (stage / "Sources").rglob("*.swift"))
    if not swift_files:
        raise RuntimeError(f"No .swift sources found in {SOURCES}")
    cmd = [
        "swiftc", "-j", "5",
        "-O",
        "-swift-version",
        "5",
        "-parse-as-library",
        "-module-name",
        "VenusEngine",
        *swift_files,
        "-o",
        str(stage / BIN.name),
        "-framework",
        "Foundation",
        "-framework",
        "Metal",
        "-framework",
        "MetalKit",
        "-framework",
        "AppKit",
        "-framework",
        "CoreGraphics",
        "-framework",
        "CoreText",
        "-framework",
        "ImageIO",
        "-framework",
        "UniformTypeIdentifiers",
        "-framework",
        "AVFoundation",
        "-framework",
        "JavaScriptCore",
    ]
    subprocess.run(cmd, check=True)
    elapsed = time.monotonic() - t0
    # Keep the last working binary and shaders available if either compiler fails.
    (stage / METALLIB.name).replace(METALLIB)
    (stage / BIN.name).replace(BIN)
    (stage / STAMP.name).write_text(json.dumps({"hash": src_hash, "built_s": round(elapsed, 3)}, indent=2) + "\n", encoding="utf-8")
    (stage / STAMP.name).replace(STAMP)
    return {
        "rebuilt": True,
        "binary": str(BIN),
        "metallib": str(METALLIB),
        "hash": src_hash,
        "elapsed_s": round(elapsed, 3),
        "size_bytes": BIN.stat().st_size,
    }


if __name__ == "__main__":
    force = "--force" in sys.argv
    info = build(force=force)
    print(json.dumps(info, ensure_ascii=False))
