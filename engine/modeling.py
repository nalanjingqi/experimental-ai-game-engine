"""Project-local, non-destructive static model authoring and Blender interchange."""
from .i18n import tr
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid

from . import workspace, model_sources
from .glb import MAX_BYTES, inspect_glb
from .state import Fault, valid_color, valid_entity_id


def _obj(fields, required=()):
    return {"type": "object", "properties": fields, "required": list(required), "additionalProperties": False}


def _array(item, minimum, maximum):
    return {"type": "array", "items": item, "minItems": minimum, "maxItems": maximum}


def _real(low, high):
    return {"type": "number", "minimum": low, "maximum": high}


def _enum(*choices):
    return {"type": "string", "enum": list(choices)}


_TEXT = {"type": "string", "minLength": 1, "maxLength": 4096}
_NAME = {"type": "string", "minLength": 1, "maxLength": 80}
_UNIT = _real(0, 1)
_LENGTH = _real(0.001, 500)
_VEC = _array(_real(-10000, 10000), 3, 3)
_SOURCE = {**model_sources.PROVENANCE, "project": _TEXT, "name": _NAME, "dry_run": {"type": "boolean"}}
_MATERIAL = _obj({
    "base_color": _NAME, "metallic": _UNIT, "roughness": _UNIT,
    "emission_color": _NAME, "emission_energy": _real(0, 16),
})
_SHAPES = {
    "box": ("size_m",), "cylinder": ("radius_m", "height_m"),
    "cone": ("radius_m", "height_m"), "sphere": ("radius_m",),
    "torus": ("radius_m", "tube_m"), "arch": ("inner_radius_m", "radius_m", "depth_m"),
    "lathe": ("profile_m",), "tube": ("points_m", "radius_m"),
}
_PART = _obj({
    "shape": _enum(*_SHAPES), "id": _NAME, "material": _MATERIAL,
    "at_xyz": _VEC, "rotation_deg": _array(_real(-3600, 3600), 3, 3),
    "size_m": _array(_LENGTH, 3, 3), "height_m": _LENGTH, "radius_m": _LENGTH,
    "inner_radius_m": _LENGTH, "top_radius_m": _real(0, 500), "depth_m": _LENGTH,
    "tube_m": _LENGTH, "points_m": _array(_VEC, 2, 64),
    "profile_m": _array(_array(_real(-500, 500), 2, 2), 2, 64),
    "segments": {"type": "integer", "minimum": 3, "maximum": 128},
    "smooth": {"type": "boolean"}, "bevel_m": _LENGTH,
    "bevel_segments": {"type": "integer", "minimum": 1, "maximum": 8},
    "array": _obj({
        "count": {"type": "integer", "minimum": 2, "maximum": 128},
        "step_m": _VEC,
    }, ("count", "step_m")),
    "boolean": _array(_obj({
        "operation": _enum("difference", "union", "intersect"), "target": _NAME,
    }, ("operation", "target")), 1, 8),
}, ("shape",))

TOOLS = {
    "model.generate": (
        tr("Generate a static Y-up model in meters. Use size_m for box, radius_m and height_m for cylinders and cones, radius_m for sphere, tube_m for torus, inner_radius_m, radius_m and depth_m for arch, rising radius-height pairs in profile_m for lathe, points_m and radius_m for tube. Supports materials, bevels, arrays and booleans. Returns asset, glb, blend and recipe. Set dry_run to validate."),
        _obj({**_SOURCE, "parts": _array(_PART, 1, 128)}, ("name", "parts")),
    ),
    "blender.export": (
        tr("Convert a self-contained GLB path or project asset into an editable .blend copy."),
        _obj({**_SOURCE, "path": _TEXT, "asset": _NAME}),
    ),
    "blender.import": (
        tr("Open a trusted .blend offline with automatic scripts disabled. Bake visible geometry at the current frame as a static GLB. The source stays intact."),
        _obj({**_SOURCE, "path": _TEXT}, ("path",)),
    ),
    "blender.status": (
        tr("Check local Blender bridge and modeling budgets."),
        _obj({"project": _TEXT}),
    ),
}

_MAX_TRIANGLES = 500_000
_MAX_OBJECTS = 2048
_MAX_EXPANDED = 1024
_TIMEOUT = 150


def _blender():
    override = os.environ.get("VENUS_BLENDER")
    paths = [override] if override else [
        "/Applications/Blender.app/Contents/MacOS/Blender",
        "~/Applications/Blender.app/Contents/MacOS/Blender",
        shutil.which("blender"),
    ]
    for value in paths:
        if value:
            path = Path(value).expanduser()
            if path.is_file() and os.access(path, os.X_OK):
                return str(path.resolve())
    return None


def _status(executable):
    version = None
    if executable:
        try:
            proc = subprocess.run([executable, "--version"], stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=10)
            if proc.returncode == 0 and proc.stdout.startswith(b"Blender "):
                version = proc.stdout.splitlines()[0].decode("utf-8", "replace")
        except (OSError, subprocess.TimeoutExpired):
            pass
    return {
        "available": bool(version), "executable": executable, "version": version,
        "shapes": list(_SHAPES), "model_directory": str(workspace.ROOT / "Models" / "Blender"),
        "limits": {"parts": 128, "expanded_parts": _MAX_EXPANDED, "objects": _MAX_OBJECTS,
                   "triangles": _MAX_TRIANGLES, "input_bytes": MAX_BYTES, "timeout_s": _TIMEOUT},
    }


def _invalid(field, message, **details):
    raise Fault("invalid_params", message, field="params." + field, **details)


def _check_recipe(parts):
    ids = {}
    cutters = set()
    expanded, estimated = 0, 0
    dimensions = set().union(*_SHAPES.values(), ("top_radius_m",))
    for i, part in enumerate(parts):
        key = f"parts[{i}]"
        shape = part["shape"]
        pid = part.get("id", f"part.{i + 1}")
        if not valid_entity_id(pid) or pid in ids:
            _invalid(key + ".id", tr("Use unique part IDs starting with a letter. Letters, digits, _, . and - allowed."), id=pid)
        ids[pid] = part
        required = set(_SHAPES[shape])
        missing = required - part.keys()
        extras = (dimensions & part.keys()) - required
        if shape == "cone":
            extras.discard("top_radius_m")
        if shape == "box" and "segments" in part:
            extras.add("segments")
        if "bevel_segments" in part and "bevel_m" not in part:
            extras.add("bevel_segments")
        if shape == "tube" and ("bevel_m" in part or "boolean" in part):
            _invalid(key, tr("Editable tubes do not support extra bevels or booleans"))
        if missing or extras:
            _invalid(key, tr("Parameters do not match shape"), missing=sorted(missing), unexpected=sorted(extras))
        for field in ("base_color", "emission_color"):
            mat = part.get("material", {})
            if field in mat and not valid_color(mat[field]):
                _invalid(f"{key}.material.{field}", tr("Use sRGB #RRGGBB"))
        if shape == "arch" and part["inner_radius_m"] >= part["radius_m"]:
            _invalid(key + ".inner_radius_m", tr("Inner radius must be smaller than outer"))
        if shape == "torus" and part["tube_m"] >= part["radius_m"]:
            _invalid(key + ".tube_m", tr("Tube radius must be smaller than major radius"))
        if shape == "lathe":
            profile = part["profile_m"]
            if any(r <= 0 for r, _ in profile) or any(b[1] <= a[1] for a, b in zip(profile, profile[1:])):
                _invalid(key + ".profile_m", tr("Use positive lathe radii and strictly rising heights"))
        if shape == "tube":
            points = part["points_m"]
            if any(math.dist(a, b) < .001 for a, b in zip(points, points[1:])):
                _invalid(key + ".points_m", tr("Separate curve points by at least 1 mm"))
        if "bevel_m" in part:
            dims = part.get("size_m", []) + [part[k] for k in ("depth_m", "height_m") if k in part]
            if "radius_m" in part:
                dims.append(2 * part["radius_m"])
            if shape == "arch":
                dims.append(part["radius_m"] - part["inner_radius_m"])
            if shape == "torus":
                dims.append(2 * part["tube_m"])
            if shape == "lathe":
                dims.append(part["profile_m"][-1][1] - part["profile_m"][0][1])
            if part["bevel_m"] * 2 >= min(dims):
                _invalid(key + ".bevel_m", tr("Bevel width must be below half the smallest dimension"))
        copies = part.get("array", {}).get("count", 1)
        if copies > 1 and math.hypot(*part["array"]["step_m"]) < .001:
            _invalid(key + ".array.step_m", tr("Array spacing must be at least 1 mm"))
        expanded += copies
        segments = part.get("segments", 32)
        costs = {
            "box": 12, "cylinder": 4 * segments, "cone": 4 * segments,
            "arch": 8 * segments + 4, "sphere": segments ** 2,
            "torus": 2 * segments * max(6, segments // 3),
            "lathe": 2 * segments * len(part.get("profile_m", [])),
            "tube": 2 * (segments + 4) * (6 * len(part.get("points_m", [])) + 1),
        }
        estimated += costs[shape] * copies
    if expanded > _MAX_EXPANDED or estimated > _MAX_TRIANGLES:
        _invalid("parts", tr("Array or base mesh exceeds modeling budget"), expanded_parts=expanded,
                 estimated_triangles=estimated, max_parts=_MAX_EXPANDED, max_triangles=_MAX_TRIANGLES)
    for i, part in enumerate(parts):
        for j, modifier in enumerate(part.get("boolean", [])):
            target = modifier["target"]
            cutter = ids.get(target)
            if not cutter or cutter is part or "boolean" in cutter or cutter["shape"] == "tube":
                _invalid(f"parts[{i}].boolean[{j}].target", tr("Boolean needs a different solid without boolean modifiers"), target=target)
            cutters.add(target)
    return {"parts": len(parts), "expanded_parts": expanded, "cutters": sorted(cutters),
            "estimated_base_triangles": estimated}


def _read_glb(path):
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    details = inspect_glb(data)
    if details["triangles"] > _MAX_TRIANGLES or details["instances"] > _MAX_OBJECTS:
        _invalid("path", tr("Scene exceeds Blender face or instance budget"), triangles=details["triangles"],
                 instances=details["instances"])
    return data


def _source(name, params):
    if name == "model.generate":
        return None
    if bool(params.get("path")) == bool(params.get("asset")):
        _invalid("path", tr("Specify path or asset"))
    if "asset" in params:
        from .models import model_path
        source = model_path(params["asset"])
    else:
        try:
            source = Path(params["path"]).expanduser().resolve()
        except (ValueError, RuntimeError) as err:
            _invalid("path", tr("Invalid file path"), detail=str(err))
    suffix = ".blend" if name == "blender.import" else ".glb"
    if source.suffix.lower() != suffix or not source.is_file():
        _invalid("path", tr("Expected an existing {0} file", f"{suffix}"), path=str(source))
    if not 0 < source.stat().st_size <= MAX_BYTES:
        _invalid("path", tr("Model empty or too large"), max_bytes=MAX_BYTES)
    if suffix == ".blend":
        with source.open("rb") as stream:
            head = stream.read(12)
        if len(head) < 12 or not head.startswith((b"BLENDER", b"\x1f\x8b", b"\x28\xb5\x2f\xfd")):
            _invalid("path", tr("Expected Blender, gzip or Zstandard header"))
    return source


def _write_json(path, payload):
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def _run(executable, directory, job):
    command = [
        executable, "--background", "--factory-startup", "--disable-autoexec", "--offline-mode",
        "--python-exit-code", "7", "--python", str(Path(__file__).with_name("blender_bridge.py").resolve()),
        "--", str(directory / "job.json"),
    ]
    _write_json(directory / "job.json", job)
    # Keep user startup scripts, add-ons and transient Blender files out of the job.
    env = {key: os.environ[key] for key in ("PATH", "LANG", "LC_ALL", "HOME") if key in os.environ}
    env.update(BLENDER_USER_RESOURCES=str(directory / ".blender"), TMPDIR=str(directory))
    try:
        with (directory / "log.txt").open("wb") as log:
            proc = subprocess.run(command, cwd=directory, stdin=subprocess.DEVNULL, stdout=log,
                                  stderr=subprocess.STDOUT, timeout=_TIMEOUT, env=env)
    except subprocess.TimeoutExpired as err:
        raise Fault("blender_timeout", tr("Modeling timed out. Background process stopped."), timeout_s=_TIMEOUT) from err
    report = directory / "report.json"
    if proc.returncode or not report.is_file():
        with (directory / "log.txt").open("rb") as stream:
            stream.seek(max(0, os.fstat(stream.fileno()).st_size - 2000))
            detail = stream.read().decode("utf-8", "replace")
        raise Fault("blender_failed", tr("Blender processing failed"), exit_code=proc.returncode, detail=detail)
    return json.loads(report.read_text(encoding="utf-8"))


def _destination():
    root = workspace.ROOT.resolve()
    for component in ("Models", "Blender"):
        root = root / component
        if root.is_symlink():
            raise Fault("unsafe_model_path", tr("Symlinked model directory"), path=str(root))
        root.mkdir(exist_ok=True)
    return root


def _publish_generated(parent, payload, final, slug, job, stats):
    """Publish one verified runtime model per recipe while preserving each independent authoring file."""
    from .models import import_model, model_path

    # Blender can vary UV interpolation and vertex order even for identical procedural input.
    # Keep the first approved runtime bytes for this recipe and toolchain. Never reuse an
    # editable .blend, which may already contain hand edits or a user's own linked resources.
    fingerprint = hashlib.sha256(Path(__file__).with_name("blender_bridge.py").read_bytes())
    fingerprint.update(json.dumps([stats["blender"], job["parts"]], sort_keys=True,
                                  separators=(",", ":"), allow_nan=False).encode("utf-8"))
    reference = parent / (".recipe-" + fingerprint.hexdigest())
    runtime = payload / (slug + ".glb")
    # This lock is independent of the scene lock acquired by import_model. Do not block
    # editing while Blender is running, only serialize the lookup and final publication.
    fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if reference.is_symlink() or (reference.exists() and not reference.is_file()):
            raise Fault("unsafe_model_path", tr("Recipe index must be a regular file"))
        prior = None
        if reference.exists():
            with reference.open("rb") as stream:
                asset = stream.read(80).decode("ascii", "replace")
            try:
                prior = model_path(asset)
            except Fault as exc:
                if exc.info["code"] != "model_missing":
                    raise
        if prior is not None:
            shutil.copyfile(prior, runtime)
        row = import_model({"path": str(runtime), "name": job["name"]}, register_source=False)
        if prior is None:
            pointer = payload.parent / "model.ref"
            pointer.write_text(row["asset"], encoding="ascii")
            pointer.replace(reference)
        payload.rename(final)
        return row["asset"], prior is not None
    finally:
        os.close(fd)


def _same_file_contents(a, b):
    with a.open("rb") as source, b.open("rb") as copied:
        while True:
            block = source.read(1 << 20)
            if block != copied.read(1 << 20):
                return False
            if not block:
                return True


def invoke(name, params):
    """Called after API schema validation and workspace selection."""
    executable = _blender()
    if name == "blender.status":
        return _status(executable)
    source = _source(name, params)
    if "asset" in params and "name" not in params:
        from .models import get
        label = get(params["asset"], verify=False)["name"]
    else:
        label = params.get("name", source.stem[:80] if source else "").strip()
    if not label or any(ord(c) < 32 for c in label):
        _invalid("name", tr("Use a nonempty name without control characters"))
    plan = _check_recipe(params["parts"]) if name == "model.generate" else {}
    result = {"name": label, "dry_run": params.get("dry_run", False), "plan": plan}
    if source:
        result["source"] = str(source)
    if result["dry_run"]:
        if name == "blender.export":
            _read_glb(source)
        return {**result, "blender_found": bool(executable)}
    if not executable:
        raise Fault("blender_missing", tr("Install Blender in Applications or set VENUS_BLENDER"))
    parent = _destination()
    slug = "".join(c if c.isalnum() or c in "-_" else "_" for c in label)[:32]
    final = parent / f"{slug}-{uuid.uuid4().hex[:12]}"
    job = {"action": name, "source": result.get("source"), "name": label,
           "max_triangles": _MAX_TRIANGLES, "max_objects": _MAX_OBJECTS,
           "parts": params.get("parts", []), "cutters": plan.get("cutters", [])}
    with tempfile.TemporaryDirectory(prefix=".venus-model-", dir=parent) as stage:
        stage = Path(stage)
        payload = stage / "output"
        payload.mkdir()
        if name == "model.generate":
            _write_json(payload / "recipe.json", {"name": label, "parts": params["parts"]})
            result["recipe"] = str(final / "recipe.json")
        if name == "blender.export":
            # Blender sees exactly the bytes that passed validation, even if the source changes.
            staged_glb = stage / "input.glb"
            staged_glb.write_bytes(_read_glb(source))
            job["source"] = str(staged_glb)
        if name == "blender.import":
            # Keep a portable editable copy. Only the selected file is copied. The original
            # is opened read-only in its own directory to resolve local texture references.
            shutil.copyfile(source, payload / "model.blend")
        result["stats"] = _run(executable, stage, job)
        if name == "blender.import" and not _same_file_contents(source, payload / "model.blend"):
            raise Fault("model_source_changed", tr("Blender source changed during conversion. Retry."))
        if name == "blender.export":
            from .models import import_model
            result["asset"] = import_model({"path": str(staged_glb), "name": label}, register_source=False)["asset"]
        if not (payload / "model.blend").is_file():
            raise Fault("blender_failed", tr("Editable file missing"))
        (payload / "model.blend").rename(payload / (slug + ".blend"))
        result["blend"] = str(final / (slug + ".blend"))
        if name != "blender.export":
            (payload / "model.glb").rename(payload / (slug + ".glb"))
            result["glb"] = str(final / (slug + ".glb"))
        if name == "model.generate":
            result["asset"], result["recipe_reused"] = _publish_generated(
                parent, payload, final, slug, job, result["stats"])
        else:
            payload.rename(final)
    try:
        if name == "blender.import":
            from .models import import_model
            result["asset"] = import_model({"path": result["glb"], "name": label}, register_source=False)["asset"]
        kind = {"model.generate": "generated", "blender.import": "blend", "blender.export": "export"}[name]
        return model_sources.register(result, params, kind, result["blend"])
    except Exception:
        shutil.rmtree(final, ignore_errors=True)
        raise
