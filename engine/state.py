from .i18n import tr
import copy
import threading
import difflib
import fcntl
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from . import terrain, workspace

ENV_ID = "env.valley"
WEATHERS = ("clear", "overcast", "rain")
RENDER_STYLES = ("venus", "cel", "painterly", "pbr")
PALETTES = ("meadow_field", "sky_island", "sphere_island", "pasture", "blood_moon")
ENV_ENUMS = {
    "weather": WEATHERS,
    "render_style": RENDER_STYLES,
    "palette": PALETTES,
}
PROFILE = json.loads((workspace.GAME / "creek_profile.json").read_text(encoding="utf-8"))
WATER_DEFAULTS = PROFILE["water_defaults"]
WATER_RANGES = {"flow_speed_mps": (-3, 3), "ripple_height_m": (0, 0.12), "ripple_wavelength_m": (0.5, 3)}
WATER_FIELDS = tuple("water." + key for key in WATER_RANGES)
CONTACT = json.loads((workspace.GAME / "surface_profiles.json").read_text(encoding="utf-8"))
FRICTION_FIELDS = ("physics.dry_friction", "physics.wet_friction")
MASS_FIELD = "physics.mass_kg"
PHYSICS_MATERIALS = ("wood", "light_wood", "stone", "metal", "ice", "alloy", "sled", "cloth", "rubber", "soil", "snow", "sand")
PHYSICS_EXTRA_FIELDS = ("physics.material", "physics.restitution", "physics.buoyancy_scale", "physics.drag")
CRATE_MASS_KG = 20.0

PRIMITIVE_SHAPES = ("box", "sphere", "cylinder", "capsule", "plane", "ramp")
COLLISION_MODES = ("none", "auto", "box", "convex", "trimesh")
LIGHT_TYPES = ("omni", "spot")
DYNAMIC_KINDS = ("primitive", "light", "library", "crate", "path", "player")
PATH_FIELDS = ("path.width_m", "path.elevation_offset_m")
PLAYER_DEFAULTS = {"move_speed_mps": 4.6, "sprint_speed_mps": 7.2, "jump_speed_mps": 5.4, "use_mannequin": True}
PLAYER_FIELDS = ("player.move_speed_mps", "player.sprint_speed_mps", "player.jump_speed_mps")

OFFSET = "transform.offset_m"
ROTATION = "transform.rotation_deg"
SCALE = "transform.scale"

MATERIAL_DEFAULTS = {
    "metallic": 0.0,
    "emission_color": "#000000",
    "emission_energy": 0.0,
}
MATERIAL_FIELDS = (
    "material.base_color",
    "material.roughness",
    "material.metallic",
    "material.emission_color",
    "material.emission_energy",
)
TRANSFORM_FIELDS = (OFFSET, ROTATION, SCALE)
META_FIELDS = ("visible", "parent", "name", "tags")
COLLISION_FIELDS = ("collision.mode",)
LIGHT_DEFAULTS = {
    "type": "omni",
    "color": "#FFF2D6",
    "energy": 2.5,
    "range_m": 12.0,
    "spot_angle_deg": 45.0,
    "shadow": False,
}
LIGHT_FIELDS = (
    "light.color",
    "light.energy",
    "light.range_m",
    "light.spot_angle_deg",
    "light.shadow",
)
ENTITY_FIELDS = (*MATERIAL_FIELDS, *TRANSFORM_FIELDS, *META_FIELDS)

ENV_DEFAULTS = {
    "time_of_day_hours": 12.0,
    "sun_strength": 1.0,
    "ambient_strength": 1.0,
    "far_fog_strength": 1.0,
    "wind_direction_deg": 90.0,
    "wind_speed_mps": 0.0,
    "weather": "clear",
    "rain_intensity": 0.75,
    "rain_transition_s": 8.0,
    "render_style": "venus",
    "palette": "meadow_field",
    "exposure": 1.08,
    "saturation": 1.175,
    "bloom_intensity": 1.0,
    "ssao_strength": 0.42,
    "cloud_shadows": 1.0,
    "rim_strength": 0.62,
    "fog_height_density": 1.0,
    "sun_shafts": 1.0,
}
ENV_RANGES = {
    "time_of_day_hours": (24, False),
    "wind_direction_deg": (360, False),
    "wind_speed_mps": (30, True),
    "far_fog_strength": (1, True),
    "sun_strength": (4, True),
    "ambient_strength": (4, True),
    "rain_intensity": (1, True),
    "rain_transition_s": (120, True),
    "exposure": (3, True),
    "saturation": (2.5, True),
    "bloom_intensity": (3, True),
    "ssao_strength": (1, True),
    "cloud_shadows": (2, True),
    "rim_strength": (2, True),
    "fog_height_density": (2, True),
    "sun_shafts": (2, True),
}
EDITABLE = (
    *ENTITY_FIELDS,
    *COLLISION_FIELDS,
    *LIGHT_FIELDS,
    *PATH_FIELDS,
    *PLAYER_FIELDS,
    *ENV_DEFAULTS,
    *WATER_FIELDS,
    *FRICTION_FIELDS,
    MASS_FIELD,
    *PHYSICS_EXTRA_FIELDS,
)
ART_SLOTS = {
    "surface": "library_surface",
    "model": "library_model",
    "building": "building_model",
    "treeline": "treeline_model",
    "splash_effect": "splash_effect",
    "splash_sound": "splash_sound",
    "flow_sound": "flow_sound",
    "rain_sound": "rain_sound",
}


def __getattr__(name):
    if name in ("ROOT", "GAME", "SOURCE", "LIBRARY", "MANIFEST"):
        return getattr(workspace, name)
    raise AttributeError(name)


def art_slots(kind, eid=None):
    if kind == "environment":
        return ["rain_sound"]
    if kind == "light":
        return []
    slots = ["surface"]
    if kind in ("pine", "broadleaf", "grass"):
        slots.append("model")
    if kind in ("cabin", "tower", "tower_roof", "sails"):
        slots.append("building")
    if kind == "ridge" and eid in ("ridge.near", "ridge.far"):
        slots.append("treeline")
    if kind == "water":
        slots.extend(("splash_effect", "splash_sound", "flow_sound"))
    return slots


class Fault(Exception):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.info = {"code": code, "message": message, **details}


def suggest_ids(target, candidates, limit=5):
    if not isinstance(target, str) or not candidates:
        return []
    matches = difflib.get_close_matches(target, candidates, n=limit, cutoff=0.45)
    lower = target.casefold()
    for cid in candidates:
        if cid not in matches and (lower in cid.casefold() or cid.casefold() in lower):
            matches.append(cid)
        if len(matches) >= limit:
            break
    return matches[:limit]


def contact_defaults(kind):
    profile = CONTACT["kinds"].get(kind)
    return CONTACT["profiles"].get(profile, {})


def valid_friction(key, value):
    return "physics." + key in FRICTION_FIELDS and finite_number(value) and 0 <= value <= 1


def body_defaults(kind):
    return {"mass_kg": CRATE_MASS_KG} if kind == "crate" else contact_defaults(kind)


def valid_body_value(kind, key, value):
    if kind == "crate":
        if key == "body":
            return value == "rigid"  # emitted by earlier editors
        if key == "material":
            return value in PHYSICS_MATERIALS
        if key in ("restitution", "drag", "buoyancy_scale"):
            return finite_number(value) and 0 <= value <= (1 if key == "restitution" else 10)
        return key == "mass_kg" and finite_number(value) and 1 <= value <= 200
    if kind == "primitive":
        return key == "mass_kg" and finite_number(value) and 0.1 <= value <= 2000
    return bool(contact_defaults(kind)) and valid_friction(key, value)


def digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def default_rotation(entity):
    return [0.0, float(entity.get("yaw", 0.0)), 0.0]


def effective_rotation(entity):
    rot = entity.get("rotation_deg")
    if rot is not None:
        return [float(v) if v else 0.0 for v in rot]
    return default_rotation(entity)


def effective_scale(entity):
    sc = entity.get("scale")
    if sc is not None:
        return [float(v) for v in sc]
    return [1.0, 1.0, 1.0]


def effective_collision(entity):
    if "collision" in entity and isinstance(entity["collision"], dict):
        return entity["collision"].get("mode", "auto" if entity["kind"] == "primitive" else "none")
    return "auto" if entity["kind"] == "primitive" else "none"


def content_hash(doc):
    if doc.get("world_id"):
        from . import world23
        return world23.content_hash(doc)
    content = {k: v for k, v in doc.items() if k not in ("revision", "history", "environment")}
    lighting = {k: (v if k in ENV_ENUMS else float(v)) for k, v in environment_settings(doc).items() if v != ENV_DEFAULTS[k]}
    if lighting:
        content["environment"] = lighting
    # Omitted defaults mean exactly the same thing in the original v1 scenes.
    content["entities"] = []
    for entry in doc["entities"]:
        canonical = dict(entry)
        defaults = body_defaults(entry["kind"])
        raw_physics = canonical.pop("physics", {})
        if entry["kind"] == "primitive":
            physics = {k: (float(v) if k == "mass_kg" else v) for k, v in raw_physics.items()}
        else:
            physics = {k: float(v) for k, v in raw_physics.items() if k in defaults and v != defaults[k]}
        if entry["kind"] == "crate":
            for field in PHYSICS_EXTRA_FIELDS:
                key = field.split(".")[1]
                if key in raw_physics:
                    physics[key] = raw_physics[key]
        if physics:
            canonical["physics"] = physics
        water = canonical.pop("water", {})
        water = {k: float(v) for k, v in water.items() if v != WATER_DEFAULTS[k]}
        if water:
            canonical["water"] = water
        offset = canonical.pop("offset_m", None)
        if offset and any(offset):
            canonical["offset_m"] = [float(v) if v else 0.0 for v in offset]
        rot = canonical.pop("rotation_deg", None)
        if rot is not None:
            rot_f = [float(v) if v else 0.0 for v in rot]
            if rot_f != default_rotation(entry):
                canonical["rotation_deg"] = rot_f
        sc = canonical.pop("scale", None)
        if sc is not None:
            sc_f = [float(v) for v in sc]
            if sc_f != [1.0, 1.0, 1.0]:
                canonical["scale"] = sc_f
        vis = canonical.pop("visible", True)
        if vis is False:
            canonical["visible"] = False
        parent = canonical.pop("parent", None)
        if parent is not None:
            canonical["parent"] = parent
        mat = dict(canonical["material"])
        for mk, mv in MATERIAL_DEFAULTS.items():
            if mk in mat:
                val = mat[mk].upper() if isinstance(mat[mk], str) else float(mat[mk])
                if val == mv:
                    mat.pop(mk)
                else:
                    mat[mk] = val
        canonical["material"] = mat
        content["entities"].append(canonical)
    return digest(content)


def environment_settings(doc):
    return {**ENV_DEFAULTS, **doc.get("environment", {})}


def light_settings(doc):
    return {k: v for k, v in environment_settings(doc).items() if not k.startswith("wind_")}


def cameras(doc):
    views = list(doc["cameras"])
    bridge = next((e for e in doc["entities"] if e["id"] == "bridge.deck"), None)
    for preset in (
        PROFILE["bridge_camera"],
        PROFILE["waterline_camera"],
        PROFILE["raft_camera"],
        PROFILE["sail_camera"],
        PROFILE["station_camera"],
    ):
        if bridge and not any(c["id"] == preset["id"] for c in views):
            offset = bridge.get("offset_m", [0, 0, 0])
            views.append({**preset, **{k: [v + d for v, d in zip(preset[k], offset)] for k in ("position", "target")}})
    return views


def finite_number(value):
    return type(value) in (int, float) and abs(value) <= sys.float_info.max


def valid_vec3(value, lo=-1e6, hi=1e6):
    return isinstance(value, list) and len(value) == 3 and all(finite_number(v) and lo <= v <= hi for v in value)


def valid_offset(value):
    return valid_vec3(value, -1e6, 1e6)


def valid_rotation(value):
    return valid_vec3(value, -3600.0, 3600.0)


def valid_scale(value):
    return valid_vec3(value, 0.01, 100.0)


def valid_color(value):
    return isinstance(value, str) and bool(re.fullmatch(r"#[0-9a-fA-F]{6}", value))


def valid_entity_id(eid):
    return isinstance(eid, str) and bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,79}", eid))


def valid_environment_value(field, value):
    if field in ENV_ENUMS:
        return value in ENV_ENUMS[field]
    end, inclusive = ENV_RANGES[field]
    return finite_number(value) and value >= 0 and (value <= end if inclusive else value < end)


def valid_water_value(key, value):
    return key in WATER_RANGES and finite_number(value) and WATER_RANGES[key][0] <= value <= WATER_RANGES[key][1]


def valid_camera_spec(cam):
    if not isinstance(cam, dict):
        return False
    if not isinstance(cam.get("id"), str) or not cam["id"]:
        return False
    if not valid_vec3(cam.get("position")) or not valid_vec3(cam.get("target")):
        return False
    fov = cam.get("fov", 50.0)
    return finite_number(fov) and 10.0 <= fov <= 120.0


def check_parent_cycles(entities_map):
    for eid in entities_map:
        seen = {eid}
        cursor = entities_map[eid].get("parent")
        while cursor is not None:
            if cursor not in entities_map:
                raise ValueError(f"parent {cursor} missing for {eid}")
            if cursor in seen:
                raise ValueError(f"parent cycle involving {eid}")
            if len(seen) >= 128:
                raise ValueError("entity hierarchy exceeds 128 levels")
            seen.add(cursor)
            cursor = entities_map[cursor].get("parent")


_lock_state = threading.local()


def _journal():
    return workspace.SOURCE.with_name("." + workspace.SOURCE.name + ".venus-recovery")


def _sync_dir(folder):
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _commit_file():
    if workspace.PROJECT.get("world") and workspace.SOURCE==workspace.DEFAULT_SCENE:
        from . import world23
        return world23.root() / "HEAD.json"
    return workspace.SOURCE


def _prepare_recovery(edits, next_hash):
    # Script mirrors can live on a different inode from the atomic scene.
    # The published scene is always the authoritative commit boundary.
    path = _journal()
    payload = {"before": hashlib.sha256(_commit_file().read_bytes()).hexdigest(),
               "after": next_hash,
               "files":[[dest.name, old.decode("utf8") if old is not None else None,
                         new.decode("utf8") if new is not None else None] for dest,new,old in edits]}
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf8") as stream:
            json.dump(payload, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        _sync_dir(path.parent)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _recover_if_needed():
    path = _journal()
    if not path.exists() and not path.is_symlink():
        return
    if path.is_symlink() or not path.is_file():
        raise Fault("recovery_conflict",tr("Cannot read recovery record"))
    journal = json.loads(path.read_bytes())
    published = hashlib.sha256(_commit_file().read_bytes()).hexdigest()
    if published not in (journal["before"],journal["after"]):
        raise Fault("recovery_conflict",tr("Scene changed externally. Recovery record kept."))
    forward = published == journal["after"]
    operations = []
    for name,old,new in journal["files"]:
        dest = workspace.ROOT/"Scripts"/name
        if not re.fullmatch(r"[A-Za-z0-9_.-]+[.]js",name) or dest.is_symlink() or dest.resolve()!=dest:
            raise Fault("recovery_conflict",tr("Unsafe recovery target"))
        actual = dest.read_bytes() if dest.exists() else None
        prior = old.encode("utf8") if old is not None else None
        desired = new.encode("utf8") if new is not None else None
        if actual not in (prior,desired):
            raise Fault("recovery_conflict",tr("Script changed externally. File and recovery record kept."), file=name)
        target = desired if forward else prior
        if actual!=target:
            operations.append((dest,target))
    for dest,target in operations:
        _write_script(dest,target)
    if operations:
        _sync_dir(workspace.ROOT/"Scripts")
    path.unlink()
    _sync_dir(path.parent)


@contextmanager
def locked():
    # The lock lives alongside the scene, so replacing the JSON inode keeps the lock valid.
    with (workspace.SOURCE.parent / ".venus.lock").open("a+b") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            _lock_state.owned = True
            _recover_if_needed()
            yield
        finally:
            _lock_state.owned = False
            fcntl.flock(handle, fcntl.LOCK_UN)


def load(timings=None):
    source = workspace.SOURCE
    started = time.perf_counter()
    if not getattr(_lock_state,"owned",False) and _journal().exists():
        with locked():
            pass
    try:
        if workspace.PROJECT.get("world") and source == workspace.DEFAULT_SCENE:
            from . import world23
            if not world23.enabled():
                raise Fault("world_format", tr("Unknown partition format"))
            doc = world23.load_world()
        else:
            doc = json.loads(source.read_text(encoding="utf-8"), parse_constant=_invalid_constant)
    except (ValueError, OSError, RecursionError) as err:
        raise Fault("scene_invalid", str(err), source=str(source)) from err
    parsed = time.perf_counter()
    validate_scene(doc)
    if timings is not None:
        timings.update(read_parse_ms=round((parsed-started)*1000,3),
                       validate_ms=round((time.perf_counter()-parsed)*1000,3))
    return doc


def _invalid_constant(token):
    raise ValueError("invalid numeric constant " + token)


def validate_scene(doc):
    """Apply identical invariants to disk reads, previews and final commits."""
    try:
        if not isinstance(doc, dict) or type(doc.get("revision")) is not int or not isinstance(doc.get("history"), list):
            raise ValueError("invalid scene revision or history")
        if not isinstance(doc.get("entities"), list) or len(doc["entities"]) > 1_000_000:
            raise ValueError("invalid entity list")
        if not all(isinstance(doc.get(k), str) and doc[k] for k in ("name", "id")):
            raise ValueError("invalid scene identity")
        if doc["schema_version"] != 1:
            raise ValueError("unsupported schema_version")
        environment = doc.get("environment", {})
        if not isinstance(environment, dict):
            raise ValueError("invalid environment")
        for field, value in environment.items():
            if field not in ENV_DEFAULTS or not valid_environment_value(field, value):
                raise ValueError("invalid environment field: " + field)
        if not isinstance(doc.get("cameras"), list) or not doc["cameras"] or not all(valid_camera_spec(c) for c in doc["cameras"]):
            raise ValueError("invalid cameras")
        cam_ids = [c["id"] for c in doc["cameras"]]
        if len(set(cam_ids)) != len(cam_ids):
            raise ValueError("camera IDs must be unique")
        if doc.get("world_id"):
            from . import world23
            world23.validate_identity(doc)
        for entity in doc["entities"]:
            kind = entity["kind"]
            if "appearance_seed" in entity and (type(entity["appearance_seed"]) is not int or not 0 < entity["appearance_seed"] <= 0xffffffff):
                raise ValueError("invalid appearance seed")
            if "layer" in entity and (type(entity["layer"]) is not int or not -32 <= entity["layer"] <= 32):
                raise ValueError("invalid world layer")
            if "decorations" in entity:
                instances = entity["decorations"]
                if (entity.get("parent") or entity.get("physics", {}).get("body", "static") != "static"
                        or not isinstance(instances,list) or len(instances)>1_000_000 or
                        not all(isinstance(t,list) and len(t)==5 and all(finite_number(v) and abs(v)<=1e6 for v in t)
                                and t[4]>0 for t in instances)):
                    raise ValueError("invalid decoration batch")
            if kind == "library" and entity.get("asset", {}).get("category") == "model":
                asset = entity["asset"]
                sha = asset["id"][6:]
                if not re.fullmatch("model[.][a-f0-9]{64}", asset["id"]) or asset.get("file") != "Models/" + sha + ".glb" or asset.get("sha256") != sha:
                    raise ValueError("invalid model reference for " + entity["id"])
                from . import model_sources
                model_sources.validate_binding(asset)
            if "physics" in entity:
                if not isinstance(entity["physics"], dict):
                    raise ValueError("invalid physics for " + entity["id"])
                if kind == "primitive":
                    body = entity["physics"].get("body", "static")
                    if body not in ("static", "rigid"):
                        raise ValueError("invalid primitive body for " + entity["id"])
                    if "mass_kg" in entity["physics"] and not valid_body_value(kind, "mass_kg", entity["physics"]["mass_kg"]):
                        raise ValueError("invalid primitive mass_kg for " + entity["id"])
                elif not body_defaults(kind) or not all(valid_body_value(kind, k, v) for k, v in entity["physics"].items()):
                    raise ValueError("invalid surface physics for " + entity["id"])
            if "water" in entity and (
                kind != "water"
                or not isinstance(entity["water"], dict)
                or not all(valid_water_value(k, v) for k, v in entity["water"].items())
            ):
                raise ValueError("invalid water settings for " + entity["id"])
            if not all(isinstance(entity[key], str) and entity[key] for key in ("id", "name", "kind")):
                raise ValueError("invalid entity identity")
            if not isinstance(entity["at"], list) or len(entity["at"]) != 2 or not all(finite_number(n) and abs(n) <= 1e6 for n in entity["at"]):
                raise ValueError("entity placement requires finite X and Z")
            if "at_y" in entity and not (finite_number(entity["at_y"]) and abs(entity["at_y"]) <= 1e6):
                raise ValueError("invalid at_y for " + entity["id"])
            if not valid_offset(entity.get("offset_m", [0, 0, 0])):
                raise ValueError("invalid world offset for " + entity["id"])
            if "rotation_deg" in entity and not valid_rotation(entity["rotation_deg"]):
                raise ValueError("invalid rotation_deg for " + entity["id"])
            if "scale" in entity and not valid_scale(entity["scale"]):
                raise ValueError("invalid scale for " + entity["id"])
            if "visible" in entity and type(entity["visible"]) is not bool:
                raise ValueError("invalid visible flag for " + entity["id"])
            if "parent" in entity and entity["parent"] is not None and not isinstance(entity["parent"], str):
                raise ValueError("invalid parent for " + entity["id"])
            if "collision" in entity:
                col = entity["collision"]
                if not isinstance(col, dict) or col.get("mode") not in COLLISION_MODES:
                    raise ValueError("invalid collision for " + entity["id"])
            if kind == "primitive":
                prim = entity.get("primitive")
                if not isinstance(prim, dict) or prim.get("shape") not in PRIMITIVE_SHAPES:
                    raise ValueError("invalid primitive spec for " + entity["id"])
                if prim["shape"] in ("box", "plane", "ramp"):
                    size = prim.get("size_m")
                    if not valid_vec3(size, 0, 1e6) or min(size[0], size[2]) <= 0 or (prim["shape"] != "plane" and size[1] <= 0):
                        raise ValueError("invalid primitive dimensions for " + entity["id"])
                elif not finite_number(prim.get("radius_m")) or not 0 < prim["radius_m"] <= 1e6:
                    raise ValueError("invalid primitive radius for " + entity["id"])
                elif prim["shape"] in ("capsule", "cylinder") and (not finite_number(prim.get("height_m")) or not 0 < prim["height_m"] <= 1e6 or
                        (prim["shape"] == "capsule" and prim["height_m"] < 2 * prim["radius_m"])):
                    raise ValueError("invalid primitive height for " + entity["id"])
            if kind == "light":
                lgt = entity.get("light")
                if not isinstance(lgt, dict) or lgt.get("type", "omni") not in LIGHT_TYPES:
                    raise ValueError("invalid light spec for " + entity["id"])
            if kind == "path":
                ps = entity.get("path")
                if not isinstance(ps, dict) or not isinstance(ps.get("points_xz"), list) or len(ps["points_xz"]) < 2:
                    raise ValueError("invalid path spec for " + entity["id"])
            if "terrain" in entity:
                ts = entity["terrain"]
                if not isinstance(ts, dict) or not isinstance(ts.get("stamps", []), list):
                    raise ValueError("invalid terrain spec for " + entity["id"])
            if not isinstance(entity["tags"], list) or not all(isinstance(tag, str) for tag in entity["tags"]):
                raise ValueError("invalid entity tags")
            mat = entity["material"]
            if not valid_color(mat["base_color"]):
                raise ValueError("invalid base_color for " + entity["id"])
            roughness = mat["roughness"]
            if not finite_number(roughness) or not 0 <= roughness <= 1:
                raise ValueError("invalid roughness for " + entity["id"])
            if "metallic" in mat and (not finite_number(mat["metallic"]) or not 0 <= mat["metallic"] <= 1):
                raise ValueError("invalid metallic for " + entity["id"])
            if "emission_color" in mat and not valid_color(mat["emission_color"]):
                raise ValueError("invalid emission_color for " + entity["id"])
            if "emission_energy" in mat and (not finite_number(mat["emission_energy"]) or not 0 <= mat["emission_energy"] <= 16):
                raise ValueError("invalid emission_energy for " + entity["id"])
        ids = [e["id"] for e in doc["entities"]]
        codes = [e["pick_code"] for e in doc["entities"]]
        if ENV_ID in ids or len(set(ids)) != len(ids) or len(set(codes)) != len(codes) or any(type(c) is not int or not 1 <= c <= 0xffffffff for c in codes):
            raise ValueError("entity IDs and 32-bit pick codes must be unique and nonzero")
        check_parent_cycles({e["id"]: e for e in doc["entities"]})
        if doc["revision"] != len(doc["history"]):
            raise ValueError("revision and transaction history disagree")
        return doc
    except (OSError, KeyError, TypeError, ValueError, OverflowError, AttributeError) as err:
        raise Fault("scene_invalid", str(err), source=str(workspace.SOURCE)) from err


def _script_files(scripts):
    result = {}
    for rec in scripts:
        name = rec.get("file")
        if not isinstance(name, str) or not re.fullmatch(r"Scripts/[A-Za-z0-9_.-]+[.]js", name):
            raise Fault("script_path_invalid", tr("Save JS files inside the project Scripts folder"), file=name)
        if name.casefold() in result:
            raise Fault("script_path_conflict", tr("Multiple scripts mapped to one file"), file=name)
        result[name.casefold()] = (workspace.ROOT / name, rec["code"].encode("utf8"))
    return result


def _write_script(dest, data):
    if data is None:
        dest.unlink(missing_ok=True)
        return
    dest.parent.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
            os.replace(tmp, dest)
        finally:
            tmp.unlink(missing_ok=True)


@contextmanager
def _script_transaction(old_scripts, new_scripts, preview=False, next_hash=None):
    # The scene contains the source. Only touch mirrors owned by this transaction.
    old = _script_files(old_scripts)
    new = _script_files(new_scripts)
    edits = []
    for key in sorted(old.keys() | new.keys()):
        if old.get(key) == new.get(key):
            continue
        dest = (new.get(key) or old[key])[0]
        if dest.is_symlink() or dest.parent.is_symlink() or dest.resolve() != dest:
            raise Fault("script_path_invalid", tr("Symlinks forbidden in script paths"), file=dest.name)
        if key in old and key in new and old[key][0] != dest:
            raise Fault("script_path_conflict", tr("Script filenames differ only in case"), file=dest.name)
        previous = old.get(key, (None, None))[1]
        wanted = new.get(key, (None, None))[1]
        if dest.exists() and (not dest.is_file() or dest.stat().st_size > 1024 * 1024):
            raise Fault("script_modified", tr("Cannot safely replace existing file"), file=dest.name)
        actual = dest.read_bytes() if dest.exists() else None
        if actual == wanted:
            continue
        if actual is not None and actual != previous:
            raise Fault("script_modified", tr("Script changed externally. Original preserved. Edit canceled."), file=dest.name)
        edits.append((dest, wanted, actual))
    applied = []
    recorded = bool(edits and not preview and next_hash)
    if recorded:
        _prepare_recovery(edits,next_hash)
    try:
        if not preview:
            for dest, wanted, actual in edits:
                _write_script(dest, wanted)
                applied.append((dest, actual))
            if edits:
                _sync_dir(workspace.ROOT/"Scripts")
        yield
    except BaseException:
        if recorded:
            _recover_if_needed()
        else:
            for dest, actual in reversed(applied):
                _write_script(dest, actual)
        raise
    else:
        if recorded:
            _journal().unlink()
            _sync_dir(workspace.SOURCE.parent)


def save(doc, old_scripts):
    if workspace.PROJECT.get("world") and workspace.SOURCE == workspace.DEFAULT_SCENE:
        from . import world23
        return world23.save_world(doc, old_scripts)
    source = workspace.SOURCE
    fd, tmp = tempfile.mkstemp(prefix=".station-", dir=source.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            os.fchmod(fd, source.stat().st_mode & 0o777)
            json.dump(doc, out, indent=2, ensure_ascii=False, allow_nan=False)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        new_scripts = doc.get("gameplay", {}).get("scripts", [])
        next_hash = hashlib.sha256(Path(tmp).read_bytes()).hexdigest() if old_scripts != new_scripts else None
        with _script_transaction(old_scripts, new_scripts, next_hash=next_hash):
            os.replace(tmp, source)
            if next_hash:
                _sync_dir(source.parent)
    finally:
        Path(tmp).unlink(missing_ok=True)


def allowed_fields_for(entity):
    kind = entity["kind"]
    fields = list(ENTITY_FIELDS)
    if kind == "water":
        fields.extend(WATER_FIELDS)
    if contact_defaults(kind):
        fields.extend(FRICTION_FIELDS)
    if kind == "crate":
        fields.append(MASS_FIELD)
        fields.extend(PHYSICS_EXTRA_FIELDS)
    if kind == "primitive":
        fields.extend(COLLISION_FIELDS)
        if entity.get("physics", {}).get("body") == "rigid":
            fields.append(MASS_FIELD)
            fields.extend(PHYSICS_EXTRA_FIELDS)
    if kind == "library":
        fields.extend(COLLISION_FIELDS)
    if kind == "light":
        fields.extend(LIGHT_FIELDS)
    if kind == "path":
        fields.extend((*COLLISION_FIELDS, *PATH_FIELDS))
    if kind == "player":
        fields.extend(PLAYER_FIELDS)
    return fields


def entry_info(entity, index):
    x, z = entity["at"]
    offset = entity.get("offset_m", [0, 0, 0])
    rotation = effective_rotation(entity)
    scale = effective_scale(entity)
    material = dict(entity["material"])
    info = {k: entity[k] for k in ("id", "name", "kind", "tags", "pick_code")} | {
        "material": material,
        "position_xz_m": [x + offset[0], z + offset[2]],
        "transform": {
            "offset_m": offset,
            "rotation_deg": rotation,
            "scale": scale,
        },
        "visible": entity.get("visible", True),
        "parent": entity.get("parent"),
        "editable_fields": allowed_fields_for(entity),
        "source_file": str(workspace.SOURCE),
        "source_pointer": f"/entities/{index}",
    }
    if "at_y" in entity:
        info["position_xyz_m"] = [x + offset[0], float(entity["at_y"]) + offset[1], z + offset[2]]
    if entity["kind"] in ("grass", "pennant") or (entity["kind"] == "sails" and entity.get("building_model")):
        info["tags"] = list(dict.fromkeys([*info["tags"], "wind"]))
        info["wind_driver"] = ENV_ID
    if entity["kind"] == "water":
        info["water"] = {**WATER_DEFAULTS, **entity.get("water", {})}
    if entity["kind"] in CONTACT["kinds"]:
        info["physics"] = {
            "profile": CONTACT["kinds"][entity["kind"]],
            **contact_defaults(entity["kind"]),
            **entity.get("physics", {}),
        }
    if entity["kind"] == "crate":
        info["physics"] = {"body": "rigid", "mass_kg": CRATE_MASS_KG, **entity.get("physics", {})}
    if entity["kind"] == "primitive":
        info["primitive"] = copy.deepcopy(entity["primitive"])
        info["collision"] = {"mode": effective_collision(entity)}
        if "physics" in entity:
            info["physics"] = copy.deepcopy(entity["physics"])
    if entity["kind"] == "library":
        info["collision"] = {"mode": effective_collision(entity)}
    if entity["kind"] == "light":
        info["light"] = {**LIGHT_DEFAULTS, **entity.get("light", {})}
    if entity["kind"] == "path":
        info["path"] = copy.deepcopy(entity["path"])
        info["collision"] = {"mode": effective_collision(entity)}
    if entity["kind"] == "player":
        info["player"] = {**PLAYER_DEFAULTS, **entity.get("player", {})}
    if "terrain" in entity:
        info["terrain"] = copy.deepcopy(entity["terrain"])
    if entity.get("components"):
        info["components"] = copy.deepcopy(entity["components"])
    info["art_slots"] = art_slots(entity["kind"], entity["id"])
    if "height" in entity:
        info["height_m"] = entity["height"]
    for prop in ("asset", *ART_SLOTS.values()):
        if prop in entity:
            info[prop] = entity[prop]
    info.update({k:entity[k] for k in ("guid","appearance_seed","layer","cell_id","cell_revision") if k in entity})
    return info


def environment_info(doc):
    settings = environment_settings(doc)
    return {
        "id": ENV_ID,
        "name": "Valley weather, light and wind",
        "kind": "environment",
        "tags": ["weather", "rain", "lighting", "sky", "wind", "fog", "Weather", "Rainfall", "Intensity", tr("Light"), "Wind", "Fog"],
        **settings,
        "art_slots": ["rain_sound"],
        **({"rain_sound": doc["rain_sound"]} if "rain_sound" in doc else {}),
        "target_rain_intensity": settings["rain_intensity"] if settings["weather"] == "rain" else 0.0,
        "editable_fields": list(ENV_DEFAULTS),
        "source_file": str(workspace.SOURCE),
        "source_pointer": "/environment",
    }


def query(params):
    doc = load()
    items = []
    entries = [entry_info(e, i) for i, e in enumerate(doc["entities"])]
    parent_filter = params.get("parent")
    visible_filter = params.get("visible")
    for entity in [*entries, environment_info(doc)]:
        if any(entity[k] != params[k] for k in ("id", "kind") if k in params):
            continue
        if parent_filter is not None and entity.get("parent") != parent_filter:
            continue
        if visible_filter is not None and entity.get("visible", True) != visible_filter:
            continue
        if "tag" in params and params["tag"] not in entity["tags"]:
            continue
        text = " ".join([entity["id"], entity["name"], entity["kind"], *entity["tags"]])
        if params.get("text", "").casefold() not in text.casefold():
            continue
        items.append(entity)
    start = params.get("offset", 0)
    limit = params.get("limit", 24)
    return {
        "scene": doc["id"],
        "revision": doc["revision"],
        "total": len(items),
        "items": items[start : start + limit],
        "editable_fields": list(EDITABLE),
    }


def corrected_material(field, value):
    if field in ("material.base_color", "material.emission_color"):
        if valid_color(value):
            return value.upper()
        raise Fault("invalid_value", tr("Use #RRGGBB colors"), field=field, expected="#RRGGBB", actual=value)
    if field in ("material.roughness", "material.metallic"):
        if finite_number(value) and 0 <= value <= 1:
            return float(value)
        raise Fault("invalid_value", tr("Material range is 0–1"), field=field, expected="number in [0,1]", actual=value)
    if field == "material.emission_energy":
        if finite_number(value) and 0 <= value <= 16:
            return float(value)
        raise Fault("invalid_value", tr("Emission range is 0–16"), field=field, expected="number in [0,16]", actual=value)
    raise Fault("invalid_value", tr("Unknown material field"), field=field)


def allocate_pick_code(entities_map):
    used = {e["pick_code"] for e in entities_map.values()}
    code = next((n for n in range(1, len(used)+2) if n not in used), None)
    if code is None or len(used) >= 1_000_000:
        raise Fault("scene_full", tr("Entity picking limit reached (one million)"), hint=tr("Use remove_entity to free unused IDs."))
    return code


def camera_change(doc, cam_id, value):
    cams = doc["cameras"]
    index = next((i for i, c in enumerate(cams) if c["id"] == cam_id), None)
    previous = {"index": index, "camera": copy.deepcopy(cams[index])} if index is not None else None
    if index is not None:
        cams.pop(index)
    if value is not None:
        insert_at = min(value["index"], len(cams))
        cams.insert(insert_at, copy.deepcopy(value["camera"]))
    return [] if previous == value else [{"id": cam_id, "field": "$camera", "before": previous, "after": value}]


def build_material_dict(raw=None, default_color="#C8C4B8", default_roughness=0.78):
    raw = raw or {}
    mat = {
        "base_color": corrected_material("material.base_color", raw.get("base_color", default_color)),
        "roughness": corrected_material("material.roughness", raw.get("roughness", default_roughness)),
    }
    for key, default in MATERIAL_DEFAULTS.items():
        if key in raw:
            val = corrected_material("material." + key, raw[key])
            if val != default:
                mat[key] = val
    return mat


def _apply_optional_placement(item, op, entities):
    if "at_xyz" in op:
        x, y, z = op["at_xyz"]
        item["at"] = [float(x), float(z)]
        item["at_y"] = float(y)
    else:
        x, z = op.get("at_xz", [0.0, 0.0])
        item["at"] = [float(x), float(z)]
    if "rotation_deg" in op:
        rot = [float(v) if v else 0.0 for v in op["rotation_deg"]]
        if not valid_rotation(rot):
            raise Fault("invalid_value", tr("Provide three finite rotation angles"), field="rotation_deg")
        if any(rot):
            item["rotation_deg"] = rot
    if "scale" in op:
        sc = [float(v) for v in op["scale"]]
        if not valid_scale(sc):
            raise Fault("invalid_value", tr("Axis scale must be 0.01–100"), field="scale")
        if sc != [1.0, 1.0, 1.0]:
            item["scale"] = sc
    if op.get("visible") is False:
        item["visible"] = False
    if op.get("parent") is not None:
        pid = op["parent"]
        if pid not in entities:
            raise Fault(
                "entity_missing",
                tr("Parent missing"),
                id=pid,
                suggestions=suggest_ids(pid, list(entities)),
                hint=tr("Create the parent or check its ID."),
            )
        item["parent"] = pid


def to_local(record, vector, point=False):
    """Solve Mx=v using the parent world basis, including non-uniform scale and shear."""
    m = record.get("world_matrix")
    if not m:
        raise Fault("runtime_outdated", tr("Rebuild native runtime for hierarchy support"))
    a, b, c = m[0:3], m[4:7], m[8:11]
    def determinant(u, v, w):
        return sum(u[i] * (v[(i+1)%3]*w[(i+2)%3] - v[(i+2)%3]*w[(i+1)%3]) for i in range(3))
    det = determinant(a, b, c)
    if abs(det) < 1e-15:
        raise Fault("singular_transform", tr("Singular parent transform"), id=record["id"])
    d = [vector[i] - (m[i+12] if point else 0) for i in range(3)]
    return [determinant(d,b,c)/det, determinant(a,d,c)/det, determinant(a,b,d)/det]


def apply_changes(doc, operations):
    entities = {entry["id"]: entry for entry in doc["entities"]}
    changes = []
    seen = set()
    for op in operations:
        kind_op = op["op"]
        if kind_op == "camera_set":
            cid = op["id"]
            if not valid_entity_id(cid):
                raise Fault("invalid_camera_id", tr("Invalid camera ID"), id=cid)
            if ("$camera", cid) in seen:
                raise Fault("duplicate_field", tr("Duplicate camera assignment"), id=cid)
            seen.add(("$camera", cid))
            existing_index = next((i for i, c in enumerate(doc["cameras"]) if c["id"] == cid), None)
            existing = doc["cameras"][existing_index] if existing_index is not None else {}
            cam = {
                "id": cid,
                "name": op.get("name", existing.get("name", cid)),
                "position": [float(v) for v in op["position"]],
                "target": [float(v) for v in op["target"]],
                "fov": float(op.get("fov", existing.get("fov", 50.0))),
            }
            if "layer" in existing:
                cam["layer"] = existing["layer"]
            if cam["position"] == cam["target"]:
                raise Fault("invalid_value", tr("Eye and target must differ"), id=cid)
            idx = existing_index if existing_index is not None else len(doc["cameras"])
            changes.extend(camera_change(doc, cid, {"index": idx, "camera": cam}))
            continue

        if kind_op == "camera_remove":
            cid = op["id"]
            existing_index = next((i for i, c in enumerate(doc["cameras"]) if c["id"] == cid), None)
            if existing_index is None:
                raise Fault(
                    "camera_missing",
                    tr("Custom camera missing"),
                    id=cid,
                    available=[c["id"] for c in doc["cameras"]],
                    hint=tr("Remove only cameras in the scene cameras list."),
                )
            if len(doc["cameras"]) <= 1:
                raise Fault("camera_required", tr("Keep at least one camera"), id=cid)
            changes.extend(camera_change(doc, cid, None))
            continue

        if kind_op == "gameplay_set":
            from . import logic
            mode = op.get("mode", "merge")
            if mode == "clear":
                changes.extend(asset_change(doc, "$gameplay", "$gameplay", None))
                continue
            gp = logic.default_gameplay() if mode == "replace" else logic.gameplay_of(doc)
            if "variables" in op:
                for k, v in op["variables"].items():
                    if not isinstance(k, str) or not k or type(v) not in (bool, int, float, str):
                        raise Fault("invalid_value", tr("Use a nonempty variable name and bool, number or string value"), var=str(k))
                    gp["variables"][k] = v
            if "hud" in op:
                h = op["hud"]
                if "objective" in h:
                    gp["hud"]["objective"] = str(h["objective"])
                if "counters" in h:
                    gp["hud"]["counters"] = copy.deepcopy(h["counters"])
            cleaned = _normalize_gameplay(gp)
            changes.extend(asset_change(doc, "$gameplay", "$gameplay", cleaned))
            continue

        if kind_op == "rule_set":
            from . import library, logic
            rule = copy.deepcopy(op["rule"])
            rid = rule.get("id", "")
            if not valid_entity_id(rid):
                raise Fault("invalid_value", tr("Invalid rule ID"), id=rid)
            for act in rule.get("do", []):
                if act.get("action") in ("play_sfx", "spawn_vfx") and act.get("asset"):
                    b = library.binding(act["asset"])
                    act["file"] = b["file"]
            gp = logic.gameplay_of(doc)
            rules = gp["rules"]
            idx = next((i for i, r in enumerate(rules) if r.get("id") == rid), None)
            if idx is not None:
                rules[idx] = rule
            else:
                rules.append(rule)
            changes.extend(asset_change(doc, "$gameplay", "$gameplay", _normalize_gameplay(gp)))
            continue

        if kind_op == "rule_remove":
            from . import logic
            rid = op["rule_id"]
            gp = logic.gameplay_of(doc)
            before_n = len(gp["rules"])
            gp["rules"] = [r for r in gp["rules"] if r.get("id") != rid]
            if len(gp["rules"]) == before_n:
                raise Fault("rule_missing", tr("Rule missing"), rule_id=rid)
            changes.extend(asset_change(doc, "$gameplay", "$gameplay", _normalize_gameplay(gp)))
            continue

        if kind_op == "script_set":
            from . import logic
            sid = op["id"]
            if not valid_entity_id(sid):
                raise Fault("invalid_value", tr("Invalid script ID"), id=sid)
            if op.get("entity") and op["entity"] not in entities:
                raise Fault("entity_missing", tr("Script target missing"), id=op["entity"], suggestions=suggest_ids(op["entity"], list(entities)))
            code = op["code"]
            safe_name = sid.replace(".", "_") + ".js"
            logic.validate_script_source(code, safe_name)
            rec = {
                "id": sid,
                "file": f"Scripts/{safe_name}",
                "enabled": bool(op.get("enabled", True)),
                "sha256": hashlib.sha256(code.encode("utf-8")).hexdigest(),
                "code": code,
            }
            if op.get("entity"):
                rec["entity"] = op["entity"]
            gp = logic.gameplay_of(doc)
            scripts = gp["scripts"]
            idx = next((i for i, s in enumerate(scripts) if s.get("id") == sid), None)
            if idx is not None:
                scripts[idx] = rec
            else:
                scripts.append(rec)
            changes.extend(asset_change(doc, "$gameplay", "$gameplay", _normalize_gameplay(gp)))
            continue

        if kind_op == "script_remove":
            from . import logic
            sid = op["id"]
            gp = logic.gameplay_of(doc)
            before_n = len(gp["scripts"])
            gp["scripts"] = [s for s in gp["scripts"] if s.get("id") != sid]
            if len(gp["scripts"]) == before_n:
                raise Fault("script_missing", tr("Custom script missing"), id=sid)
            changes.extend(asset_change(doc, "$gameplay", "$gameplay", _normalize_gameplay(gp)))
            continue

        eid = op["id"]

        if kind_op in ("replace_model", "model_lock"):
            from . import model_sources
            changes.extend(model_sources.apply(doc, op))
            continue

        if kind_op == "component_set":
            from . import library, logic
            if eid not in entities:
                raise Fault("entity_missing", tr("Entity missing from scene"), id=eid, suggestions=suggest_ids(eid, list(entities)))
            comp = copy.deepcopy(op["component"])
            ctype = comp.get("type")
            if ctype not in logic.COMPONENT_TYPES:
                raise Fault("invalid_value", tr("Unknown component"), type=ctype, expected=list(logic.COMPONENT_TYPES))
            for slot in ("sfx", "vfx", "asset"):
                if comp.get(slot):
                    b = library.binding(comp[slot])
                    comp[slot + "_file"] = b["file"]
            comps = copy.deepcopy(entities[eid].get("components", []))
            cid = comp.get("id")
            idx = next((i for i, c in enumerate(comps) if (cid and c.get("id") == cid) or (not cid and c.get("type") == ctype)), None)
            if idx is not None:
                comps[idx] = comp
            else:
                comps.append(comp)
            changes.extend(asset_change(doc, eid, "$components", comps))
            continue

        if kind_op == "component_remove":
            if eid not in entities:
                raise Fault("entity_missing", tr("Entity missing from scene"), id=eid, suggestions=suggest_ids(eid, list(entities)))
            comps = copy.deepcopy(entities[eid].get("components", []))
            ctype = op.get("component_type")
            new_comps = [] if not ctype else [c for c in comps if c.get("type") != ctype]
            if len(new_comps) == len(comps):
                raise Fault("component_missing", tr("Component missing from entity"), id=eid, component_type=ctype)
            changes.extend(asset_change(doc, eid, "$components", new_comps or None))
            continue

        if kind_op == "terrain_sculpt":
            target_id = op.get("id", "ground")
            if target_id not in entities or entities[target_id]["kind"] != "blank_ground":
                raise Fault(
                    "invalid_terrain_target",
                    tr("terrain_sculpt requires blank_ground"),
                    id=target_id,
                    hint=tr("Use id='ground' in blank or sandbox projects."),
                )
            host = entities[target_id]
            mode = op.get("mode", "append")
            if mode == "clear":
                changes.extend(asset_change(doc, target_id, "$terrain", None))
                continue
            prev_spec = copy.deepcopy(host.get("terrain") or {"size_m": [80.0, 80.0], "resolution": 80, "base_y_m": 0.0, "stamps": []})
            if "size_m" in op:
                sz = [float(op["size_m"][0]), float(op["size_m"][1])]
                if not (10.0 <= sz[0] <= 400.0 and 10.0 <= sz[1] <= 400.0):
                    raise Fault("invalid_value", tr("Terrain sides must be 10–400 m"), field="size_m")
                prev_spec["size_m"] = sz
            if "resolution" in op:
                prev_spec["resolution"] = int(op["resolution"])
            if "base_y_m" in op:
                prev_spec["base_y_m"] = float(op["base_y_m"])
            new_stamps = []
            for s in op.get("stamps", []):
                stype = s.get("type")
                if stype not in terrain.STAMP_TYPES:
                    raise Fault("invalid_value", tr("Unsupported brush"), expected=list(terrain.STAMP_TYPES), actual=stype)
                if stype in ("hill", "plateau", "basin", "flatten") and "center_xz" not in s:
                    raise Fault("invalid_params", tr("Brush {0} needs center_xz", f"{stype}"))
                if stype in ("ridge", "valley", "flatten_path") and len(s.get("points_xz", [])) < 2:
                    raise Fault("invalid_params", tr("Brush {0} needs at least two points_xz", f"{stype}"))
                new_stamps.append(copy.deepcopy(s))
            if mode == "replace":
                prev_spec["stamps"] = new_stamps
            else:
                prev_spec["stamps"] = [*prev_spec.get("stamps", []), *new_stamps]
            changes.extend(asset_change(doc, target_id, "$terrain", prev_spec))
            continue

        if kind_op == "update_path":
            host = entities.get(eid)
            if not host or host["kind"] != "path":
                raise Fault("invalid_path", tr("Choose an existing road"), id=eid)
            spec = copy.deepcopy(host["path"])
            spec.update({k: copy.deepcopy(op[k]) for k in ("points_xz","width_m","subdivide_m","elevation_offset_m") if k in op})
            pts = spec["points_xz"]
            if any(math.dist(a,b) < 0.001 for a,b in zip(pts,pts[1:])):
                raise Fault("invalid_path", tr("Adjacent points must differ"), id=eid)
            changes.extend(asset_change(doc, eid, "$path", spec))
            continue

        if kind_op == "add_path":
            if eid in entities or eid == ENV_ID or not valid_entity_id(eid):
                raise Fault("invalid_entity_id", tr("Use an unused road ID"), id=eid)
            pts = [[float(p[0]), float(p[1])] for p in op["points_xz"]]
            if len(pts) < 2:
                raise Fault("invalid_params", tr("add_path needs at least two points"))
            code = allocate_pick_code(entities)
            item = {
                "id": eid,
                "kind": "path",
                "name": op.get("name", "Road ({0})".format(f"{eid}")),
                "at": [0.0, 0.0],
                "pick_code": code,
                "tags": list(dict.fromkeys(["path", "walkable", *op.get("tags", [])])),
                "path": {
                    "points_xz": pts,
                    "width_m": float(op.get("width_m", 2.4)),
                    "elevation_offset_m": float(op.get("elevation_offset_m", 0.045)),
                    "subdivide_m": float(op.get("subdivide_m", 0.6)),
                },
                "material": build_material_dict(op.get("material"), default_color="#C4A87C", default_roughness=0.88),
                "collision": {"mode": op.get("collision", "auto")},
            }
            if op.get("visible") is False:
                item["visible"] = False
            changes.extend(asset_change(doc, eid, "$entity", {"index": len(doc["entities"]), "entity": item}))
            entities[eid] = doc["entities"][-1]
            continue

        if kind_op == "add_player":
            existing_player = next((e["id"] for e in doc["entities"] if e["kind"] in ("player", "traveler")), None)
            if existing_player:
                raise Fault(
                    "player_exists",
                    tr("Player already exists"),
                    existing_id=existing_player,
                    hint=tr("Edit {0} or remove it before adding another player.", f"{existing_player}"),
                )
            if eid in entities or eid == ENV_ID or not valid_entity_id(eid):
                raise Fault("invalid_entity_id", tr("Use an unused player ID"), id=eid)
            code = allocate_pick_code(entities)
            item = {
                "id": eid,
                "kind": "player",
                "name": op.get("name", "Player"),
                "pick_code": code,
                "tags": list(dict.fromkeys(["player", "actor", *op.get("tags", [])])),
                "material": build_material_dict(op.get("material"), default_color="#5B8E7D", default_roughness=0.72),
                "player": {
                    "move_speed_mps": float(op.get("move_speed_mps", PLAYER_DEFAULTS["move_speed_mps"])),
                    "sprint_speed_mps": float(op.get("sprint_speed_mps", PLAYER_DEFAULTS["sprint_speed_mps"])),
                    "jump_speed_mps": float(op.get("jump_speed_mps", PLAYER_DEFAULTS["jump_speed_mps"])),
                    "use_mannequin": False if op.get("avatar") else bool(op.get("use_mannequin", True)),
                    **({"avatar":op["avatar"]} if op.get("avatar") else {}),
                    **({"max_hp": float(op["max_hp"])} if "max_hp" in op else {}),
                    **({"equip_weapons": bool(op["equip_weapons"])} if "equip_weapons" in op else {}),
                },
            }
            _apply_optional_placement(item, op, entities)
            changes.extend(asset_change(doc, eid, "$entity", {"index": len(doc["entities"]), "entity": item}))
            entities[eid] = doc["entities"][-1]
            continue

        if kind_op == "add_crate":
            if eid in entities or eid == ENV_ID or not valid_entity_id(eid):
                raise Fault("invalid_entity_id", tr("Use an unused crate ID"), id=eid)
            code = allocate_pick_code(entities)
            item = {
                "id": eid,
                "kind": "crate",
                "name": op.get("name", "Crate"),
                "at": [float(op["at_xz"][0]), float(op["at_xz"][1])],
                "pick_code": code,
                "tags": ["cargo", "pushable", "Crate"],
                "material": {"base_color": "#B68B55", "roughness": 0.82},
            }
            if op.get("mass_kg", CRATE_MASS_KG) != CRATE_MASS_KG:
                item["physics"] = {"mass_kg": float(op["mass_kg"])}
            changes.extend(asset_change(doc, eid, "$entity", {"index": len(doc["entities"]), "entity": item}))
            entities[eid] = doc["entities"][-1]
            continue

        if kind_op == "add_primitive":
            if eid in entities or eid == ENV_ID or not valid_entity_id(eid):
                raise Fault("invalid_entity_id", tr("Use an unused primitive ID"), id=eid)
            if "at_xz" not in op and "at_xyz" not in op:
                raise Fault("invalid_params", tr("add_primitive needs at_xz or at_xyz"), id=eid)
            shape = op["shape"]
            prim = {"shape": shape, "anchor": op.get("anchor", "bottom")}
            if shape in ("box", "ramp", "plane"):
                size = [float(v) for v in op.get("size_m", [1.0, 1.0, 1.0] if shape != "plane" else [4.0, 0.0, 4.0])]
                if shape != "plane" and any(v <= 0 for v in size):
                    raise Fault("invalid_value", tr("All dimensions must be positive"), field="size_m", actual=size)
                if shape == "plane" and (size[0] <= 0 or size[2] <= 0):
                    raise Fault("invalid_value", tr("Plane X and Z must be positive"), field="size_m", actual=size)
                prim["size_m"] = size
            elif shape == "sphere":
                prim["radius_m"] = float(op.get("radius_m", 0.5))
            elif shape in ("cylinder", "capsule"):
                prim["radius_m"] = float(op.get("radius_m", 0.5))
                prim["height_m"] = float(op.get("height_m", 1.5))
                if shape == "capsule" and prim["height_m"] < prim["radius_m"] * 2.0:
                    raise Fault("invalid_value", tr("Capsule height must be at least twice its radius"), field="height_m")
            code = allocate_pick_code(entities)
            item = {
                "id": eid,
                "kind": "primitive",
                "name": op.get("name", f"{shape} ({eid})"),
                "pick_code": code,
                "tags": list(dict.fromkeys(["primitive", shape, *op.get("tags", [])])),
                "primitive": prim,
                "material": build_material_dict(op.get("material")),
                "collision": {"mode": op.get("collision", "auto")},
            }
            _apply_optional_placement(item, op, entities)
            body = op.get("body", "static")
            if body == "rigid":
                phys = {"body": "rigid", "mass_kg": float(op.get("mass_kg", 10.0))}
                if "physics_material" in op:
                    if op["physics_material"] not in PHYSICS_MATERIALS:
                        raise Fault("invalid_value", tr("Unknown physics material"), field="physics_material", expected=list(PHYSICS_MATERIALS))
                    phys["material"] = op["physics_material"]
                if "restitution" in op:
                    phys["restitution"] = float(op["restitution"])
                if "buoyancy_scale" in op:
                    phys["buoyancy_scale"] = float(op["buoyancy_scale"])
                if "drag" in op:
                    phys["drag"] = float(op["drag"])
                if "density_ratio" in op:
                    phys["density_ratio"] = float(op["density_ratio"])
                if "gravity_scale" in op:
                    phys["gravity_scale"] = float(op["gravity_scale"])
                if "linear_velocity_mps" in op:
                    phys["linear_velocity_mps"] = [float(v) for v in op["linear_velocity_mps"]]
                if "com_offset_m" in op:
                    phys["com_offset_m"] = [float(v) for v in op["com_offset_m"]]
                item["physics"] = phys
            changes.extend(asset_change(doc, eid, "$entity", {"index": len(doc["entities"]), "entity": item}))
            entities[eid] = doc["entities"][-1]
            continue

        if kind_op == "add_light":
            if eid in entities or eid == ENV_ID or not valid_entity_id(eid):
                raise Fault("invalid_entity_id", tr("Use an unused light ID"), id=eid)
            if "at_xz" not in op and "at_xyz" not in op:
                raise Fault("invalid_params", tr("add_light needs at_xz or at_xyz"), id=eid)
            code = allocate_pick_code(entities)
            ltype = op.get("light_type", "omni")
            lcolor = corrected_material("material.base_color", op.get("color", LIGHT_DEFAULTS["color"]))
            light_spec = {
                "type": ltype,
                "color": lcolor,
                "energy": float(op.get("energy", LIGHT_DEFAULTS["energy"])),
                "range_m": float(op.get("range_m", LIGHT_DEFAULTS["range_m"])),
                "shadow": bool(op.get("shadow", LIGHT_DEFAULTS["shadow"])),
            }
            if ltype == "spot":
                light_spec["spot_angle_deg"] = float(op.get("spot_angle_deg", LIGHT_DEFAULTS["spot_angle_deg"]))
            item = {
                "id": eid,
                "kind": "light",
                "name": op.get("name", "Light ({0})".format(f"{eid}")),
                "pick_code": code,
                "tags": list(dict.fromkeys(["light", ltype, *op.get("tags", [])])),
                "light": light_spec,
                "material": {"base_color": lcolor, "roughness": 0.2},
            }
            _apply_optional_placement(item, op, entities)
            changes.extend(asset_change(doc, eid, "$entity", {"index": len(doc["entities"]), "entity": item}))
            entities[eid] = doc["entities"][-1]
            continue

        if kind_op == "duplicate_entity":
            src_id = op["source_id"]
            if src_id not in entities:
                raise Fault(
                    "entity_missing",
                    tr("Source entity missing"),
                    id=src_id,
                    suggestions=suggest_ids(src_id, list(entities)),
                    hint=tr("Check source ID using scene.query."),
                )
            src = entities[src_id]
            if src["kind"] == "player":
                raise Fault("player_exists", tr("Only one player per scene"), existing_id=src_id)
            if src["kind"] not in DYNAMIC_KINDS:
                raise Fault(
                    "entity_not_duplicable",
                    tr("Duplicate only dynamic primitives, lights, library assets and crates"),
                    id=src_id,
                    kind=src["kind"],
                )
            if eid in entities or eid == ENV_ID or not valid_entity_id(eid):
                raise Fault("invalid_entity_id", tr("Use an unused duplicate ID"), id=eid)
            clone = copy.deepcopy(src)
            clone["id"] = eid
            clone.pop("guid",None)
            clone.pop("world_order",None)
            clone.pop("appearance_seed",None)
            clone.pop("decorations",None)
            clone["pick_code"] = allocate_pick_code(entities)
            if "name" in op:
                clone["name"] = op["name"]
            if "offset_delta_m" in op:
                prev_off = clone.get("offset_m", [0.0, 0.0, 0.0])
                new_off = [float(a + b) for a, b in zip(prev_off, op["offset_delta_m"])]
                if any(new_off):
                    clone["offset_m"] = new_off
                else:
                    clone.pop("offset_m", None)
            if "rotation_deg" in op:
                rot = [float(v) if v else 0.0 for v in op["rotation_deg"]]
                if any(rot):
                    clone["rotation_deg"] = rot
                else:
                    clone.pop("rotation_deg", None)
            if "scale" in op:
                sc = [float(v) for v in op["scale"]]
                if sc != [1.0, 1.0, 1.0]:
                    clone["scale"] = sc
                else:
                    clone.pop("scale", None)
            if "parent" in op:
                pid = op["parent"]
                if pid is not None and pid not in entities:
                    raise Fault("entity_missing", tr("Parent missing"), id=pid, suggestions=suggest_ids(pid, list(entities)))
                if pid is None:
                    clone.pop("parent", None)
                else:
                    clone["parent"] = pid
            changes.extend(asset_change(doc, eid, "$entity", {"index": len(doc["entities"]), "entity": clone}))
            entities[eid] = doc["entities"][-1]
            continue

        if kind_op == "remove_entity":
            if eid not in entities:
                raise Fault(
                    "entity_missing",
                    tr("Entity missing from scene"),
                    id=eid,
                    suggestions=suggest_ids(eid, list(entities)),
                    hint=tr("Check existing IDs using scene.query."),
                )
            target = entities[eid]
            if target["kind"] not in DYNAMIC_KINDS:
                raise Fault(
                    "entity_protected",
                    tr("Hide built-in terrain and structures with visible=false"),
                    id=eid,
                    kind=target["kind"],
                    hint=tr("Only primitives, lights, library assets and crates can be removed. Hide built-ins with visible=false."),
                )
            children = [e["id"] for e in doc["entities"] if e.get("parent") == eid]
            if children:
                raise Fault(
                    "entity_has_children",
                    tr("Detach or remove children first"),
                    id=eid,
                    children=children,
                )
            changes.extend(asset_change(doc, eid, "$entity", None))
            entities.pop(eid)
            continue

        if kind_op == "bind":
            key = (eid, "$" + op["slot"])
            if key in seen:
                raise Fault("duplicate_field", tr("Duplicate asset binding"), id=eid, slot=op["slot"])
            seen.add(key)
            changes.extend(bind_resource(doc, eid, op["slot"], op["asset"], op.get("height_m")))
            continue

        field = OFFSET if kind_op == "translate" else (ROTATION if kind_op == "rotate" else op["field"])
        if eid not in entities and eid != ENV_ID:
            raise Fault(
                "entity_missing",
                tr("Entity missing from scene"),
                id=eid,
                suggestions=suggest_ids(eid, [ENV_ID, *entities.keys()]),
                hint=tr("Check spelling or search with scene.query."),
            )
        allowed = list(ENV_DEFAULTS) if eid == ENV_ID else allowed_fields_for(entities[eid])
        if field not in allowed:
            raise Fault(
                "field_not_editable",
                tr("Field is read-only"),
                id=eid,
                field=field,
                allowed=allowed,
                hint=tr("Editable fields for {0} include {1}", f"{eid}", f"{', '.join(allowed)}"),
            )
        if (eid, field) in seen:
            raise Fault("duplicate_field", tr("Duplicate field assignment"), id=eid, field=field)
        seen.add((eid, field))

        if eid == ENV_ID:
            previous = environment_settings(doc)[field]
            value = op["value"]
            if not valid_environment_value(field, value):
                if field in ENV_ENUMS:
                    raise Fault("invalid_value", tr("Unknown environment option"), field=field, expected=list(ENV_ENUMS[field]))
                end, inclusive = ENV_RANGES[field]
                raise Fault(
                    "invalid_value",
                    tr("Environment value out of range"),
                    field=field,
                    expected=f"[0,{end}" + ("]" if inclusive else ")"),
                )
            if field not in ENV_ENUMS:
                value = float(value)
            if value != ENV_DEFAULTS[field]:
                doc.setdefault("environment", {})[field] = value
            elif "environment" in doc:
                doc["environment"].pop(field, None)
                if not doc["environment"]:
                    del doc["environment"]
        elif field in WATER_FIELDS or field in FRICTION_FIELDS or field == MASS_FIELD or field in PHYSICS_EXTRA_FIELDS:
            entity = entities[eid]
            group, slot = field.split(".")
            if field in PHYSICS_EXTRA_FIELDS:
                phys = entity.setdefault("physics", {})
                previous = phys.get(slot)
                if op["value"] is None:
                    value = None
                    phys.pop(slot, None)
                    if not phys:
                        entity.pop("physics", None)
                elif slot == "material":
                    if op["value"] not in PHYSICS_MATERIALS:
                        raise Fault("invalid_value", tr("Unknown physics material"), field=field, expected=list(PHYSICS_MATERIALS))
                    value = str(op["value"])
                elif slot == "restitution":
                    if not finite_number(op["value"]) or not 0 <= op["value"] <= 1:
                        raise Fault("invalid_value", tr("Restitution must be 0–1"), field=field)
                    value = float(op["value"])
                elif slot in ("buoyancy_scale", "drag"):
                    if not finite_number(op["value"]) or not 0 <= op["value"] <= 10:
                        raise Fault("invalid_value", tr("{0} must be 0–10", f"{slot}"), field=field)
                    value = float(op["value"])
                else:
                    value = op["value"]
                if value is not None:
                    phys[slot] = value
            elif entity["kind"] == "primitive" and field == MASS_FIELD:
                previous = entity.get("physics", {}).get("mass_kg", 10.0)
                if not valid_body_value("primitive", slot, op["value"]):
                    raise Fault("invalid_value", tr("Rigid body mass must be 0.1–2000 kg"), field=field)
                value = float(op["value"])
                entity.setdefault("physics", {"body": "rigid"})[slot] = value
            else:
                defaults = WATER_DEFAULTS if group == "water" else body_defaults(entity["kind"])
                previous = entity.get(group, {}).get(slot, defaults[slot])
                if field == MASS_FIELD and not valid_body_value("crate", slot, op["value"]):
                    raise Fault("invalid_value", tr("Crate mass must be 1–200 kg"), field=field)
                if field in FRICTION_FIELDS and not valid_friction(slot, op["value"]):
                    raise Fault("invalid_value", tr("Friction must be 0–1"), field=field)
                if group == "water" and not valid_water_value(slot, op["value"]):
                    raise Fault("invalid_value", tr("Water parameter out of range"), field=field, expected=list(WATER_RANGES[slot]))
                value = float(op["value"])
                if value != defaults[slot]:
                    entity.setdefault(group, {})[slot] = value
                elif group in entity:
                    entity[group].pop(slot, None)
                    if not entity[group]:
                        del entity[group]
        elif field == OFFSET:
            entity = entities[eid]
            previous = entity.get("offset_m", [0, 0, 0])
            if kind_op == "translate":
                delta = op["delta_m"]
                if not valid_offset(delta):
                    raise Fault("invalid_value", tr("Use three finite distances up to one million meters each"), field=field)
                if entity.get("parent"):
                    from . import frames
                    parent = frames.spatial({"mode": "bounds", "ids": [entity["parent"]], "include_ground": False}, doc)["items"][0]
                    delta = to_local(parent, delta)
                value = [a + b for a, b in zip(previous, delta)]
            else:
                value = op["value"]
            if not valid_offset(value):
                raise Fault("invalid_value", tr("Use three finite world offsets up to one million meters each"), field=field)
            value = [float(v) if v else 0.0 for v in value]
            if any(value):
                entity["offset_m"] = value
            else:
                entity.pop("offset_m", None)
        elif field == ROTATION:
            entity = entities[eid]
            previous = effective_rotation(entity)
            if kind_op == "rotate":
                delta = op["delta_deg"]
                if not valid_rotation(delta):
                    raise Fault("invalid_value", tr("Use three finite rotation deltas"), field=field)
                value = [a + b for a, b in zip(previous, delta)]
            else:
                value = op["value"]
            if not valid_rotation(value):
                raise Fault("invalid_value", tr("Use three finite angles from -3600 to 3600"), field=field)
            value = [float(v) if v else 0.0 for v in value]
            if value == default_rotation(entity):
                entity.pop("rotation_deg", None)
            else:
                entity["rotation_deg"] = value
        elif field == SCALE:
            entity = entities[eid]
            previous = effective_scale(entity)
            value = op["value"]
            if not valid_scale(value):
                raise Fault("invalid_value", tr("Use three scale values from 0.01 to 100"), field=field)
            value = [float(v) for v in value]
            if value == [1.0, 1.0, 1.0]:
                entity.pop("scale", None)
            else:
                entity["scale"] = value
        elif field == "visible":
            entity = entities[eid]
            previous = entity.get("visible", True)
            value = op["value"]
            if type(value) is not bool:
                raise Fault("invalid_value", tr("visible must be boolean"), field=field)
            if value:
                entity.pop("visible", None)
            else:
                entity["visible"] = False
        elif field == "parent":
            entity = entities[eid]
            previous = entity.get("parent")
            value = op["value"]
            if value is not None:
                if not isinstance(value, str) or value not in entities:
                    raise Fault(
                        "entity_missing",
                        tr("Parent missing"),
                        id=str(value),
                        suggestions=suggest_ids(str(value), list(entities)),
                    )
                if value == eid:
                    raise Fault("invalid_value", tr("Entity cannot parent itself"), id=eid, field=field)
                cursor = value
                while cursor is not None:
                    if cursor == eid:
                        raise Fault("invalid_value", tr("Parent cycle detected"), id=eid, parent=value, field=field)
                    cursor = entities[cursor].get("parent")
                entity["parent"] = value
            else:
                entity.pop("parent", None)
        elif field == "name":
            entity = entities[eid]
            previous = entity["name"]
            value = op["value"]
            if not isinstance(value, str) or not 1 <= len(value) <= 120:
                raise Fault("invalid_value", tr("Use a name of 1–120 characters"), field=field)
            entity["name"] = value
        elif field == "tags":
            entity = entities[eid]
            previous = list(entity["tags"])
            value = op["value"]
            if not isinstance(value, list) or len(value) > 32 or not all(isinstance(t, str) and t for t in value):
                raise Fault("invalid_value", tr("Use at most 32 nonempty tags"), field=field)
            value = list(dict.fromkeys(value))
            entity["tags"] = value
        elif field == "collision.mode":
            entity = entities[eid]
            previous = effective_collision(entity)
            value = op["value"]
            if value not in COLLISION_MODES:
                raise Fault("invalid_value", tr("Unsupported collision mode"), field=field, expected=list(COLLISION_MODES))
            default_col = "auto" if entity["kind"] == "primitive" else "none"
            if value == default_col and entity["kind"] != "primitive":
                entity.pop("collision", None)
            else:
                entity["collision"] = {"mode": value}
        elif field.startswith("path."):
            entity = entities[eid]
            slot = field.split(".")[1]
            ps = entity.setdefault("path", {})
            previous = ps.get(slot)
            raw = op["value"]
            if slot == "width_m":
                if not finite_number(raw) or not 0.4 <= raw <= 30.0:
                    raise Fault("invalid_value", tr("Road width must be 0.4–30 m"), field=field)
                value = float(raw)
            elif slot == "elevation_offset_m":
                if not finite_number(raw) or not 0.01 <= raw <= 0.5:
                    raise Fault("invalid_value", tr("Road lift must be 0.01–0.5 m"), field=field)
                value = float(raw)
            else:
                raise Fault("field_not_editable", tr("Unknown road field"), field=field)
            ps[slot] = value
        elif field.startswith("player."):
            entity = entities[eid]
            slot = field.split(".")[1]
            pl = entity.setdefault("player", dict(PLAYER_DEFAULTS))
            previous = pl.get(slot, PLAYER_DEFAULTS[slot])
            raw = op["value"]
            bounds = {"move_speed_mps": (1.0, 15.0), "sprint_speed_mps": (2.0, 22.0), "jump_speed_mps": (1.0, 15.0)}
            lo, hi = bounds[slot]
            if not finite_number(raw) or not lo <= raw <= hi:
                raise Fault("invalid_value", tr("{0} must be between {1} and {2}", f"{field}", f"{lo}", f"{hi}"), field=field)
            value = float(raw)
            pl[slot] = value
        elif field.startswith("light."):
            entity = entities[eid]
            slot = field.split(".")[1]
            lgt = entity.setdefault("light", {"type": "omni"})
            previous = lgt.get(slot, LIGHT_DEFAULTS[slot])
            raw = op["value"]
            if slot == "color":
                value = corrected_material("material.base_color", raw)
                entity["material"]["base_color"] = value
            elif slot == "energy":
                if not finite_number(raw) or not 0 <= raw <= 32:
                    raise Fault("invalid_value", tr("Light intensity must be 0–32"), field=field)
                value = float(raw)
            elif slot == "range_m":
                if not finite_number(raw) or not 0.1 <= raw <= 200:
                    raise Fault("invalid_value", tr("Light range must be 0.1–200 m"), field=field)
                value = float(raw)
            elif slot == "spot_angle_deg":
                if not finite_number(raw) or not 1 <= raw <= 89:
                    raise Fault("invalid_value", tr("Spot angle must be 1–89 degrees"), field=field)
                value = float(raw)
            elif slot == "shadow":
                if type(raw) is not bool:
                    raise Fault("invalid_value", tr("light.shadow must be boolean"), field=field)
                value = raw
            else:
                raise Fault("field_not_editable", tr("Unknown light field"), field=field)
            lgt[slot] = value
        else:
            surface = entities[eid]["material"]
            slot = field.split(".")[1]
            previous = surface.get(slot, MATERIAL_DEFAULTS.get(slot))
            value = corrected_material(field, op["value"])
            if slot in MATERIAL_DEFAULTS and value == MATERIAL_DEFAULTS[slot]:
                surface.pop(slot, None)
            elif previous != value:
                surface[slot] = value
        if previous != value:
            changes.append({"id": eid, "field": field, "before": previous, "after": value})
    return changes


def _normalize_gameplay(gp):
    if not gp:
        return None
    has_vars = bool(gp.get("variables"))
    hud = gp.get("hud", {})
    has_hud = bool(hud.get("objective")) or bool(hud.get("counters"))
    has_rules = bool(gp.get("rules"))
    has_scripts = bool(gp.get("scripts"))
    if not (has_vars or has_hud or has_rules or has_scripts):
        return None
    return gp


def asset_change(doc, eid, field, value):
    entities = doc["entities"]
    index = next((i for i, e in enumerate(entities) if e["id"] == eid), None)
    if field == "$entity":
        previous = {"index": index, "entity": copy.deepcopy(entities[index])} if index is not None else None
        if index is not None:
            entities.pop(index)
        if value is not None:
            if doc.get("world_id"):
                from . import world23
                world23.assign(doc,value["entity"])
            insert_at = min(value["index"], len(entities))
            entities.insert(insert_at, copy.deepcopy(value["entity"]))
    elif field == "$camera":
        return camera_change(doc, eid, value)
    elif field == "$adventure":
        previous = copy.deepcopy(doc.get("adventure"))
        if value is None:
            doc.pop("adventure", None)
        else:
            doc["adventure"] = copy.deepcopy(value)
    elif field == "$soundscapes":
        previous = copy.deepcopy(doc.get("soundscapes"))
        doc["soundscapes"] = copy.deepcopy(value)
    elif field == "$passages":
        previous = copy.deepcopy(doc.get("passages"))
        if value is None:
            doc.pop("passages", None)
        else:
            doc["passages"] = copy.deepcopy(value)
    elif field == "$gameplay":
        previous = copy.deepcopy(doc.get("gameplay"))
        if value is None:
            doc.pop("gameplay", None)
        else:
            doc["gameplay"] = copy.deepcopy(value)
    elif field == "$model_asset":
        if index is None:
            raise Fault("entity_missing", tr("Model instance missing"), id=eid)
        previous = entities[index]["asset"]
        entities[index]["asset"] = copy.deepcopy(value)
    elif field == "$components":
        if index is None:
            raise Fault("entity_missing", tr("Component target missing"), id=eid)
        host = entities[index]
        previous = copy.deepcopy(host.get("components"))
        if not value:
            host.pop("components", None)
            value = None
        else:
            host["components"] = copy.deepcopy(value)
    elif field == "$path":
        if index is None or entities[index]["kind"] != "path":
            raise Fault("invalid_path", tr("Road missing"), id=eid)
        previous = entities[index]["path"]
        entities[index]["path"] = copy.deepcopy(value)
    elif field == "$terrain":
        if index is None:
            raise Fault("entity_missing", tr("Terrain missing"), id=eid)
        host = entities[index]
        previous = copy.deepcopy(host.get("terrain"))
        if value is None:
            host.pop("terrain", None)
        else:
            host["terrain"] = copy.deepcopy(value)
    else:
        if eid != ENV_ID and index is None:
            raise Fault("entity_missing", tr("Binding target missing"), id=eid)
        host = doc if eid == ENV_ID else entities[index]
        prop = ART_SLOTS[field[1:]]
        previous = copy.deepcopy(host.get(prop))
        if value is None:
            host.pop(prop, None)
        else:
            host[prop] = copy.deepcopy(value)
    return [] if previous == value else [{"id": eid, "field": field, "before": previous, "after": value}]


def bind_resource(doc, eid, slot, asset_id, height=None):
    from . import library
    host = doc if eid == ENV_ID else next((e for e in doc["entities"] if e["id"] == eid), None)
    if host is None:
        raise Fault(
            "entity_missing",
            tr("Asset target missing"),
            id=eid,
            suggestions=suggest_ids(eid, [ENV_ID, *(e["id"] for e in doc["entities"])]),
        )
    kind = "environment" if eid == ENV_ID else host["kind"]
    valid_slots = art_slots(kind, eid)
    if slot not in valid_slots or (slot == "surface" and host.get("asset", {}).get("category") in ("sfx", "vfx")):
        raise Fault(
            "invalid_binding",
            tr("Invalid slot for target"),
            id=eid,
            slot=slot,
            allowed_slots=valid_slots,
            hint=tr("Available slots for {0} ({1}) are {2}", f"{eid}", f"{kind}", f"{valid_slots}"),
        )
    if height is not None and (slot != "model" or asset_id is None):
        raise Fault("invalid_binding", tr("Use height_m to set model height"))
    binding = None
    if asset_id is not None:
        binding = library.binding(asset_id)
        categories = {
            "surface": ("material", "texture"),
            "model": ("vegetation",),
            "building": ("architecture",),
            "treeline": ("vegetation",),
            "splash_effect": ("vfx",),
            "splash_sound": ("sfx",),
            "flow_sound": ("sfx",),
            "rain_sound": ("sfx",),
        }
        if binding["category"] not in categories[slot]:
            raise Fault(
                "invalid_binding",
                tr("Asset category and slot differ"),
                slot=slot,
                expected=list(categories[slot]),
                actual=binding["category"],
                hint=tr("Use asset.search for category {0}.", f"{list(categories[slot])}"),
            )
        if slot == "surface":
            binding["reference"] = copy.deepcopy(host["material"])
        if slot == "model":
            binding["height_m"] = float(height if height is not None else host.get("height", 0.9))
        if slot == "building":
            asset = library.get(asset_id)
            details = asset["details"]
            part = details["parts"].get(kind)
            if not part:
                raise Fault("invalid_binding", tr("Required building parts missing"), id=eid, kind=kind, asset=asset_id)
            binding.update(
                part=part,
                fit=details["station_fit"],
                reference=copy.deepcopy(host["material"]),
                source_path=details["part_sources"][kind][0],
                glb_sha256=details["glb_sha256"],
            )
        if slot == "treeline":
            sprite = library.get(asset_id).get("thumbnail")
            if not sprite or not library.member(sprite).is_file():
                raise Fault("art_missing", tr("Distant trees need a transparent vegetation preview"), id=asset_id)
            binding["sprite"] = sprite
        if slot in ("rain_sound", "splash_sound", "flow_sound"):
            details = library.get(asset_id)["details"]
            binding["loop"] = {k: details[k] for k in ("loop_enabled", "loop_start", "loop_end", "sample_rate") if k in details}
    return asset_change(doc, eid, "$" + slot, binding)


def edit_asset(doc, method, params):
    from . import library
    entities = doc["entities"]
    if method == "asset.remove":
        eid = params["entity"]
        entity = next((e for e in entities if e["id"] == eid), {})
        if entity.get("kind") == "library":
            children = [e["id"] for e in entities if e.get("parent") == eid]
            if children:
                raise Fault("entity_has_children", tr("Asset instance has children"), id=eid, children=children)
            return asset_change(doc, eid, "$entity", None)
        if entity.get("library_surface"):
            return asset_change(doc, eid, "$surface", None)
        raise Fault(
            "no_asset",
            tr("No removable asset on entity"),
            id=eid,
            hint=tr("Use scene.apply remove_entity for primitive, light or crate."),
        )
    target = params.get("target")
    if target:
        return bind_resource(doc, target, "surface", params["asset"])
    from . import model_sources
    binding = model_sources.placement(library.binding(params["asset"]), params)
    entity_map = {e["id"]: e for e in entities}
    eid = params.get("id") or ("asset." + digest(params["request_id"])[:16])
    if eid in entity_map or eid == ENV_ID or not valid_entity_id(eid):
        raise Fault("invalid_entity_id", tr("Invalid or occupied entity ID"), id=eid)
    code = allocate_pick_code(entity_map)
    ent = {
        "id": eid,
        "name": params.get("name", binding["name"]),
        "kind": "library",
        "asset": binding,
        "at": [0, 0],
        "pick_code": code,
        "tags": list(dict.fromkeys(["library", binding["category"], *params.get("tags", [])])),
        "material": {"base_color": "#FFFFFF", "roughness": 0.8},
    }
    _apply_optional_placement(ent, params, entity_map)
    if "collision" in params and params["collision"] != "none":
        ent["collision"] = {"mode": params["collision"]}
    return asset_change(doc, eid, "$entity", {"index": len(entities), "entity": ent})


def undo_changes(doc, target):
    if doc.get("world_id") and target < doc.get("migration_revision",0):
        raise Fault("revision_missing",tr("Read older revisions in the source project"),to_revision=target)
    if not 0 <= target <= doc["revision"]:
        raise Fault("revision_missing", tr("Revision missing"), to_revision=target, current_revision=doc["revision"])
    # A revert is a link to an earlier state. When that state is still on
    # our way to the target, skip the canceled branch. Otherwise repeated
    # "undo" on object creation would double the history size every time.
    past = []
    cursor = doc["revision"]
    while cursor > target:
        receipt = doc["history"][cursor - 1]["receipt"]
        jump = receipt.get("restores_revision")
        if type(jump) is int and target <= jump < cursor:
            cursor = jump
        else:
            past.extend(reversed(receipt["changes"]))
            cursor -= 1
    if not any(d["field"].startswith("$") or d["field"] == "parent" for d in past):
        merged = {(d["id"], d["field"]): d["before"] for d in past}
        return apply_changes(doc, [{"op": "set", "id": eid, "field": field, "value": value}
                                   for (eid, field), value in merged.items()])
    changes = []
    for d in past:
        if d["field"].startswith("$"):
            changes.extend(asset_change(doc, d["id"], d["field"], d["before"]))
        else:
            changes.extend(apply_changes(doc, [{"op": "set", "id": d["id"], "field": d["field"], "value": d["before"]}]))
    return changes


def mutate(method, params, *, base_hash=None):
    with locked():
        doc = load()
        old_scripts = doc.get("gameplay", {}).get("scripts", [])
        key = params["request_id"]
        preview = params.get("dry_run", False)
        signature = digest([method, {k: v for k, v in params.items() if k != "dry_run"}])
        for previous in doc["history"]:
            if previous["request_id"] != key:
                continue
            if previous["signature"] != signature:
                raise Fault(
                    "request_id_conflict",
                    tr("Request ID reused with new content"),
                    request_id=key,
                    hint=tr("Generate a unique request_id."),
                )
            return dict(previous["receipt"], replayed=True, current_revision=doc["revision"])
        if params["base_revision"] != doc["revision"]:
            raise Fault(
                "revision_conflict",
                tr("Query the latest scene revision"),
                expected=params["base_revision"],
                current_revision=doc["revision"],
                hint=tr("Update base_revision to {0} and retry.", f"{doc['revision']}"),
            )
        if base_hash is not None and content_hash(doc) != base_hash:
            raise Fault("revision_conflict", tr("Scene changed externally. Preview again."), current_revision=doc["revision"])
        if method == "scene.apply":
            changes = apply_changes(doc, params["operations"])
        elif method == "scene.transaction":
            from . import pipeline
            changes, extra = pipeline.transaction(doc, params)
        elif method == "scene.revert":
            changes = undo_changes(doc, params["to_revision"])
        elif method == "scene.compose":
            from . import compose
            changes, extra = compose.execute(doc, params)
        else:
            changes = edit_asset(doc, method, params)
        if not changes:
            raise Fault(
                "no_change",
                tr("Field already has requested value"),
                current_revision=doc["revision"],
                hint=tr("Scene already at target state."),
            )
        validate_scene(doc)
        receipt = {
            "method": method,
            "request_id": key,
            "base_revision": doc["revision"],
            "revision": doc["revision"] if preview else doc["revision"] + 1,
            "dry_run": preview,
            "changes": changes,
            "affected_cameras": [c["id"] for c in cameras(doc)],
            "content_sha256": content_hash(doc),
        }
        if method == "scene.apply" and "_model_batch" in params:
            receipt["model_batch"] = copy.deepcopy(params["_model_batch"])
        if method == "scene.transaction":
            receipt.update(extra)
            if "_biome" in params:
                receipt["biome"] = copy.deepcopy(params["_biome"])
            if "expected_sha256" in params and params["expected_sha256"] != receipt["content_sha256"]:
                raise Fault("preview_mismatch", tr("Recomputed candidate differs from preview. No changes committed."), actual=receipt["content_sha256"])
        if method == "scene.compose":
            receipt["compose"] = extra
        if method == "scene.revert":
            receipt["restores_revision"] = params["to_revision"]
        if preview:
            with _script_transaction(old_scripts, doc.get("gameplay", {}).get("scripts", []), preview=True):
                pass
        else:
            doc["revision"] += 1
            doc["history"].append({"request_id": key, "signature": signature, "receipt": copy.deepcopy(receipt)})
            save(doc, old_scripts)
    # The candidate is a private snapshot. Release the lock before any GPU work.
    if preview and "preview" in params:
        from . import frames
        receipt["preview"] = frames.capture(params["preview"], doc=doc)
    return receipt
