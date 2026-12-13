"""Persistent, portable authoring sources behind immutable runtime model versions."""
from .i18n import tr
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import uuid

from . import models, state, workspace
from .state import Fault


def _obj(fields, required=()):
    return {"type": "object", "properties": fields, "required": list(required), "additionalProperties": False}


def _enum(*values):
    return {"type": "string", "enum": list(values)}


_TEXT = {"type": "string", "minLength": 1, "maxLength": 160}
_PROJECT = {"project": {"type": "string", "minLength": 1}}
_BOOL = {"type": "boolean"}
_VERSION = {"type": "integer", "minimum": 1}
PROVENANCE = {
    "origin": {"type": "string", "minLength": 1, "maxLength": 300},
    "license": {"type": "string", "minLength": 1, "maxLength": 160},
    "rights": _enum("unverified", "owned", "licensed", "restricted"),
}
PLACEMENT = {"source_id": _TEXT, "version": _VERSION, "locked": _BOOL}
OPERATIONS = [
    _obj({"op": _enum("replace_model"), "id": _TEXT, "asset": _TEXT, "source_id": _TEXT,
          "version": _VERSION, "scope": _enum("selected", "unlocked")}, ("op", "id", "asset")),
    _obj({"op": _enum("model_lock"), "id": _TEXT, "locked": _BOOL}, ("op", "id", "locked")),
]
TOOLS = {
    "model.source": (
        tr("Inspect logical model, version, source state, path and history by id or source_id. No reimport."),
        _obj({**_PROJECT, "id": _TEXT, "source_id": _TEXT}),
    ),
    "model.sources": (
        tr("List model provenance, rights and warnings. Use include_unused for unused sources."),
        _obj({**_PROJECT, "include_unused": _BOOL}),
    ),
    "model.adopt": (
        tr("Register a legacy Models/Blender .blend, GLB and recipe.json. Preview with dry_run and choose path for ambiguous matches. Scene stays intact."),
        _obj({**_PROJECT, **PROVENANCE, "asset": _TEXT, "path": {"type": "string", "minLength": 1, "maxLength": 4096},
              "dry_run": _BOOL}, ("asset",)),
    ),
    "model.provenance": (
        tr("Record source and rights as unverified, owned, licensed or restricted. Only model metadata changes."),
        _obj({**_PROJECT, **PROVENANCE, "source_id": _TEXT, "dry_run": _BOOL}, ("source_id",)),
    ),
    "model.reimport": (
        tr("Validate and version a project .blend or GLB. Use expected_sha256 to detect changes. Apply with replace_model to selected or unlocked instances."),
        _obj({**_PROJECT, "source_id": _TEXT, "expected_sha256": _TEXT, "dry_run": _BOOL}, ("source_id",)),
    ),
}


def _logical(binding):
    return binding.get("logical_id", "legacy." + binding["id"][6:])


def placement(binding, params):
    if binding.get("category") != "model":
        if PLACEMENT.keys() & params.keys():
            raise Fault("invalid_asset", tr("Only project models support sources, versions and locks"))
        return binding
    source_id = params.get("source_id")
    if source_id:
        record = _read(source_id)
        version = _version(record, binding["id"], params.get("version"))
        binding = {**binding, "source_id": source_id, "logical_id": record["logical_id"],
                   "version": version["version"], "name": record["name"]}
    elif "version" in params:
        raise Fault("model_source_required", tr("Version requires source_id"))
    if "locked" in params:
        binding["locked"] = params["locked"]
    return binding


def _entity(doc, eid):
    entity = next((e for e in doc["entities"] if e["id"] == eid), None)
    if not entity or entity.get("asset", {}).get("category") != "model":
        raise Fault("invalid_target", tr("Select a project model instance"), id=eid)
    return entity["asset"]


def apply(doc, op):
    from . import library
    prior = _entity(doc, op["id"])
    if op["op"] == "model_lock":
        if prior.get("locked", False) == op["locked"]:
            return []
        return state.asset_change(doc, op["id"], "$model_asset", {**prior, "locked": op["locked"]})
    if not models.ID.fullmatch(op["asset"]):
        raise Fault("invalid_asset", tr("Provide a project model ID"))
    new = placement(library.binding(op["asset"]), op)
    if op.get("scope", "selected") == "selected":
        if prior.get("locked"):
            raise Fault("model_locked", tr("Unlock the instance first"), id=op["id"])
        ids = [op["id"]]
    else:
        if prior.get("source_id"):
            if prior["source_id"] != new.get("source_id") or _logical(new) != _logical(prior):
                raise Fault("model_source_mismatch", tr("Batch updates require versions from one source"))
        elif prior["id"] != new["id"] or not new.get("source_id"):
            raise Fault("model_source_mismatch", tr("Link legacy instances to their GLB source before sync"))
        ids = [e["id"] for e in doc["entities"] if e.get("asset", {}).get("category") == "model"
               and e["asset"].get("source_id") == prior.get("source_id")
               and _logical(e["asset"]) == _logical(prior) and not e["asset"].get("locked")]
    changes = []
    for eid in ids:
        changes.extend(state.asset_change(doc, eid, "$model_asset", new))
    return changes

_SOURCE_ID = re.compile(r"source\.[0-9a-f]{32}")
_LOGICAL_ID = re.compile(r"logical\.[0-9a-f]{32}")
_SHA = re.compile(r"[a-f0-9]{64}")
_FORMAT = "venus.model-source/1"
_MAX_RECORD = 4 << 20


def validate_binding(binding):
    """Scene loading does not depend on the authoring file or its availability."""
    if "locked" in binding and type(binding["locked"]) is not bool:
        raise ValueError("invalid model version lock")
    if {"source_id", "logical_id", "version"} & binding.keys():
        sid, logical, version = (binding.get(k) for k in ("source_id", "logical_id", "version"))
        if (not isinstance(sid, str) or not _SOURCE_ID.fullmatch(sid)
                or not isinstance(logical, str) or not _LOGICAL_ID.fullmatch(logical)
                or type(version) is not int or version < 1):
            raise ValueError("incomplete model source identity")


def _folder():
    folder = models._directory() / "Sources"
    if folder.is_symlink() or folder.resolve() != folder:
        raise Fault("model_source_invalid", tr("Source directory must be local and not a symlink"))
    return folder


def _record_path(sid):
    if not isinstance(sid, str) or not _SOURCE_ID.fullmatch(sid):
        raise Fault("model_source_invalid", tr("Invalid source ID"))
    path = _folder() / (sid + ".json")
    if path.is_symlink():
        raise Fault("model_source_invalid", tr("Symlinked source record"), source_id=sid)
    return path


def _source_path(record):
    relative = record["path"]
    p = Path(relative)
    if (p.is_absolute() or ".." in p.parts or p.as_posix() != relative or "\x00" in relative
            or p.suffix.lower() not in (".blend", ".glb") or p.parts[:2] not in
            (("Models", "Blender"), ("Models", "Sources"))):
        raise Fault("model_source_invalid", tr("Use the project model editing directory"))
    path = workspace.ROOT
    for part in p.parts:
        path = path / part
        if path.is_symlink():
            raise Fault("model_source_invalid", tr("Symlinked source file"))
    return path


def _read(sid):
    path = _record_path(sid)
    if not path.is_file():
        raise Fault("model_source_missing", tr("Source version record missing"), source_id=sid)
    try:
        if path.stat().st_size > _MAX_RECORD:
            raise ValueError()
        row = json.loads(path.read_bytes())
        if not isinstance(row, dict):
            raise ValueError()
        if row.pop("record_sha256", None) != state.digest(row):
            raise ValueError()
        if (row["format"] != _FORMAT or row["source_id"] != sid or not _LOGICAL_ID.fullmatch(row["logical_id"])
                or not isinstance(row["name"], str) or not 1 <= len(row["name"]) <= 120
                or not isinstance(row["path"], str) or not isinstance(row["versions"], list) or not row["versions"]
                or row["kind"] not in ("generated", "blend", "glb", "export", "adopted")
                or row["rights"] not in PROVENANCE["rights"]["enum"]
                or not all(isinstance(row[field], str) for field in ("origin", "license"))):
            raise ValueError()
        for index, version in enumerate(row["versions"], 1):
            if (type(version["version"]) is not int or version["version"] != index
                    or not models.ID.fullmatch(version["asset"]) or not _SHA.fullmatch(version["source_sha256"])
                    or not isinstance(version["blender_version"], str)):
                raise ValueError()
        _source_path(row)
        return row
    except (OSError, TypeError, KeyError, ValueError, RecursionError) as exc:
        raise Fault("model_source_invalid", tr("Invalid model source record"), source_id=sid) from exc


def _write(row, create=False):
    path = _record_path(row["source_id"])
    data = (json.dumps({**row, "record_sha256": state.digest(row)}, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if len(data) > _MAX_RECORD:
        raise Fault("model_source_limit", tr("Version log too large. Create a new source."))
    path.parent.mkdir(parents=True, exist_ok=True)
    if create:
        models._publish(path.parent, path, data)
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stage = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            stage.replace(path)
        finally:
            stage.unlink(missing_ok=True)


def _version(record, asset, number=None):
    for revision in reversed(record["versions"]):
        if revision["asset"] == asset and (number is None or number == revision["version"]):
            return revision
    raise Fault("model_source_mismatch", tr("GLB differs from source or version"),
                asset=asset, source_id=record["source_id"], version=number)


def _inspect(record):
    path = _source_path(record)
    if not path.is_file():
        return "missing", None
    if not 0 < path.stat().st_size <= models.MAX_BYTES:
        return "invalid", None
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        header = stream.read(12)
        if len(header) != 12 or (path.suffix.lower() == ".blend" and
                                not header.startswith((b"BLENDER", b"\x1f\x8b", b"\x28\xb5\x2f\xfd"))):
            return "invalid", None
        if path.suffix.lower() == ".glb" and header[:8] != b"glTF\x02\0\0\0":
            return "invalid", None
        digest.update(header)
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    sha = digest.hexdigest()
    return ("clean" if sha == record["versions"][-1]["source_sha256"] else "modified"), sha


def _identity(row, version):
    return {"source_id": row["source_id"], "logical_id": row["logical_id"], **version}


def register(result, params, kind, source=None):
    """Create an independent authoring record. Never bind a source by the GLB hash alone."""
    if result.get("dry_run"):
        return result
    sid = "source." + uuid.uuid4().hex
    if source is None:
        # Raw GLB gets its own editable copy, isolated from the immutable runtime object.
        folder = _folder()
        folder.mkdir(parents=True, exist_ok=True)
        source = folder / (sid + ".glb")
        models._publish(folder, source, models.model_path(result["asset"]).read_bytes())
    path = Path(source).relative_to(workspace.ROOT).as_posix()
    record = {
        "format": _FORMAT, "source_id": sid, "logical_id": "logical." + uuid.uuid4().hex,
        "name": params.get("name", result["name"]).strip(), "kind": kind, "path": path,
        "origin": params.get("origin", {"generated": "Venus", "glb": "GLB", "blend": "Blender",
                                        "export": "GLB → Blender", "adopted": "Venus 2.1"}[kind]),
        "rights": params.get("rights", "unverified"), "license": params.get("license", ""),
        "versions": [{"version": 1, "asset": result["asset"], "source_sha256": "",
                      "blender_version": result.get("stats", {}).get("blender", "")}],
    }
    if kind in ("generated", "adopted"):
        recipe = Path(source).with_name("recipe.json")
        if recipe.is_file() and not recipe.is_symlink():
            record["recipe"] = recipe.relative_to(workspace.ROOT).as_posix()
            record["recipe_sha256"] = hashlib.sha256(recipe.read_bytes()).hexdigest()
    version = record["versions"][0]
    _, version["source_sha256"] = _inspect(record)
    if not version["source_sha256"]:
        raise Fault("model_source_invalid", tr("Cannot verify generated source"))
    _write(record, create=True)
    return {**result, **_identity(record, version), "source_path": path}


def _records():
    for file in sorted(_folder().glob("source.*.json")):
        try:
            yield _read(file.stem), None
        except (Fault, OSError):
            yield None, file.stem


def _public(doc, binding, record=None, *, paths=False):
    asset, logical = binding["id"], _logical(binding)
    refs = [e for e in doc["entities"] if e.get("asset", {}).get("category") == "model"
            and _logical(e["asset"]) == logical]
    info = {"asset": asset, "logical_id": logical, "name": binding.get("name", asset),
            "status": "legacy", "rights": "unverified", "version": binding.get("version", 1),
            "locked": binding.get("locked", False), "references": len(refs),
            "locked_count": sum(bool(e["asset"].get("locked")) for e in refs)}
    sid = binding.get("source_id")
    if sid:
        info.update(source_id=sid)
        try:
            row = record or _read(sid)
            revision = _version(row, asset, info["version"])
            if row["logical_id"] != logical:
                raise Fault("model_source_invalid", tr("Model identity mismatch"))
            status, current = _inspect(row)
            info.update({key: row[key] for key in ("kind", "path", "name", "origin", "rights", "license")})
            info.update({k: row[k] for k in ("recipe", "recipe_sha256") if k in row})
            info.update(revision)
            latest = row["versions"][-1]
            info.update(status=status, current_sha256=current, latest_asset=latest["asset"],
                        latest_version=latest["version"], outdated=latest["version"] != revision["version"])
            if paths:
                info["versions"] = row["versions"]
                if status in ("modified", "clean"):
                    path = _source_path(row)
                    info["blend" if path.suffix.lower() == ".blend" else "glb"] = str(path)
        except (Fault, OSError) as err:
            info["status"] = "missing" if isinstance(err, Fault) and err.info["code"] == "model_source_missing" else "invalid"
    return info


def _latest(row):
    revision = row["versions"][-1]
    return {"id": revision["asset"], "logical_id": row["logical_id"],
            "source_id": row["source_id"], "version": revision["version"]}


def manifest(doc, include_unused=False):
    """Release-safe summary. No resolver-dependent absolute paths or authoring file bytes."""
    items, warnings = {}, []
    bindings = ((e, e.get(key, {})) for e in doc["entities"] for key in ("asset","lod_asset"))
    for entity, binding in bindings:
        if binding.get("category") != "model":
            continue
        key = (binding.get("source_id"), binding.get("version"), binding["id"])
        if key not in items:
            items[key] = _public(doc, binding)
            items[key].pop("locked")
            items[key]["entities"] = []
        items[key]["entities"].append(entity["id"])
    if include_unused:
        for row, bad in _records():
            if bad:
                warnings.append({"code": "model_source_invalid", "source_id": bad})
                continue
            b = _latest(row)
            key = (b["source_id"], b["version"], b["id"])
            if key not in items:
                items[key] = _public(doc, b, row)
                items[key].pop("locked")
                items[key]["entities"] = []
    for item in items.values():
        ref = {"asset": item["asset"], "source_id": item.get("source_id")}
        if item["status"] != "clean":
            warnings.append({"code": "source_" + item["status"], **ref})
        if item["rights"] in ("unverified", "restricted"):
            warnings.append({"code": "rights_" + item["rights"], **ref})
    return {"format": "venus.model-sources/1", "revision": doc.get("revision", 0),
            "items": list(items.values()), "total": len(items), "warnings": warnings}


def invoke(name, params):
    if name == "model.adopt":
        return _adopt(params)
    if name == "model.provenance":
        return _provenance(params)
    if name == "model.reimport":
        return _reimport(params)
    doc = state.load()
    if name == "model.sources":
        return manifest(doc, params.get("include_unused", False))
    if ("source_id" in params) == ("id" in params):
        raise Fault("invalid_params", tr("Specify id or source_id"))
    if "id" in params:
        return _public(doc, _entity(doc, params["id"]), paths=True)
    row = _read(params["source_id"])
    return _public(doc, _latest(row), row, paths=True)


def source_index():
    index = {}
    for row, _ in _records():
        if not row:
            continue
        seen = set()
        for version in reversed(row["versions"]):
            asset = version["asset"]
            if asset not in seen:
                index.setdefault(asset, []).append({"source_id": row["source_id"],
                                                     "logical_id": row["logical_id"], "version": version["version"]})
                seen.add(asset)
    return index


def _reimport(params):
    from . import modeling
    sid = params["source_id"]
    record = _read(sid)
    source = _source_path(record)
    status, checksum = _inspect(record)
    if status in ("missing", "invalid"):
        raise Fault("model_source_" + status, tr("Source unavailable. Runtime model unchanged."), source_id=sid)
    if params.get("expected_sha256", checksum) != checksum:
        raise Fault("model_source_changed", tr("Source changed. Confirm file."), source_id=sid)
    latest = record["versions"][-1]
    preview = params.get("dry_run", False)
    result = {"name": record["name"], "dry_run": preview, "status": status,
              "source_path": record["path"], "current_sha256": checksum}
    if source.suffix.lower() == ".blend":
        result["blend"] = str(source)
    if preview or status == "clean":
        return {**result, **_identity(record, latest), "glb": str(models.model_path(latest["asset"])),
                "changed": status != "clean"}
    with tempfile.TemporaryDirectory(prefix=".venus-reimport-", dir=_folder()) as tmp:
        stage = Path(tmp)
        if source.suffix.lower() == ".blend":
            executable = modeling._blender()
            if not executable:
                raise Fault("blender_missing", tr("Install Blender or set VENUS_BLENDER to reimport .blend files"))
            (stage / "output").mkdir()
            result["stats"] = modeling._run(executable, stage, {
                "action": "blender.import", "source": str(source), "name": record["name"],
                "max_triangles": modeling._MAX_TRIANGLES, "max_objects": modeling._MAX_OBJECTS,
            })
            glb = stage / "output" / "model.glb"
        else:
            glb = source
        if _inspect(record)[1] != checksum:
            raise Fault("model_source_changed", tr("File changed during conversion. Previous version preserved."), source_id=sid)
        imported = models.import_model({"path": str(glb), "name": record["name"]}, register_source=False)
    with state.locked():
        if _read(sid) != record or _inspect(record)[1] != checksum:
            raise Fault("model_source_changed", tr("Refresh changed source or version"), source_id=sid)
        version = {"version": latest["version"] + 1, "asset": imported["asset"], "source_sha256": checksum,
                   "blender_version": result.get("stats", {}).get("blender", "")}
        record["versions"].append(version)
        _write(record)
    return {**result, **_identity(record, version), "glb": imported["glb"], "status": "clean", "changed": True}


def _provenance(params):
    changes = {k: params[k].strip() for k in PROVENANCE if k in params}
    if not changes or not all(changes.values()):
        raise Fault("invalid_params", tr("Provide origin, license or rights"))
    with state.locked():
        row = _read(params["source_id"])
        row.update(changes)
        if not params.get("dry_run"):
            _write(row)
    return {k: row[k] for k in ("source_id", "logical_id", "origin", "license", "rights")}


def _adoption_candidates(asset, folder):
    if folder.is_symlink():
        raise Fault("model_source_invalid", tr("Symlinked Blender working directory"))
    if not folder.is_dir():
        return []
    matches = []
    for path in sorted(folder.iterdir()):
        if path.is_symlink() or not path.is_dir() or path.name.startswith("."):
            continue
        recipe = path / "recipe.json"
        if recipe.is_symlink() or not recipe.is_file() or recipe.stat().st_size > _MAX_RECORD:
            continue
        try:
            content = json.loads(recipe.read_bytes())
            if not isinstance(content, dict) or not isinstance(content.get("parts"), list):
                continue
        except (ValueError, RecursionError):
            continue
        for blend in sorted(path.glob("*.blend")):
            glb = blend.with_suffix(".glb")
            if any(p.is_symlink() or not p.is_file() or not 0 < p.stat().st_size <= models.MAX_BYTES for p in (blend, glb)):
                continue
            if "model." + hashlib.sha256(glb.read_bytes()).hexdigest() != asset:
                continue
            rel = blend.relative_to(workspace.ROOT).as_posix()
            _, digest = _inspect({"path": rel, "versions": [{"source_sha256": ""}]})
            if digest:
                matches.append({"path": rel, "source_sha256": digest,
                                "recipe": recipe.relative_to(workspace.ROOT).as_posix(),
                                "recipe_sha256": hashlib.sha256(recipe.read_bytes()).hexdigest()})
    return matches


def _adopt(params):
    from . import modeling
    asset = params["asset"]
    model = models.get(asset)
    folder = models._directory() / "Blender"
    candidates = _adoption_candidates(asset, folder)
    if "path" in params:
        try:
            specified = Path(params["path"]).expanduser()
            if specified.is_absolute():
                specified = specified.relative_to(workspace.ROOT)
        except (ValueError, RuntimeError) as err:
            raise Fault("model_source_mismatch", tr("Choose the matching project .blend")) from err
        candidates = [c for c in candidates if c["path"] == specified.as_posix()]
        if not candidates:
            raise Fault("model_source_mismatch", tr("Source and registered GLB differ"))
    if params.get("dry_run"):
        return {"asset": asset, "dry_run": True, "candidates": candidates, "total": len(candidates)}
    if not candidates:
        raise Fault("model_source_missing", tr("No matching .blend, GLB and recipe.json"))
    if len(candidates) > 1:
        raise Fault("model_source_ambiguous", tr("Multiple sources for GLB. Specify path."), candidates=candidates)
    candidate = candidates[0]
    path = _source_path(candidate)
    existing = _existing_adoption(asset, candidate)
    if existing:
        return existing
    executable = modeling._blender()
    if not executable:
        raise Fault("blender_missing", tr("Blender required to validate model and recipe"))
    # The user explicitly chooses to adopt. Probe the .blend without modifying it. Filenames
    # alone do not prove that it still contains this recipe or the same evaluated geometry.
    with tempfile.TemporaryDirectory(prefix="venus-adopt-") as temp:
        stage = Path(temp)
        (stage / "output").mkdir()
        stats = modeling._run(executable, stage, {
            "action": "blender.import", "source": str(path), "check_recipe": True,
            "max_triangles": modeling._MAX_TRIANGLES, "max_objects": modeling._MAX_OBJECTS,
        })
        report = models.inspect_glb((stage / "output" / "model.glb").read_bytes())
    known = model["details"]
    if (stats["recipe_sha256"] != candidate["recipe_sha256"]
            or any(known[k] != report[k] for k in ("instances", "triangles", "materials"))
            or any(abs(a - b) > .001 for av, bv in zip(known["bounds"], report["bounds"]) for a, b in zip(av, bv))):
        raise Fault("model_source_mismatch", tr("Recipe or geometry differs. Import as new model."))
    with state.locked():
        if candidate not in _adoption_candidates(asset, folder):
            raise Fault("model_source_changed", tr("Files changed during validation"))
        existing = _existing_adoption(asset, candidate)
        if existing:
            return existing
        result = {"asset": asset, "name": model["name"], "blend": str(path), "reused": False,
                  "stats": {"blender": stats["blender"], "file_version": stats["file_version"]}}
        return register(result, params, "adopted", path)


def _existing_adoption(asset, candidate):
    for row, _ in _records():
        if not row or row["path"] != candidate["path"]:
            continue
        version = _version(row, asset)
        return {**_identity(row, version), "name": row["name"], "reused": True,
                "blend": str(_source_path(row)), "source_path": row["path"]}
    return None
