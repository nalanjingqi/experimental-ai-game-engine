"""Content-addressed, immutable project models, separate from the shipped library."""
from .i18n import tr
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from . import workspace
from .glb import MAX_BYTES, inspect_glb
from .state import Fault, locked, valid_vec3

ID = re.compile(r"model\.([0-9a-f]{64})")


def _directory():
    folder = workspace.ROOT / "Models"
    if folder.is_symlink() or folder.resolve() != folder:
        raise Fault("model_path_invalid", tr("Use a real Models folder inside the project"))
    return folder


def _paths(asset):
    match = ID.fullmatch(asset)
    if not match:
        raise Fault("asset_missing", tr("Invalid model ID"), id=asset)
    folder = _directory()
    pair = (folder / (match[1] + ".glb"), folder / (match[1] + ".json"))
    if any(p.is_symlink() for p in pair):
        raise Fault("model_path_invalid", tr("Model files and metadata cannot be symlinks"), id=asset)
    return pair


def _verify(path, asset):
    if not path.is_file():
        raise Fault("model_missing", tr("Model file missing"), id=asset, path=str(path))
    digest = hashlib.sha256()
    if path.stat().st_size <= MAX_BYTES:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
    if "model." + digest.hexdigest() != asset:
        raise Fault("model_checksum", tr("Content differs from model ID. Reimport."), id=asset)


def model_path(asset):
    glb, _ = _paths(asset)
    _verify(glb, asset)
    return glb


def _publish(folder, target, data):
    # Publish using a hard link so even concurrent imports cannot replace a file.
    with tempfile.NamedTemporaryFile(dir=folder) as stage:
        stage.write(data)
        stage.flush()
        os.fsync(stage.fileno())
        os.link(stage.name, target)


def _metadata(asset):
    glb, sidecar = _paths(asset)
    if not sidecar.is_file():
        raise Fault("model_missing", tr("Missing model record"), id=asset)
    try:
        if sidecar.stat().st_size > 65536:
            raise ValueError()
        row = json.loads(sidecar.read_bytes())
        if (row["id"] != asset or row["file"] != "Models/" + glb.name or row["category"] != "model"
                or row["sha256"] != asset[6:] or not isinstance(row["name"], str) or not row["name"].strip() or not isinstance(row.get("tags"), list)
                or not all(isinstance(t, str) for t in row["tags"]) or type(row["bytes"]) is not int
                or type(row["details"]["triangles"]) is not int or row["details"]["triangles"] < 0
                or len(row["details"]["bounds"]) != 2 or not all(valid_vec3(v, -1e7, 1e7) for v in row["details"]["bounds"])):
            raise ValueError()
        return {k: row[k] for k in ("id", "name", "category", "file", "sha256", "tags", "bytes", "details")}
    except (KeyError, TypeError, ValueError, RecursionError) as exc:
        raise Fault("model_metadata_invalid", tr("Damaged model metadata"), id=asset) from exc


def import_model(params, *, register_source=True):
    src = Path(params["path"]).expanduser().resolve()
    if not src.is_file() or src.suffix.lower() != ".glb":
        raise Fault("model_source", tr("Select a local .glb"), path=str(src))
    if src.stat().st_size > MAX_BYTES:
        raise Fault("model_invalid", tr("GLB exceeds 256 MiB"))
    with src.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    details = inspect_glb(data)
    sha = hashlib.sha256(data).hexdigest()
    asset = "model." + sha
    glb, sidecar = _paths(asset)
    name = params.get("name", src.stem[:120]).strip()
    if not 1 <= len(name) <= 120:
        raise Fault("invalid_params", tr("Use 1 to 120 characters for model names"))
    row = {"id": asset, "category": "model", "file": "Models/" + glb.name,
           "sha256": sha, "name": name, "bytes": len(data), "details": details,
           "tags": list(dict.fromkeys(["model", *params.get("tags", [])]))}
    preview = params.get("dry_run", False)
    with locked():
        present = glb.exists()
        if present:
            _verify(glb, asset)
        if sidecar.exists():
            row = _metadata(asset)
        if not preview:
            glb.parent.mkdir(exist_ok=True)
            if not present:
                _publish(glb.parent, glb, data)
            if not sidecar.exists():
                try:
                    _publish(glb.parent, sidecar, (json.dumps(row, indent=2, ensure_ascii=False) + "\n").encode())
                except OSError:
                    if not present:
                        glb.unlink(missing_ok=True)
                    raise
    result = {"asset": asset, "glb": str(glb), "dry_run": preview, "reused": present, **row}
    if not preview and register_source:
        from .model_sources import register
        return register(result, {**params, "name": name}, "glb")
    return result


def get(asset, verify=True):
    from .library import _extract_summary
    row = _metadata(asset)
    glb, _ = _paths(asset)
    if verify:
        _verify(glb, asset)
    row["ready"] = glb.is_file() and glb.stat().st_size == row["bytes"]
    row["summary"] = _extract_summary(row)
    return row


def search(params):
    items, invalid = [], []
    ready = total = 0
    for sidecar in sorted(_directory().glob("*.json")):
        asset = "model." + sidecar.stem
        if not ID.fullmatch(asset):
            continue
        try:
            row = get(asset, verify=False)
        except Fault as exc:
            invalid.append(exc.info)
            continue
        total += 1
        ready += int(row["ready"])
        corpus = " ".join([asset, row["name"], *row["tags"]]).casefold()
        if (params.get("ready_only") and not row["ready"]) or params.get("has_thumbnail"):
            continue
        if any(k.casefold() not in corpus for k in [*params.get("text", "").split(), *params.get("tags", [])]):
            continue
        if any(k in corpus for k in params.get("exclude_text", "").casefold().split()):
            continue
        height = row["summary"]["height_m"]
        if not params.get("min_height_m", 0) <= height <= params.get("max_height_m", float("inf")):
            continue
        if "min_duration_s" in params or "max_duration_s" in params:
            continue
        items.append(row)
    mode = params.get("sort")
    if mode in ("height_asc", "height_desc"):
        items.sort(key=lambda row: row["summary"]["height_m"], reverse=mode == "height_desc")
    else:
        items.sort(key=lambda row: row["name"].casefold())
    start = params.get("offset", 0)
    page = items[start:start+params.get("limit", 32)]
    if page:
        from .model_sources import source_index
        index = source_index()
        for row in page:
            available = index.get(row["id"], [])
            row["source_ids"] = [ref["source_id"] for ref in available]
            if len(available) == 1:
                row.update(available[0])
    return {"library": str(_directory()), "total": len(items), "invalid": invalid,
            "categories": {"model": {"total": total, "ready": ready}},
            "items": page}
