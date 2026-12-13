"""Read-only, paginated, AI-enriched queries over the portable art collection."""
from .i18n import tr
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import struct
import subprocess
import tempfile
import uuid
from pathlib import Path

from . import workspace
from .state import Fault

CATEGORIES = ("architecture", "vegetation", "material", "texture", "vfx", "sfx")


def member(path, root=None):
    root = root or workspace.LIBRARY
    if not isinstance(path, str) or not path or Path(path).is_absolute():
        raise Fault("asset_path_invalid", tr("Use a relative art library path"), path=path)
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root):
        raise Fault("asset_path_invalid", tr("Asset outside local library"), path=path)
    return resolved


def sources(root):
    return sorted((root / "catalog").glob("*.jsonl"))


def signature(root):
    inputs = sources(root)
    gallery = root / "catalog/featured.json"
    if gallery.exists():
        inputs.append(gallery)
    values = [(p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in inputs]
    return hashlib.sha256(json.dumps([3, values]).encode()).hexdigest()


def build_index(root, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, suffix=".db")
    os.close(fd)
    try:
        with sqlite3.connect(tmp) as db:
            db.executescript(
                """CREATE TABLE assets(id TEXT PRIMARY KEY, kind TEXT, name TEXT, search TEXT, ready INTEGER, priority INTEGER, payload TEXT);
                CREATE INDEX by_kind ON assets(kind,ready DESC,priority DESC,name,id);
                CREATE INDEX gallery ON assets(ready DESC,priority DESC,name,id);
                CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT);"""
            )
            gallery = root / "catalog/featured.json"
            featured = json.loads(gallery.read_bytes()) if gallery.exists() else {}
            priority = {row["id"]: 20 - i for i, row in enumerate(featured.values())}
            counts = {c: {"total": 0, "ready": 0} for c in CATEGORIES}
            for source in sources(root):
                with source.open(encoding="utf-8") as f:
                    for line in f:
                        if not line.strip():
                            continue
                        row = json.loads(line)
                        if row["category"] not in CATEGORIES:
                            continue
                        projected = (
                            row.get("details", {}).get("projection") != "native shader"
                            and row.get("details", {}).get("preview") != "parameter inspection"
                        )
                        ready = projected and bool(row.get("file")) and member(row["file"], root).is_file()
                        terms = " ".join([row["id"], row["name"], str(row.get("source_path", "")), *row.get("tags", [])]).casefold()
                        counts[row["category"]]["total"] += 1
                        counts[row["category"]]["ready"] += int(ready)
                        db.execute(
                            "INSERT INTO assets VALUES(?,?,?,?,?,?,?)",
                            (
                                row["id"],
                                row["category"],
                                row["name"],
                                terms,
                                int(ready),
                                priority.get(row["id"], 0),
                                json.dumps(row, ensure_ascii=False, separators=(",", ":")),
                            ),
                        )
            db.execute("INSERT INTO metadata VALUES('signature',?)", (signature(root),))
            db.execute("INSERT INTO metadata VALUES('counts',?)", (json.dumps(counts),))
        os.replace(tmp, dest)
    finally:
        Path(tmp).unlink(missing_ok=True)


def connect():
    root = workspace.LIBRARY
    sig = signature(root)
    shipped = root / "library.sqlite3"
    if shipped.is_file():
        db = sqlite3.connect(shipped.as_uri() + "?mode=ro", uri=True)
        if db.execute("SELECT value FROM metadata WHERE key='signature'").fetchone() == (sig,):
            return db
        db.close()
    dest = workspace.ROOT / ".venus" / "indexes" / (sig + ".sqlite3")
    if not dest.is_file():
        dest.parent.mkdir(parents=True, exist_ok=True)
        with (dest.parent / "index.lock").open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not dest.exists():
                build_index(root, dest)
    return sqlite3.connect(dest.as_uri() + "?mode=ro", uri=True)


def _extract_summary(row):
    det = row.get("details", {})
    summary = {}
    bounds = det.get("bounds")
    if isinstance(bounds, list) and len(bounds) == 2:
        lo, hi = bounds
        dims = [round(float(hi[i]) - float(lo[i]), 3) for i in range(3)]
        summary["dimensions_m"] = dims
        summary["height_m"] = dims[1]
    if "triangles" in det:
        summary["triangles"] = det["triangles"]
    if "duration_s" in det:
        summary["duration_s"] = round(float(det["duration_s"]), 3)
        if "loop_enabled" in det:
            summary["loop_enabled"] = bool(det["loop_enabled"])
    if "width" in det and "height" in det:
        summary["resolution_px"] = [det["width"], det["height"]]
    if "channels" in det and isinstance(det["channels"], (list, dict)):
        summary["channels"] = det["channels"]
    if "emitter_count" in det:
        summary["emitter_count"] = det["emitter_count"]
    if "parts" in det and isinstance(det["parts"], dict):
        summary["parts"] = list(det["parts"].keys())
    return summary


def search(params):
    cond = []
    values = []
    if "category" in params:
        cond.append("kind=?")
        values.append(params["category"])
    for term in params.get("text", "").casefold().split():
        cond.append("instr(search,?)>0")
        values.append(term)
    for tag in params.get("tags", []):
        cond.append("instr(search,?)>0")
        values.append(tag.casefold())
    for excl in params.get("exclude_text", "").casefold().split():
        cond.append("instr(search,?)=0")
        values.append(excl)
    if params.get("ready_only"):
        cond.append("ready=1")
    where = " WHERE " + " AND ".join(cond) if cond else ""

    min_h = params.get("min_height_m")
    max_h = params.get("max_height_m")
    min_d = params.get("min_duration_s")
    max_d = params.get("max_duration_s")
    has_thumb = params.get("has_thumbnail")
    include_details = bool(params.get("include_details", False))
    sort_mode = params.get("sort", "relevance")
    limit = params.get("limit", 32)
    offset = params.get("offset", 0)
    need_post = any(v is not None for v in (min_h, max_h, min_d, max_d, has_thumb)) or sort_mode in (
        "height_asc",
        "height_desc",
        "duration_asc",
        "duration_desc",
    )

    order_sql = "ORDER BY name, id" if sort_mode == "name" else "ORDER BY ready DESC, priority DESC, name, id"

    with connect() as db:
        counts = json.loads(db.execute("SELECT value FROM metadata WHERE key='counts'").fetchone()[0])
        if not need_post:
            total = db.execute("SELECT count(*) FROM assets" + where, values).fetchone()[0]
            cursor = db.execute(
                f"SELECT payload, ready FROM assets{where} {order_sql} LIMIT ? OFFSET ?",
                [*values, limit, offset],
            )
            raw_rows = [(json.loads(p), bool(r)) for p, r in cursor]
        else:
            cursor = db.execute(f"SELECT payload, ready FROM assets{where} {order_sql}", values)
            matched = []
            for payload, ready in cursor:
                row = json.loads(payload)
                summary = _extract_summary(row)
                if has_thumb is not None:
                    thumb = row.get("thumbnail")
                    ok_thumb = bool(thumb) and member(thumb).is_file()
                    if ok_thumb != bool(has_thumb):
                        continue
                if min_h is not None or max_h is not None:
                    h = summary.get("height_m")
                    if h is None or (min_h is not None and h < min_h) or (max_h is not None and h > max_h):
                        continue
                if min_d is not None or max_d is not None:
                    d = summary.get("duration_s")
                    if d is None or (min_d is not None and d < min_d) or (max_d is not None and d > max_d):
                        continue
                matched.append((row, bool(ready), summary))
            if sort_mode == "height_asc":
                matched.sort(key=lambda t: (t[2].get("height_m") is None, t[2].get("height_m", 0.0)))
            elif sort_mode == "height_desc":
                matched.sort(key=lambda t: (t[2].get("height_m") is None, -t[2].get("height_m", 0.0)))
            elif sort_mode == "duration_asc":
                matched.sort(key=lambda t: (t[2].get("duration_s") is None, t[2].get("duration_s", 0.0)))
            elif sort_mode == "duration_desc":
                matched.sort(key=lambda t: (t[2].get("duration_s") is None, -t[2].get("duration_s", 0.0)))
            total = len(matched)
            raw_rows = [(r, rd) for r, rd, _ in matched[offset : offset + limit]]

    items = []
    for row, ready in raw_rows:
        entry = {k: row[k] for k in ("id", "name", "category", "file", "source", "thumbnail", "tags") if k in row} | {"ready": ready}
        if include_details:
            entry["summary"] = _extract_summary(row)
        items.append(entry)

    result = {"library": str(workspace.LIBRARY), "categories": counts, "total": total, "items": items}

    if params.get("contact_sheet"):
        thumb_entries = []
        for idx, item in enumerate(items[:12]):
            t = item.get("thumbnail")
            if t:
                p = member(t)
                if p.is_file() and p.suffix.lower() == ".png":
                    thumb_entries.append((idx, item["id"], item["name"], p))
        if thumb_entries:
            from . import frames
            sheet_dir = workspace.ROOT / ".venus" / "catalog_sheets"
            sheet_dir.mkdir(parents=True, exist_ok=True)
            out_png = sheet_dir / f"{uuid.uuid4().hex}.png"
            cols = min(4, max(1, int(params.get("sheet_columns", 3))))
            gw, gh, c, r = frames.stitch_grid_png(
                [x[3] for x in thumb_entries], out_png, cols, border=4, tile_size=(192, 192)
            )
            result["contact_sheet_png"] = str(out_png)
            result["contact_sheet"] = {
                "width": gw,
                "height": gh,
                "columns": c,
                "rows": r,
                "tiles": [{"index": i, "id": aid, "name": nm} for i, (_, aid, nm, _) in enumerate(thumb_entries)],
            }
    return result


def get(asset_id):
    if asset_id.startswith("model."):
        from . import models
        return models.get(asset_id)
    with connect() as db:
        item = db.execute("SELECT payload, ready FROM assets WHERE id=?", (asset_id,)).fetchone()
    if not item:
        raise Fault("asset_missing", tr("Asset missing from library"), id=asset_id, hint=tr("Check the ID with asset.search."))
    row = json.loads(item[0]) | {"ready": bool(item[1])}
    summary = _extract_summary(row)
    if summary:
        row["summary"] = summary
    return row


def binding(asset_id):
    row = get(asset_id)
    if not row["ready"]:
        raise Fault("asset_not_ready", tr("No usable derivative for this source"), id=asset_id)
    fields = ["id", "category", "file", "name"]
    if row["category"] == "model":
        fields.extend(("sha256", "summary"))
    return {k: row[k] for k in fields}


def export_texture(params):
    row = get(params["id"])
    if row["category"] != "texture":
        raise Fault("invalid_asset", tr("Select a texture"))
    dest = Path(params["output"]).expanduser().resolve()
    if dest.suffix.lower() != ".png":
        raise Fault("invalid_output", tr("Use PNG output"))
    if dest.exists():
        raise Fault("output_exists", tr("File already exists"))
    details = row["details"]
    layer = params.get("layer", 0)
    mip = params.get("mip", 0)
    if layer >= details.get("layers", 1) or mip >= details.get("mips", 1):
        raise Fault("invalid_params", tr("Layer or mip out of bounds"))
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as staging:
        png = Path(staging) / "texture.png"
        if mip or layer:
            raise Fault("unsupported_layer", "Choose the base layer and mip level for standard images.")
        source = member(row["file"])
        if source.suffix.lower() == ".png":
            shutil.copyfile(source, png)
        else:
            proc = subprocess.run(["/usr/bin/sips", "-s", "format", "png", str(source), "--out", str(png)],
                                  capture_output=True, text=True)
            if proc.returncode:
                raise Fault("decode_failed", "Could not convert texture to PNG", detail=proc.stderr[-800:])
        with png.open("rb") as f:
            width, height = struct.unpack(">II", f.read(24)[16:24])
        os.link(png, dest)
    return {"id": row["id"], "output": str(dest), "width": width, "height": height, "layer": layer, "mip": mip}
