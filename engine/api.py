from .i18n import tr
import base64
import importlib
import os
import json
import math
import subprocess
import threading
import sys
from pathlib import Path

from . import frames, library, logic, models, modeling, model_sources, pipeline, playtest_live, state, terrain, worker, workspace
from .state import Fault


def obj(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


def proj_obj(properties, required=()):
    return obj({**properties, "project": TEXT}, required)


TEXT = {"type": "string", "minLength": 1}
NAT = {"type": "integer", "minimum": 0}
REQUEST = {"type": "string", "minLength": 1, "maxLength": 160}
COMMON = {"base_revision": NAT, "request_id": REQUEST, "dry_run": {"type": "boolean"}}
VECTOR = {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}
XZ = {"type": "array", "minItems": 2, "maxItems": 2, "items": {"type": "number", "minimum": -10000, "maximum": 10000}}
STATION_XZ = {"type": "array", "minItems": 2, "maxItems": 2, "items": {"type": "number", "minimum": -40, "maximum": 40}}
TAGS = {"type": "array", "items": TEXT, "maxItems": 32}
COLLISION_ENUM = {"type": "string", "enum": list(state.COLLISION_MODES)}

MATERIAL_SPEC = obj(
    {
        "base_color": TEXT,
        "roughness": {"type": "number", "minimum": 0, "maximum": 1},
        "metallic": {"type": "number", "minimum": 0, "maximum": 1},
        "emission_color": TEXT,
        "emission_energy": {"type": "number", "minimum": 0, "maximum": 16},
    }
)

SET = obj(
    {
        "op": {"type": "string", "enum": ["set"]},
        "id": TEXT,
        "field": {"type": "string", "enum": list(state.EDITABLE)},
        "value": {"type": ["string", "number", "array", "boolean", "null"]},
    },
    ("op", "id", "field", "value"),
)
TRANSLATE = obj(
    {
        "op": {"type": "string", "enum": ["translate"]},
        "id": TEXT,
        "space": {"type": "string", "enum": ["world"]},
        "delta_m": VECTOR,
    },
    ("op", "id", "space", "delta_m"),
)
ROTATE = obj(
    {
        "op": {"type": "string", "enum": ["rotate"]},
        "id": TEXT,
        "delta_deg": VECTOR,
    },
    ("op", "id", "delta_deg"),
)
BIND = obj(
    {
        "op": {"type": "string", "enum": ["bind"]},
        "id": TEXT,
        "slot": {"type": "string", "enum": list(state.ART_SLOTS)},
        "asset": {"type": ["string", "null"]},
        "height_m": {"type": "number", "minimum": 0.1, "maximum": 30},
    },
    ("op", "id", "slot", "asset"),
)
MASS = {"type": "number", "minimum": 1, "maximum": 200}
ADD_CRATE = obj(
    {"op": {"type": "string", "enum": ["add_crate"]}, "id": TEXT, "at_xz": XZ, "name": TEXT, "mass_kg": MASS},
    ("op", "id", "at_xz"),
)
ADD_PRIMITIVE = obj(
    {
        "op": {"type": "string", "enum": ["add_primitive"]},
        "id": TEXT,
        "shape": {"type": "string", "enum": list(state.PRIMITIVE_SHAPES)},
        "at_xz": XZ,
        "at_xyz": VECTOR,
        "anchor": {"type": "string", "enum": ["bottom", "center"]},
        "size_m": VECTOR,
        "radius_m": {"type": "number", "exclusiveMinimum": 0, "maximum": 500},
        "height_m": {"type": "number", "exclusiveMinimum": 0, "maximum": 500},
        "rotation_deg": VECTOR,
        "scale": VECTOR,
        "visible": {"type": "boolean"},
        "parent": {"type": ["string", "null"]},
        "name": TEXT,
        "tags": TAGS,
        "material": MATERIAL_SPEC,
        "collision": COLLISION_ENUM,
        "body": {"type": "string", "enum": ["static", "rigid"]},
        "mass_kg": {"type": "number", "minimum": 0.1, "maximum": 2000},
        "physics_material": {"type": "string", "enum": list(state.PHYSICS_MATERIALS)},
        "restitution": {"type": "number", "minimum": 0, "maximum": 1},
        "buoyancy_scale": {"type": "number", "minimum": 0, "maximum": 10},
        "density_ratio": {"type": "number", "exclusiveMinimum": 0, "maximum": 20},
        "drag": {"type": "number", "minimum": 0, "maximum": 10},
        "gravity_scale": {"type": "number", "minimum": -2, "maximum": 5},
        "linear_velocity_mps": VECTOR,
        "com_offset_m": VECTOR,
    },
    ("op", "id", "shape"),
)
ADD_LIGHT = obj(
    {
        "op": {"type": "string", "enum": ["add_light"]},
        "id": TEXT,
        "light_type": {"type": "string", "enum": list(state.LIGHT_TYPES)},
        "at_xz": XZ,
        "at_xyz": VECTOR,
        "rotation_deg": VECTOR,
        "visible": {"type": "boolean"},
        "parent": {"type": ["string", "null"]},
        "name": TEXT,
        "tags": TAGS,
        "color": TEXT,
        "energy": {"type": "number", "minimum": 0, "maximum": 32},
        "range_m": {"type": "number", "minimum": 0.1, "maximum": 200},
        "spot_angle_deg": {"type": "number", "minimum": 1, "maximum": 89},
        "shadow": {"type": "boolean"},
    },
    ("op", "id"),
)
DUPLICATE_ENTITY = obj(
    {
        "op": {"type": "string", "enum": ["duplicate_entity"]},
        "source_id": TEXT,
        "id": TEXT,
        "name": TEXT,
        "offset_delta_m": VECTOR,
        "rotation_deg": VECTOR,
        "scale": VECTOR,
        "parent": {"type": ["string", "null"]},
    },
    ("op", "source_id", "id"),
)
REMOVE_ENTITY = obj(
    {"op": {"type": "string", "enum": ["remove_entity"]}, "id": TEXT},
    ("op", "id"),
)
CAMERA_SET = obj(
    {
        "op": {"type": "string", "enum": ["camera_set"]},
        "id": TEXT,
        "name": TEXT,
        "position": VECTOR,
        "target": VECTOR,
        "fov": {"type": "number", "minimum": 10, "maximum": 120},
    },
    ("op", "id", "position", "target"),
)
CAMERA_REMOVE = obj(
    {"op": {"type": "string", "enum": ["camera_remove"]}, "id": TEXT},
    ("op", "id"),
)
TERRAIN_STAMP = obj(
    {
        "type": {"type": "string", "enum": list(terrain.STAMP_TYPES)},
        "center_xz": XZ,
        "points_xz": {"type": "array", "items": XZ, "minItems": 2, "maxItems": 128},
        "radius_m": {"type": "number", "exclusiveMinimum": 0, "maximum": 500},
        "width_m": {"type": "number", "exclusiveMinimum": 0, "maximum": 500},
        "height_m": {"type": "number", "minimum": -100, "maximum": 200},
        "depth_m": {"type": "number", "minimum": 0, "maximum": 100},
        "flat_top_ratio": {"type": "number", "minimum": 0, "maximum": 0.95},
        "falloff": {"type": "string", "enum": list(terrain.FALLOFFS)},
        "blend_m": {"type": "number", "exclusiveMinimum": 0, "maximum": 200},
        "target_y_m": {"type": ["number", "null"]},
        "amplitude_m": {"type": "number", "minimum": 0, "maximum": 50},
        "frequency": {"type": "number", "exclusiveMinimum": 0, "maximum": 2},
        "seed": {"type": "integer"},
        "octaves": {"type": "integer", "minimum": 1, "maximum": 4},
    },
    ("type",),
)
TERRAIN_SCULPT = obj(
    {
        "op": {"type": "string", "enum": ["terrain_sculpt"]},
        "id": TEXT,
        "mode": {"type": "string", "enum": ["append", "replace", "clear"]},
        "size_m": {"type": "array", "items": {"type": "number", "minimum": 10, "maximum": 400}, "minItems": 2, "maxItems": 2},
        "resolution": {"type": "integer", "minimum": 16, "maximum": 160},
        "base_y_m": {"type": "number", "minimum": -100, "maximum": 100},
        "stamps": {"type": "array", "items": TERRAIN_STAMP, "maxItems": 64},
    },
    ("op", "id"),
)
ADD_PATH = obj(
    {
        "op": {"type": "string", "enum": ["add_path"]},
        "id": TEXT,
        "points_xz": {"type": "array", "items": XZ, "minItems": 2, "maxItems": 128},
        "width_m": {"type": "number", "minimum": 0.4, "maximum": 30},
        "elevation_offset_m": {"type": "number", "minimum": 0.01, "maximum": 0.5},
        "subdivide_m": {"type": "number", "minimum": 0.25, "maximum": 4.0},
        "name": TEXT,
        "tags": TAGS,
        "material": MATERIAL_SPEC,
        "collision": {"type": "string", "enum": ["auto", "none"]},
        "visible": {"type": "boolean"},
    },
    ("op", "id", "points_xz"),
)
ADD_PLAYER = obj(
    {
        "op": {"type": "string", "enum": ["add_player"]},
        "id": TEXT,
        "at_xz": XZ,
        "at_xyz": VECTOR,
        "rotation_deg": VECTOR,
        "name": TEXT,
        "tags": TAGS,
        "material": MATERIAL_SPEC,
        "move_speed_mps": {"type": "number", "minimum": 1, "maximum": 15},
        "sprint_speed_mps": {"type": "number", "minimum": 2, "maximum": 22},
        "jump_speed_mps": {"type": "number", "minimum": 1, "maximum": 15},
        "max_hp": {"type": "number", "minimum": 1, "maximum": 10000},
        "equip_weapons": {"type": "boolean"},
        "avatar": {"type":"string","enum":["courier24"]},
        "use_mannequin": {"type": "boolean"},
    },
    ("op", "id"),
)
COMPOSE_PRIMITIVE = obj(
    {
        "shape": {"type": "string", "enum": list(state.PRIMITIVE_SHAPES)},
        "anchor": {"type": "string", "enum": ["bottom", "center"]},
        "size_m": VECTOR,
        "radius_m": {"type": "number", "exclusiveMinimum": 0, "maximum": 500},
        "height_m": {"type": "number", "exclusiveMinimum": 0, "maximum": 500},
        "material": MATERIAL_SPEC,
        "collision": COLLISION_ENUM,
        "body": {"type": "string", "enum": ["static", "rigid"]},
        "mass_kg": {"type": "number", "minimum": 0.1, "maximum": 2000},
        "tags": TAGS,
    },
    ("shape",),
)
COMPONENT_SET = obj(
    {
        "op": {"type": "string", "enum": ["component_set"]},
        "id": TEXT,
        "component": {
            "type": "object",
            "required": ["type"],
            "properties": {"type": {"type": "string", "enum": list(logic.COMPONENT_TYPES)}},
            "additionalProperties": True,
        },
    },
    ("op", "id", "component"),
)
COMPONENT_REMOVE = obj(
    {
        "op": {"type": "string", "enum": ["component_remove"]},
        "id": TEXT,
        "component_type": {"type": "string", "enum": list(logic.COMPONENT_TYPES)},
    },
    ("op", "id"),
)
GAMEPLAY_SET = obj(
    {
        "op": {"type": "string", "enum": ["gameplay_set"]},
        "mode": {"type": "string", "enum": ["merge", "replace", "clear"]},
        "variables": {"type": "object", "additionalProperties": {"type": ["boolean", "number", "integer", "string"]}},
        "hud": obj(
            {
                "objective": {"type": "string"},
                "counters": {
                    "type": "array",
                    "maxItems": 16,
                    "items": obj(
                        {
                            "var": TEXT,
                            "label": {"type": "string"},
                            "max": {"type": "number"},
                        },
                        ("var",),
                    ),
                },
            }
        ),
    },
    ("op",),
)
RULE_SET = obj(
    {
        "op": {"type": "string", "enum": ["rule_set"]},
        "rule": obj(
            {
                "id": TEXT,
                "once": {"type": "boolean"},
                "when": {
                    "type": "object",
                    "required": ["event"],
                    "properties": {"event": {"type": "string", "enum": list(logic.EVENT_TYPES)}},
                    "additionalProperties": True,
                },
                "if": {"type": "array", "maxItems": 16, "items": {"type": "object", "additionalProperties": True}},
                "do": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 32,
                    "items": {
                        "type": "object",
                        "required": ["action"],
                        "properties": {"action": {"type": "string", "enum": list(logic.ACTION_TYPES)}},
                        "additionalProperties": True,
                    },
                },
            },
            ("id", "when", "do"),
        ),
    },
    ("op", "rule"),
)
RULE_REMOVE = obj(
    {"op": {"type": "string", "enum": ["rule_remove"]}, "rule_id": TEXT},
    ("op", "rule_id"),
)
SCRIPT_SET = obj(
    {
        "op": {"type": "string", "enum": ["script_set"]},
        "id": TEXT,
        "code": TEXT,
        "entity": {"type": ["string", "null"]},
        "enabled": {"type": "boolean"},
    },
    ("op", "id", "code"),
)
SCRIPT_REMOVE = obj(
    {"op": {"type": "string", "enum": ["script_remove"]}, "id": TEXT},
    ("op", "id"),
)
OP = {
    "oneOf": [
        SET,
        TRANSLATE,
        ROTATE,
        BIND,
        *model_sources.OPERATIONS,
        ADD_CRATE,
        ADD_PRIMITIVE,
        ADD_LIGHT,
        DUPLICATE_ENTITY,
        REMOVE_ENTITY,
        CAMERA_SET,
        CAMERA_REMOVE,
        TERRAIN_SCULPT,
        ADD_PATH,
        obj({"op":{"type":"string","enum":["update_path"]}, **{key: ADD_PATH["properties"][key]
             for key in ("id", "points_xz", "width_m", "elevation_offset_m", "subdivide_m")}}, ("op","id")),
        ADD_PLAYER,
        COMPONENT_SET,
        COMPONENT_REMOVE,
        GAMEPLAY_SET,
        RULE_SET,
        RULE_REMOVE,
        SCRIPT_SET,
        SCRIPT_REMOVE,
    ]
}

VIEW_SPEC = obj(
    {
        "id": TEXT,
        "name": TEXT,
        "position": VECTOR,
        "target": VECTOR,
        "focus": {"type": ["string", "array"]},
        "preset": {"type": "string", "enum": ["front", "back", "left", "right", "top_down", "iso", "overview"]},
        "azimuth_deg": {"type": "number", "minimum": -3600, "maximum": 3600},
        "elevation_deg": {"type": "number", "minimum": -85, "maximum": 85},
        "distance_m": {"type": "number", "exclusiveMinimum": 0, "maximum": 500},
        "target_offset_m": VECTOR,
        "fov": {"type": "number", "minimum": 10, "maximum": 120},
    }
)

NAVIGATION = {
    "navigation": {"type":"string", "enum":["direct","ground"], "description":tr("Walk directly or plan over walkable terrain")},
    "max_replans": {"type":"integer", "minimum":0, "maximum":3},
}
TOOLS = {
    **modeling.TOOLS,
    **model_sources.TOOLS,
    "model.import": (
        tr("Validate a self-contained static GLB and import by SHA-256. Place result.asset with asset.place or replace with scene.apply replace_model. Use dry_run for validation."),
        proj_obj({**model_sources.PROVENANCE, "path": TEXT, "name": {"type": "string", "minLength": 1, "maxLength": 120},
                  "tags": TAGS, "dry_run": {"type": "boolean"}}, ("path",)),
    ),
    "animation.query": (
        tr("Search local clips. Use player scope for commands, states and events or project scope for all banks."),
        obj(
            {
                "text": {"type": "string"},
                "name": TEXT,
                "scope": {"type": "string", "enum": ["player", "project"]},
                "bank": TEXT,
                "offset": NAT,
                "limit": {"type": "integer", "minimum": 1, "maximum": 128},
            }
        ),
    ),
    "animation.rigs": (
        tr("List rigs or request one by name for parent indices and rest poses."),
        obj({"text": {"type": "string"}, "name": TEXT, "offset": NAT, "limit": {"type": "integer", "minimum": 1, "maximum": 128}}),
    ),
    "animation.sample": (
        tr("Sample parent-local transforms and events by clip name and frame. Supports fractional frames and single bones."),
        obj({"name": TEXT, "frame": {"type": "number", "minimum": 0}, "bone": TEXT}, ("name", "frame")),
    ),
    "project.create": (
        tr("Create a portable blank, sandbox (terrain and playable character) or station project. Set open=true to switch immediately."),
        obj(
            {
                "directory": TEXT,
                "name": TEXT,
                "template": {"type": "string", "enum": ["blank", "sandbox", "station"]},
                "open": {"type": "boolean"},
            },
            ("directory", "name"),
        ),
    ),
    "project.open": (
        tr("Switch active project in this CLI or MCP session using a folder or Venus.venus file."),
        obj({"project": TEXT}, ("project",)),
    ),
    "asset.search": (
        tr("Use category=model for project models. Filter library assets by tags, category, size, duration and exclusions. Enable include_details for metrics or contact_sheet for MCP previews."),
        proj_obj(
            {
                "text": {"type": "string"},
                "category": {"type": "string", "enum": [*library.CATEGORIES, "model"]},
                "tags": TAGS,
                "exclude_text": {"type": "string"},
                "ready_only": {"type": "boolean"},
                "has_thumbnail": {"type": "boolean"},
                "min_height_m": {"type": "number", "minimum": 0},
                "max_height_m": {"type": "number", "minimum": 0},
                "min_duration_s": {"type": "number", "minimum": 0},
                "max_duration_s": {"type": "number", "minimum": 0},
                "sort": {"type": "string", "enum": ["relevance", "name", "height_asc", "height_desc", "duration_asc", "duration_desc"]},
                "include_details": {"type": "boolean"},
                "contact_sheet": {"type": "boolean"},
                "sheet_columns": {"type": "integer", "minimum": 1, "maximum": 4},
                "offset": NAT,
                "limit": {"type": "integer", "minimum": 1, "maximum": 128},
            }
        ),
    ),
    "asset.describe": (
        tr("Inspect source path, checksum, format and properties. Use include_thumbnail for MCP previews."),
        proj_obj({"id": TEXT, "include_thumbnail": {"type": "boolean"}}, ("id",)),
    ),
    "asset.export_texture": (
        tr("Export a library texture as PNG at base level."),
        obj({"id": TEXT, "output": TEXT, "layer": NAT, "mip": NAT}, ("id", "output")),
    ),
    "asset.place": (
        tr("Place a library asset with ID, position, rotation, scale, parent and collision or assign a material or texture to target."),
        proj_obj(
            {
                **COMMON,
                **model_sources.PLACEMENT,
                "asset": TEXT,
                "id": TEXT,
                "name": TEXT,
                "target": TEXT,
                "at_xz": XZ,
                "at_xyz": VECTOR,
                "rotation_deg": VECTOR,
                "scale": VECTOR,
                "visible": {"type": "boolean"},
                "parent": {"type": ["string", "null"]},
                "collision": COLLISION_ENUM,
                "tags": TAGS,
            },
            ("base_revision", "request_id", "asset"),
        ),
    ),
    "asset.remove": (
        tr("Remove an instance or detach a library material."),
        proj_obj({**COMMON, "entity": TEXT}, ("base_revision", "request_id", "entity")),
    ),
    "build.export": (
        tr("Export the game and referenced assets as a standalone macOS .app or .zip. Prefer .zip for synced folders."),
        proj_obj({"output": TEXT}, ("output",)),
    ),
    "project.describe": (
        tr("Describe scenes, revisions, cameras, units, operations and tool schemas."),
        proj_obj({}),
    ),
    "scene.query": (
        tr("Inspect materials, transforms, hierarchy, editable fields or env.valley."),
        proj_obj(
            {
                "id": TEXT,
                "tag": TEXT,
                "kind": TEXT,
                "text": TEXT,
                "parent": TEXT,
                "visible": {"type": "boolean"},
                "offset": NAT,
                "limit": {"type": "integer", "minimum": 1, "maximum": 256},
            }
        ),
    ),
    "scene.spatial": (
        tr("Query world bounds, nearby objects, overlaps, floating and buried objects, line_of_sight or ground elevations and slopes."),
        proj_obj(
            {
                "mode": {"type": "string", "enum": ["bounds", "nearby", "overlaps", "line_of_sight", "ground"]},
                "time_s": {"type": "number", "minimum": 0, "maximum": 86400},
                "ids": {"type": "array", "items": TEXT, "maxItems": 256},
                "kind": TEXT,
                "tag": TEXT,
                "text": TEXT,
                "include_ground": {"type": "boolean"},
                "entity": TEXT,
                "origin_m": VECTOR,
                "radius_m": {"type": "number", "exclusiveMinimum": 0, "maximum": 1000},
                "exclude_kinds": {"type": "array", "items": TEXT, "maxItems": 32},
                "tolerance_m": {"type": "number", "minimum": 0, "maximum": 10},
                "float_threshold_m": {"type": "number", "minimum": 0, "maximum": 50},
                "sink_threshold_m": {"type": "number", "minimum": 0, "maximum": 50},
                "include_hierarchy": {"type": "boolean"},
                "from_m": VECTOR,
                "from_camera": TEXT,
                "from_entity": TEXT,
                "to_m": VECTOR,
                "to_entity": TEXT,
                "points_xz": {"type": "array", "items": XZ, "minItems": 1, "maxItems": 64},
                "offset": NAT,
                "limit": {"type": "integer", "minimum": 1, "maximum": 256},
            }
        ),
    ),
    "scene.apply": (
        tr("Apply atomic scene and gameplay edits. Set transforms and bindings, replace models, add objects and paths, sculpt terrain, edit cameras, components, HUD, rules and sandboxed JavaScript. Supports preview, retries and rollback."),
        proj_obj({**COMMON, "operations": {"type": "array", "items": OP, "minItems": 1, "maxItems": 256}}, ("base_revision", "request_id", "operations")),
    ),
    "logic.validate": (
        tr("Audit variables, HUD, components, rules, asset references and scripts. Return errors, warnings and gameplay summary."),
        proj_obj({}),
    ),
    "scene.compose": (
        tr("Compose a scene atomically with scatter, place_on_surface, arrange, align and clear_sightline. Supports dry_run and rollback."),
        proj_obj(
            {
                **COMMON,
                "action": {"type": "string", "enum": ["scatter", "place_on_surface", "arrange", "align", "clear_sightline"]},
                "prefix": TEXT,
                "id": TEXT,
                "ids": {"type": "array", "items": TEXT, "minItems": 1, "maxItems": 128},
                "name": TEXT,
                **model_sources.PLACEMENT,
                "asset": TEXT,
                "assets": {"type": "array", "minItems": 1, "maxItems": 32},
                "primitive": COMPOSE_PRIMITIVE,
                "region": obj({"center_xz": XZ, "radius_m": {"type": "number", "exclusiveMinimum": 0, "maximum": 500}}, ("center_xz", "radius_m")),
                "bounds_xz": {"type": "array", "items": {"type": "number", "minimum": -10000, "maximum": 10000}, "minItems": 4, "maxItems": 4},
                "count": {"type": "integer", "minimum": 1, "maximum": 128},
                "min_spacing_m": {"type": "number", "exclusiveMinimum": 0, "maximum": 200},
                "seed": {"type": "integer"},
                "avoid_paths": {"type": "boolean"},
                "path_clearance_m": {"type": "number", "minimum": 0, "maximum": 50},
                "extra_paths": {"type": "array", "items": {"type": "array", "items": XZ, "minItems": 2, "maxItems": 128}, "maxItems": 16},
                "avoid_entities": {"type": "boolean"},
                "obstacle_clearance_m": {"type": "number", "minimum": 0, "maximum": 50},
                "max_slope_deg": {"type": "number", "minimum": 0, "maximum": 89},
                "min_height_m": {"type": "number"},
                "max_height_m": {"type": "number"},
                "yaw_random": {"type": "boolean"},
                "scale_range": {"type": "array", "items": {"type": "number", "minimum": 0.01, "maximum": 100}, "minItems": 2, "maxItems": 2},
                "scale": VECTOR,
                "rotation_deg": VECTOR,
                "yaw_offset_deg": {"type": "number"},
                "collision": COLLISION_ENUM,
                "tags": TAGS,
                "on_entity": TEXT,
                "offset_xz": XZ,
                "attach_as_child": {"type": "boolean"},
                "at_xz": XZ,
                "search_radius_m": {"type": "number", "minimum": 0, "maximum": 200},
                "align_to_normal": {"type": "boolean"},
                "layout": {"type": "string", "enum": ["line", "grid", "circle", "arc", "along_path"]},
                "from_xz": XZ,
                "to_xz": XZ,
                "origin_xz": XZ,
                "cols": {"type": "integer", "minimum": 1, "maximum": 64},
                "rows": {"type": "integer", "minimum": 1, "maximum": 64},
                "spacing_m": {"type": "number", "exclusiveMinimum": 0, "maximum": 200},
                "spacing_x_m": {"type": "number", "exclusiveMinimum": 0, "maximum": 200},
                "spacing_z_m": {"type": "number", "exclusiveMinimum": 0, "maximum": 200},
                "center_xz": XZ,
                "radius_m": {"type": "number", "exclusiveMinimum": 0, "maximum": 500},
                "start_deg": {"type": "number"},
                "end_deg": {"type": "number"},
                "face_center": {"type": "boolean"},
                "path_id": TEXT,
                "points_xz": {"type": "array", "items": XZ, "minItems": 2, "maxItems": 128},
                "lateral_offset_m": {"type": "number", "minimum": -100, "maximum": 100},
                "both_sides": {"type": "boolean"},
                "face_path": {"type": "boolean"},
                "snap_to_ground": {"type": "boolean"},
                "ground_offset_m": {"type": "number", "minimum": -50, "maximum": 50},
                "align_x": {"type": "string", "enum": ["min", "center", "max"]},
                "align_y": {"type": "string", "enum": ["min", "center", "max"]},
                "align_z": {"type": "string", "enum": ["min", "center", "max"]},
                "distribute_axis": {"type": "string", "enum": ["x", "z"]},
                "face_target": {"type": ["string", "array"]},
                "camera": TEXT,
                "from_m": VECTOR,
                "target": TEXT,
                "strategy": {"type": "string", "enum": ["shift_lateral", "hide"]},
                "kinds": {"type": "array", "items": TEXT, "maxItems": 32},
                "clearance_m": {"type": "number", "minimum": 0, "maximum": 50},
                "max_shift_m": {"type": "number", "exclusiveMinimum": 0, "maximum": 100},
            },
            ("base_revision", "request_id", "action"),
        ),
    ),
    "frame.capture": (
        tr("Render RGB, entity IDs, linear depth and optional occlusion or water layers. Select a camera, position and target, focus or view preset."),
        proj_obj(
            {
                "camera": TEXT,
                "view": VIEW_SPEC,
                "width": {"type": "integer", "minimum": 64, "maximum": 1920},
                "height": {"type": "integer", "minimum": 64, "maximum": 1200},
                "time_s": {"type": "number", "minimum": 0, "maximum": 86400},
                "rendering_driver": {"type": "string", "enum": ["metal", "vulkan"]},
                "output": TEXT,
                "target": TEXT,
                "include_diagnostic_images": {"type": "boolean"},
            }
        ),
    ),
    "frame.capture_grid": (
        tr("Capture multiple views or an orbit in one PNG contact sheet. MCP includes the image."),
        proj_obj(
            {
                "orbit": obj(
                    {
                        "focus": {"type": ["string", "array"]},
                        "count": {"type": "integer", "minimum": 1, "maximum": 8},
                        "azimuths_deg": {"type": "array", "items": {"type": "number"}, "minItems": 1, "maxItems": 8},
                        "elevation_deg": {"type": "number", "minimum": -85, "maximum": 85},
                        "distance_m": {"type": "number", "exclusiveMinimum": 0, "maximum": 500},
                        "fov": {"type": "number", "minimum": 10, "maximum": 120},
                        "include_top": {"type": "boolean"},
                    }
                ),
                "views": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 9,
                    "items": obj({"camera": TEXT, "view": VIEW_SPEC, "label": TEXT}),
                },
                "tile_width": {"type": "integer", "minimum": 128, "maximum": 960},
                "tile_height": {"type": "integer", "minimum": 128, "maximum": 720},
                "columns": {"type": "integer", "minimum": 1, "maximum": 4},
                "time_s": {"type": "number", "minimum": 0, "maximum": 86400},
                "rendering_driver": {"type": "string", "enum": ["metal", "vulkan"]},
                "output": TEXT,
            }
        ),
    ),
    "frame.pick": (
        tr("Inspect entity, historical material, source, color and depth at a pixel measured from the top left."),
        obj({"frame": TEXT, "x": {"type": "integer"}, "y": {"type": "integer"}}, ("frame", "x", "y")),
    ),
    "physics.probe": (
        tr("Probe downward for contact, normal, entity, wetness and friction. Use slide to measure speed and distance for a 1 kg test body in fixed weather."),
        proj_obj(
            {
                "mode": {"type": "string", "enum": ["ray", "slide"]},
                "origin_m": {"type": "array", "minItems": 3, "maxItems": 3, "items": {"type": "number", "minimum": -1000000, "maximum": 1000000}},
                "depth_m": {"type": "number", "minimum": 0.01, "maximum": 1000},
                "time_s": {"type": "number", "minimum": 0, "maximum": 86400},
                "direction_xz": XZ,
                "speed_mps": {"type": "number", "minimum": 0.1, "maximum": 15},
                "duration_s": {"type": "number", "minimum": 0.1, "maximum": 10},
            },
            ("origin_m",),
        ),
    ),
    "playtest.run": (
        tr("Run real input on Station routes or use a custom route in any project. Use move_to with ground or direct navigation. Assert variables, outcomes, events, rules and motion."),
        proj_obj(
            {
                "route": {"type": "string", "enum": [*frames.ROUTE_SCRIPTS, "custom"]},
                "output": TEXT,
                "actions": {
                    "type": "array",
                    "maxItems": 128,
                    "items": {
                        "type": "object",
                        "required": ["type"],
                        "properties": {**NAVIGATION, "type": {"type": "string", "enum": ["move_to", "input", "interact", "look_at", "wait", "capture", "traverse", "checkpoint", "restore"]}},
                        "additionalProperties": True,
                    },
                },
                "assertions": {
                    "type": "array",
                    "maxItems": 64,
                    "items": {
                        "type": "object",
                        "required": ["type"],
                        "properties": {
                            "type": {"type": "string", "enum": ["var", "game_status", "event_fired", "rule_fired", "entity", "player_near", "distance_min"]},
                        },
                        "additionalProperties": True,
                    },
                },
                "headless": {"type": "boolean"},
                "width": {"type": "integer", "minimum": 64, "maximum": 1920},
                "height": {"type": "integer", "minimum": 64, "maximum": 1200},
                "crate_id": TEXT,
                "crate_mass_kg": MASS,
                "light_crate_id": TEXT,
                "heavy_crate_id": TEXT,
                "cargo_mode": {"type": "string", "enum": ["lashed", "loose"]},
                "balance_mode": {"type": "string", "enum": ["offset", "recenter"]},
                "gust_response": {"type": "string", "enum": ["departure_only", "active"]},
                "time_s": {"type": "number", "minimum": 0, "maximum": 86400},
                "wade_waypoints_xz": {"type": "array", "minItems": 1, "maxItems": 8, "items": STATION_XZ},
                "release_from_xz": STATION_XZ,
                "release_bearing_deg": {"type": "number", "minimum": -360, "maximum": 360},
                "log_yaw_deg": {"type": "number", "minimum": -180, "maximum": 180},
                "observe_s": {"type": "number", "minimum": 1, "maximum": 80},
                "require_rock_turn": {"type": "boolean"},
                "raft_load": {"type": "string", "enum": ["empty", "rider"]},
                "rider_mass_kg": {"type": "number", "minimum": 40, "maximum": 85},
                "raft_goal": {"type": "string", "enum": ["shore", "observe"]},
                "sail_plan": {"type": "string", "enum": ["furled", "fixed", "navigate"]},
                "sail_hoist": {"type": "number", "minimum": 0, "maximum": 1},
                "sail_trim_deg": {"type": "number", "minimum": -180, "maximum": 180},
                "helm_mode": {"type": "string", "enum": ["sail_only", "sail_rudder"]},
                "berth_xz": STATION_XZ,
                "rudder_commands": {
                    "type": "array",
                    "maxItems": 64,
                    "items": obj(
                        {
                            "after_push_s": {"type": "number", "minimum": 0, "maximum": 80},
                            "duration_s": {"type": "number", "exclusiveMinimum": 0, "maximum": 80},
                            "angle_deg": {"type": "number", "minimum": -42, "maximum": 42},
                        },
                        ("after_push_s", "duration_s", "angle_deg"),
                    ),
                },
                "headwind_mps": {"type": "number", "minimum": 0.1, "maximum": 30},
                "current_mps": {"type": "number", "minimum": -3, "maximum": 3},
                "stance_across_m": {"type": "number", "minimum": -0.26, "maximum": 0.26},
                "push_speed_mps": {"type": "number", "minimum": 0.8, "maximum": 6},
                "record_movie": {"type": "boolean"},
                "rendering_driver": {"type": "string", "enum": ["metal", "vulkan"]},
            }
        ),
    ),
    "playtest.session": (
        tr("Start, step, observe, reset, stop or list playtest sessions. Physics pauses between decisions. Send input or move_to and request MCP screenshots."),
        proj_obj(
            {
                "action": {"type": "string", "enum": ["start", "step", "observe", "reset", "stop", "list"]},
                "session_id": TEXT,
                "headless": {"type": "boolean"},
                "width": {"type": "integer", "minimum": 64, "maximum": 1920},
                "height": {"type": "integer", "minimum": 64, "maximum": 1200},
                "idle_timeout_s": {"type": "number", "minimum": 5, "maximum": 1800},
                "rendering_driver": {"type": "string", "enum": ["metal", "vulkan"]},
                "steps": {"type": "integer", "minimum": 1, "maximum": 1800},
                "duration_s": {"type": "number", "exclusiveMinimum": 0, "maximum": 30},
                "inputs": {
                    "type": "array",
                    "maxItems": 12,
                    "items": {"type": "string", "enum": ["north", "south", "east", "west", "jump", "glide", "dive", "sprint", "crouch", "climb", "attack", "spin_attack", "guard", "parry", "dodge", "shield_surf", "lock_on", "interact"]},
                },
                "move_to": {"type": ["string", "array"]},
                "tolerance_m": {"type": "number", "minimum": 0.15, "maximum": 20},
                "sprint": {"type": "boolean"},
                "auto_jump": {"type": "boolean"},
                **NAVIGATION,
                "look_yaw_deg": {"type": "number", "minimum": -3600, "maximum": 3600},
                "since_event": NAT,
                "capture": {"type": "boolean"},
                "camera": TEXT,
                "view": VIEW_SPEC,
                "output_png": TEXT,
            },
            ("action",),
        ),
    ),
    "scene.revert": (
        tr("Restore to_revision as a new revision while retaining history."),
        proj_obj({**COMMON, "to_revision": NAT}, ("base_revision", "request_id", "to_revision")),
    ),
}


CHECKS = obj({
    **{"max_" + metric: NAT for metric in ("entities", "lights", "model_triangles", "model_bytes",
                                          "dependency_bytes", "intersections", "floating", "sunk")},
    "require_player": {"type": "boolean"},
    "required_ids": {"type": "array", "items": TEXT, "maxItems": 256},
    "height_exceptions":{"type":"array","maxItems":256,"items":obj({
        "id":TEXT,"reason":TEXT,"min_m":{"type":"number"},"max_m":{"type":"number"}},
        ("id","reason","min_m","max_m"))},
})


def _step_schema(name):
    schema = TOOLS[name][1]
    keys = {k: v for k, v in schema["properties"].items() if k not in COMMON and k != "project"}
    keys["op"] = {"type": "string", "enum": [name]}
    return obj(keys, ["op"] + [k for k in schema["required"] if k in keys])


TOOLS.update({
    "scene.transaction": (
        tr("Apply ordered operations to one snapshot. Set op to the tool name with inline parameters. Preview dry_run frames and verify expected_sha256 on commit."),
        proj_obj({
            **COMMON,
            "steps": {"type": "array", "minItems": 1, "maxItems": 32, "items": {"oneOf": [
                _step_schema(op) for op in ("scene.apply", "asset.place", "asset.remove", "scene.compose")]}},
            "checks": CHECKS, "require_full_placement": {"type": "boolean"},
            "expected_sha256": {"type": "string", "minLength": 64, "maxLength": 64},
            "preview": obj({k: v for k, v in TOOLS["frame.capture"][1]["properties"].items()
                            if k in ("view", "camera", "width", "height", "time_s", "target")}),
        }, ("base_revision", "request_id", "steps")),
    ),
    "project.audit": (
        tr("Audit gameplay, models, export dependencies and budgets. Enable spatial checks for overlap and ground contact. Triangle counts include instances. Bytes count unique models."),
        proj_obj({"checks": CHECKS, "spatial": {"type": "boolean"}}),
    ),
    "scene.history": (
        tr("Page through requests, hashes and changes by descending revision. Include full changes for collaboration and rollback."),
        proj_obj({"limit": {"type": "integer", "minimum": 1, "maximum": 100},
                  "before_revision": {"type": "integer", "minimum": 1}, "include_changes": {"type": "boolean"}}),
    ),
})


PROPOSAL_ID = {"type":"string", "minLength":26, "maxLength":26}
ROUTE_PREVIEW = obj({k:v for k,v in TOOLS["playtest.run"][1]["properties"].items()
                     if k in ("actions","assertions","headless","width","height")}, ("actions",))
ROUTE_PREVIEW["properties"]["route"] = {"type":"string","enum":["custom"]}
PROPOSAL_VIEW = obj({**TOOLS["scene.transaction"][1]["properties"]["preview"]["properties"], "label":TEXT, "min_visible_pixels":NAT})
TOOLS.update({
    "scene.propose": (
        tr("Preview a transaction on an isolated snapshot. Review differences, screenshots, budgets and tests. Failed proposals cannot be accepted. Rebase via from_proposal and a fresh request ID."),
        proj_obj({**{k:v for k,v in TOOLS["scene.transaction"][1]["properties"].items()
                    if k in ("base_revision","request_id","steps","require_full_placement","checks")},
                  "auto_repair":{"type":"boolean","description":tr("Try up to two repairs. Retry direct travel on terrain and move only approved blockers.")},
                  "repair_ids":{"type":"array","minItems":1,"maxItems":64,"items":TEXT},
                  "title":{"type":"string","minLength":1,"maxLength":120},"from_proposal":PROPOSAL_ID,
                  "views":{"type":"array","minItems":1,"maxItems":6,"items":PROPOSAL_VIEW},
                  "routes":{"type":"array","maxItems":6,"items":ROUTE_PREVIEW}},
                 ("base_revision","request_id"))),
    "scene.proposals": (
        tr("List proposals or pass an ID to inspect changes, evidence and tests."),
        proj_obj({"proposal_id":PROPOSAL_ID, "limit":{"type":"integer","minimum":1,"maximum":100},
                  "status":{"type":"string","enum":["pending","failed","accepted","rejected","stale"]}})),
    "scene.accept": (
        tr("Check base and candidate hashes, then commit the pending proposal atomically. Accepted requests are idempotent."),
        proj_obj({"proposal_id":PROPOSAL_ID,"base_revision":NAT,"request_id":REQUEST},("proposal_id",))),
    "scene.reject": (
        tr("Reject a proposal and keep review evidence. Preserve the scene."),
        proj_obj({"proposal_id":PROPOSAL_ID},("proposal_id",))),
})


# The same validated definitions drive the CLI, MCP and the workbench.
EXTENSIONS = {}
for _module in ("world23", "studio23", "creation23", "expedition24", "story25", "camera25", "atlas30"):
    if not Path(__file__).with_name(_module + ".py").is_file():
        continue
    _handler = importlib.import_module("." + _module, __package__)
    _tools = _handler.TOOLS if hasattr(_handler, "TOOLS") else _handler.definitions(sys.modules[__name__])
    if TOOLS.keys() & _tools.keys():
        raise RuntimeError("Duplicate tool name: " + repr(TOOLS.keys() & _tools.keys()))
    TOOLS.update(_tools)
    EXTENSIONS.update(dict.fromkeys(_tools, _handler))


def definitions():
    return [{"name": name, "description": description, "inputSchema": schema} for name, (description, schema) in TOOLS.items()]


def validate(value, schema, path="params"):
    if "oneOf" in schema:
        for option in schema["oneOf"]:
            if isinstance(value, dict) and value.get("op") in option["properties"]["op"]["enum"]:
                return validate(value, option, path)
        valid_ops = [opt["properties"]["op"]["enum"][0] for opt in schema["oneOf"]]
        raise Fault("invalid_params", tr("Unknown edit operation"), field=path, expected=valid_ops)
    expected = schema["type"]
    supported = expected if isinstance(expected, list) else [expected]
    kinds = {str: "string", dict: "object", list: "array", float: "number", int: "integer", bool: "boolean", type(None): "null"}
    actual = kinds.get(type(value))
    if actual not in supported and not (actual == "integer" and "number" in supported):
        raise Fault("invalid_params", tr("Invalid parameter type"), field=path, expected=expected, actual=actual)
    if "enum" in schema and value not in schema["enum"]:
        raise Fault("invalid_params", tr("Unsupported value"), field=path, expected=schema["enum"], actual=value)
    if actual == "object":
        if value.get("type")=="traverse":
            validate({k:v for k,v in value.items() if k!="type"},obj({
                "mode":{"type":"string","enum":["ground","walk","climb","glide","swim","interact"]},
                "xz":XZ,"max_ticks":{"type":"integer","minimum":1,"maximum":18000},
                "deadline":{"type":"integer","minimum":1,"maximum":72000},
                "entity":TEXT,"tolerance_m":{"type":"number","minimum":.2,"maximum":2}
            },("mode","xz")),path)
        if value.get("type") == "capture" and "label" in value:
            label = value["label"]
            if (not isinstance(label, str) or not label or label in (".", "..") or len(label.encode()) > 180
                    or "/" in label or "\\" in label or any(ord(ch) < 32 for ch in label)):
                raise Fault("invalid_params", tr("Use a short screenshot label without paths"), field=path + ".label")
        req = schema.get("required", [])
        props = schema.get("properties", {})
        missing = sorted(set(req) - value.keys())
        allow_extra = schema.get("additionalProperties", True)
        unknown = [] if allow_extra is not False else sorted(value.keys() - props.keys())
        if missing or unknown:
            raise Fault("invalid_params", tr("Unexpected or missing fields"), field=path, missing=missing, unknown=unknown)
        for key, item in value.items():
            if key in props:
                validate(item, props[key], f"{path}.{key}")
            elif isinstance(allow_extra, dict):
                validate(item, allow_extra, f"{path}.{key}")
    elif actual in ("array", "string"):
        suffix = "Items" if actual == "array" else "Length"
        if not schema.get("min" + suffix, 0) <= len(value) <= schema.get("max" + suffix, sys.maxsize):
            raise Fault("invalid_params", tr("Invalid parameter length"), field=path)
        if actual == "array" and "items" in schema:
            for index, item in enumerate(value):
                validate(item, schema["items"], f"{path}[{index}]")
    elif actual in ("number", "integer"):
        if not state.finite_number(value):
            raise Fault("invalid_params", tr("Expected a finite number"), field=path)
        if "minimum" in schema and value < schema["minimum"]:
            raise Fault("invalid_params", tr("Number out of range"), field=path, minimum=schema["minimum"], actual=value)
        if "maximum" in schema and value > schema["maximum"]:
            raise Fault("invalid_params", tr("Number out of range"), field=path, maximum=schema["maximum"], actual=value)
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            raise Fault("invalid_params", tr("Value must exceed the lower bound"), field=path, exclusiveMinimum=schema["exclusiveMinimum"], actual=value)
        if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
            raise Fault("invalid_params", tr("Value must be below the upper bound"), field=path, exclusiveMaximum=schema["exclusiveMaximum"], actual=value)


def _describe_project():
    doc = state.load()
    result = {
        "engine": "Venus",
        "version": "3.0.0",
        "protocol_version": 1,
        "authoring": {"model_format": "GLB 2.0 static", "model_search": {"category": "model"},
                       "atomic_steps": ["scene.apply", "scene.compose", "asset.place", "asset.remove"],
                       "candidate_preview": "scene.transaction", "proposal_review": ["scene.propose","scene.proposals","scene.accept","scene.reject"],
                       "regional_world": ["atlas.plan","atlas.create","atlas.inspect","atlas.route","atlas.revise","atlas.verify"],
                       "navigation": ["direct", "ground"], "model_sources": "model.sources", "max_steps": 32, "max_changes": 2048,
                       "max_entities": 1_000_000, "audit": "project.audit", "history": "scene.history"},
        "scene": doc["id"],
        "name": doc["name"],
        "layout": doc.get("layout", "station"),
        "revision": doc["revision"],
        "content_sha256": state.content_hash(doc),
        "entity_count": len(doc["entities"]),
        "cameras": state.cameras(doc),
        "coordinates": "right-handed metres, Y up, camera forward -Z; pixels start at top-left; parented entities use parent-local coordinates",
        "environment": state.environment_info(doc),
        "worker": {"enabled": worker.enabled(), "idle_timeout_s": worker.idle_timeout_s()},
        "scene_operations": [
            "set",
            "translate",
            "rotate",
            "bind",
            "replace_model",
            "add_crate",
            "add_primitive",
            "add_light",
            "duplicate_entity",
            "remove_entity",
            "camera_set",
            "camera_remove",
            "terrain_sculpt",
            "add_path",
            "update_path",
            "model_lock",
            "add_player",
            "component_set",
            "component_remove",
            "gameplay_set",
            "rule_set",
            "rule_remove",
            "script_set",
            "script_remove",
        ],
        "compose_actions": ["scatter", "place_on_surface", "arrange", "align", "clear_sightline"],
        "terrain_stamps": list(terrain.STAMP_TYPES),
        "primitive_shapes": list(state.PRIMITIVE_SHAPES),
        "collision_modes": list(state.COLLISION_MODES),
        "render_styles": list(state.RENDER_STYLES),
        "palettes": list(state.PALETTES),
        "venus_physics": {
            "profile": "venus_physics_profile.json",
            "materials": list(state.PHYSICS_MATERIALS),
            "fluids": ["water", "hotwater", "lava", "bog"],
            "components": ["water_volume", "wind_zone", "aerofoil", "hydrofoil", "thruster", "joint", "fire_source", "buoyancy"],
            "deep_water_features": [
                "27-voxel sub-volume Archimedes quadrature & exact center of buoyancy",
                "directional hydrodynamic added mass & rotational added inertia",
                "3-train Gerstner deep-water dispersion waves with exp(-k*depth) orbital velocity",
                "von Karman water-entry slamming impact & dynamic splash rings / bubble plumes",
                "stratified thermocline currents, Rankine oceanic whirlpools & underwater vents",
                "Magnus underwater lift & flat-plate sinking glide hydrodynamics",
                "player high-cliff plunge dive, active deep diving ('dive'), oxygen/breath & resurfacing",
            ],
            "player_abilities": ["paraglider (input 'glide' or airborne 'jump')", "thermal_updraft_climb", "swimming", "deep_diving (input 'dive')", "plunge_dive", "wading", "rigid_body_push"],
            "js_bindings": ["world.applyImpulse", "world.applyForce", "world.setThruster", "world.setRudderAngle", "world.getBodyState", "world.sampleWind", "world.sampleWater"],
        },
        "venus_action_system": {
            "profile": "venus_action_profile.json",
            "animation_bank": "ArtLibrary/Animation/PlayerClipData.bin (streamed skeletal clips + quaternion crossfade + upper-body layer mask + BAEV events)",
            "virtual_inputs": ["north", "south", "east", "west", "jump", "sprint", "crouch", "climb", "glide", "dive", "attack", "spin_attack", "guard", "parry", "dodge", "shield_surf", "lock_on", "interact"],
            "abilities": [
                "stamina_wheel (sprint, climb, climb_jump, paraglide, swim_dash, charge_spin)",
                "free_climbing (4-way wall climb, climb-jump burst, wet-wall slip, automatic ledge clamber)",
                "stealth_crouch (1.55m->1.05m dynamic capsule height + 60% enemy/patrol stealth reduction)",
                "shield_surfing (downhill carving, low-friction momentum, ramp jump to paraglider)",
                "melee_combat (4-hit sword combo, dash slash, aerial jump-slam shockwave, 360-deg charged spin attack, rigid-body physics knockback)",
                "defense_evasion (lock-on targeting, shield guard with upper-body layer blend, perfect shield parry & projectile reflection, backflip/sidestep i-frames, Flurry Rush 0.22x bullet-time)",
            ],
            "components": ["combatant", "damageable"],
            "eca_events": ["on_player_action", "on_player_attack", "on_player_damage", "on_hit", "on_defeat", "on_parry", "on_flurry_rush"],
            "eca_actions": ["play_animation", "damage_entity", "heal_player", "set_stamina"],
            "js_bindings": ["world.playerState", "world.playAnimation", "world.damageEntity", "world.getCombatantState"],
        },
        "gameplay": {
            "component_types": list(logic.COMPONENT_TYPES),
            "rule_events": list(logic.EVENT_TYPES),
            "rule_actions": list(logic.ACTION_TYPES),
            "condition_ops": list(logic.CONDITION_OPS),
            "playtest_modes": ["route", "custom", "session"],
            "variable_count": len(doc.get("gameplay", {}).get("variables", {})),
            "rule_count": len(doc.get("gameplay", {}).get("rules", [])),
            "script_count": len(doc.get("gameplay", {}).get("scripts", [])),
            "component_count": sum(len(e.get("components", [])) for e in doc["entities"]),
        },
        "rafting": {
            "route": "raft_passage",
            "timbers": ["prop.raft.log_a", "prop.raft.log_b"],
            "hull": "prop.raft",
            "observer": "camera.bridge.raft",
            "actions": ["lash", "shove", "jump", "paddle"],
            "telemetry": "trajectory.json samples hull pose, waterline draft of both timbers, deck support and drift at 20 Hz",
        },
        "sailing": {
            "route": "sail_passage",
            "entity": "prop.raft.sail",
            "wind": "env.valley",
            "observer": "camera.bridge.sail",
            "actions": ["hoist", "furl", "trim_left", "trim_right"],
            "plans": ["furled", "fixed", "navigate"],
            "sail_hoist": "0..1 of deployed area",
            "sail_trim_deg": "fixed yard orientation relative to the bow, positive toward local +Z",
            "telemetry": "world XZ track, hull roll, apparent air, pressure force and its world point, deployment and trim at 20 Hz",
        },
        "steering": {
            "route": "tack_to_berth",
            "entity": "prop.raft.rudder",
            "observer": "camera.bridge.sail",
            "actions": ["lower_rudder", "rudder_left", "rudder_right", "moor"],
            "modes": ["sail_only", "sail_rudder"],
            "berth": frames.STEERING["berth"],
            "trial_defaults": frames.STEERING["trial"],
            "target_override": "berth_xz in world metres, shallow north bank downstream of rock.02",
            "rudder_commands": "Optional ordered, non-overlapping {after_push_s, duration_s, angle_deg} overrides. Outside a window the AI helm resumes. Range -42 to +42 degrees.",
            "telemetry": "20 Hz hull position, heading, speed through water and over ground, foil forces, tack changes and docking error at rest",
        },
        "editable_fields": {
            "material.base_color": "sRGB #RRGGBB",
            "material.roughness": "0..1",
            "material.metallic": "0..1",
            "material.emission_color": "sRGB #RRGGBB",
            "material.emission_energy": "0..16",
            "transform.offset_m": "XYZ metres from authored placement (or parent-local when parented)",
            "transform.rotation_deg": "Euler XYZ degrees [-3600, 3600]",
            "transform.scale": "XYZ scale multipliers [0.01, 100]",
            "visible": "boolean visibility toggle",
            "parent": "parent entity ID or null",
            "name": "display name string (1..120 chars)",
            "tags": "string array (max 32 tags)",
            "collision.mode": list(state.COLLISION_MODES),
            "light.color": "sRGB #RRGGBB (light entities)",
            "light.energy": "0..32 (light entities)",
            "light.range_m": "0.1..200 m (light entities)",
            "light.spot_angle_deg": "1..89 deg (spot light entities)",
            "light.shadow": "boolean (light entities)",
            "path.width_m": "0.4..30 m road/path ribbon width",
            "path.elevation_offset_m": "0.01..0.5 m lift above terrain",
            "player.move_speed_mps": "1..15 m/s walking speed",
            "player.sprint_speed_mps": "2..22 m/s sprint speed",
            "player.jump_speed_mps": "1..15 m/s jump velocity",
            "physics.mass_kg": "1..200 kg for crates, 0.1..2000 kg for rigid primitives",
            "physics.material": f"{list(state.PHYSICS_MATERIALS)}, Venus Dynamics friction/restitution/buoyancy material",
            "physics.restitution": "0..1 bounciness coefficient",
            "physics.buoyancy_scale": "0..10 buoyancy multiplier",
            "physics.drag": "0..10 aerodynamic drag multiplier",
            "physics.dry_friction": "0..1, surface friction at zero wetness",
            "physics.wet_friction": "0..1, surface friction at full wetness",
            "time_of_day_hours": "[0,24) local solar hours, 12 noon, 18.5 dusk",
            "weather": list(state.WEATHERS),
            "rain_intensity": "0..1, target precipitation in rain weather; zero stops new drops",
            "rain_transition_s": "0..120 seconds to reach a new target from the current rain rate; zero switches instantly",
            "water.flow_speed_mps": "-3..3 m/s along the creek, positive east (+X), negative west; zero pauses advection",
            "water.ripple_height_m": "0..0.12 m base-wave amplitude; rain impacts add independent surface displacement",
            "water.ripple_wavelength_m": "0.5..3 m crest spacing",
            "sun_strength": "0..4, profile multiplier",
            "ambient_strength": "0..4, profile multiplier",
            "wind_direction_deg": "[0,360), downwind bearing: 0 north (-Z), 90 east (+X)",
            "wind_speed_mps": "0..30 m/s, zero is still air",
            "far_fog_strength": "0..1, distance fog beyond the wind tower",
            "render_style": f"{list(state.RENDER_STYLES)}, default 'venus' (Venus cel+painterly hybrid)",
            "palette": f"{list(state.PALETTES)}, Venus environment palette preset",
            "exposure": "0..3, HDR filmic exposure multiplier (default 1.08)",
            "saturation": "0..2.5, vibrance-protected color grading saturation (Venus default 1.175)",
            "bloom_intensity": "0..3, 3-mip warm-apricot Venus bloom multiplier (default 1.0)",
            "ssao_strength": "0..1, sky-tinted screen-space crevice occlusion strength (default 0.42)",
            "cloud_shadows": "0..2, drifting open-world cumulus cloud shadow multiplier (default 1.0)",
            "rim_strength": "0..2, luminous Venus silhouette rim-light intensity (default 0.62)",
            "fog_height_density": "0..2, low-lying valley height fog (YFog) multiplier (default 1.0)",
            "sun_shafts": "0..2, screen-space volumetric sun shaft multiplier (default 1.0)",
        },
        "project": str(workspace.MANIFEST),
        "library": str(workspace.LIBRARY),
        "source": str(workspace.SOURCE),
        "tools": definitions(),
    }
    result["available_routes"] = list(frames.ROUTE_SCRIPTS)
    if not any(e["kind"] == "crate" for e in doc["entities"]):
        result["available_routes"].remove("crate_push")
    masses = [e.get("physics", {}).get("mass_kg", state.CRATE_MASS_KG) for e in doc["entities"] if e["kind"] == "crate"]
    if not (any(m <= 24 for m in masses) and any(m > 24 for m in masses)):
        for r in ("freight_carry", "freight_voyage", "freight_balance", "freight_gust"):
            result["available_routes"].remove(r)
    result["cargo_controls"] = {
        "lift_limit_kg": 24,
        "lift_place": "C",
        "push": "V + movement",
        "lash_unlash": "T",
        "freight_helm": "H",
        "freight_lines": "B",
        "release_all_straps_at_helm": "X",
        "balance_readout": "O",
        "lower_cargo_stop_at_pier": "N",
        "gust_while_sailing": "Y",
    }
    result["character_animation"] = {
        "rig": "Rigs/PlayerRig.json",
        "avatar": "Procedural courier",
        "optional_mannequin": "Rigs/TrailBot.glb",
        "rig_index": "Rigs/NativeRigIndex.json",
        "clips": "Animation/PlayerClipIndex.json",
        "tools": ["animation.rigs", "animation.query", "animation.sample"],
    }
    if doc.get("layout") == "blank":
        result["available_routes"] = []
        for key in ("rafting", "sailing", "steering"):
            result.pop(key)
    return result


# Project resolution is process-wide, including nested calls by tools.
# File locks in state.mutate handle independent CLI / Studio processes.
_call_lock = threading.RLock()


def call(name, params):
    with _call_lock:
        return _dispatch(name, params)


def _dispatch(name, params):
    if not isinstance(name, str) or name not in TOOLS:
        raise Fault("method_missing", tr("Unknown tool"), method=name, available=list(TOOLS))
    validate(params, TOOLS[name][1])
    if name in ("animation.query", "animation.sample", "animation.rigs"):
        from . import animation
        return {"animation.query": animation.query, "animation.sample": animation.sample, "animation.rigs": animation.rigs}[name](params)
    if name == "project.create":
        return workspace.create(params["directory"], params["name"], params.get("template", "blank"), open_project=params.get("open", False))
    if name == "project.open":
        return workspace.select(params["project"])
    if name == "asset.export_texture":
        return library.export_texture(params)
    if name == "frame.pick":
        return frames.pick(params)

    project_override = params.get("project")
    clean = {k: v for k, v in params.items() if k != "project"}
    with workspace.use_project(project_override):
        if name in EXTENSIONS:
            return EXTENSIONS[name].dispatch(name, clean)
        if name in ("scene.propose","scene.proposals","scene.accept","scene.reject"):
            from . import proposals
            return proposals.dispatch(name,clean)
        if name in model_sources.TOOLS:
            return model_sources.invoke(name, clean)
        if name in modeling.TOOLS:
            return modeling.invoke(name, clean)
        if name == "model.import":
            return models.import_model(clean)
        if name == "asset.search":
            return models.search(clean) if clean.get("category") == "model" else library.search(clean)
        if name == "asset.describe":
            row = library.get(clean["id"])
            return dict(row, library_root=str(workspace.LIBRARY)) if row.get("thumbnail") else row
        if name == "build.export":
            from .distribution import export_game
            return export_game(clean["output"])
        if name == "project.describe":
            return _describe_project()
        if name == "scene.history":
            return pipeline.history(clean)
        if name == "project.audit":
            doc = state.load()
            report = pipeline.inspect_scene(doc, clean.get("checks", {}), spatial=clean.get("spatial", False), dependencies=True)
            report["model_sources"] = model_sources.manifest(doc)
            return {**report, "revision": doc["revision"], "content_sha256": state.content_hash(doc)}
        if name == "scene.query":
            return state.query(clean)
        if name == "scene.spatial":
            return frames.spatial(clean)
        if name == "physics.probe":
            return frames.physics_probe(clean)
        if name == "frame.capture":
            return frames.capture(clean)
        if name == "frame.capture_grid":
            return frames.capture_grid(clean)
        if name == "playtest.run":
            return frames.playtest(clean)
        if name == "playtest.session":
            return playtest_live.session(clean)
        if name == "logic.validate":
            doc = state.load()
            report = logic.validate_scene_logic(doc)
            return {**report, "scene": doc["id"], "revision": doc["revision"], "content_sha256": state.content_hash(doc)}
        return state.mutate(name, clean)


def invoke(name, params):
    try:
        return {"ok": True, "result": call(name, params)}
    except Fault as err:
        return {"ok": False, "error": err.info}
    except subprocess.TimeoutExpired as err:
        return {"ok": False, "error": {"code": "timeout", "message": tr("Subprocess timed out"), "seconds": err.timeout}}
    except subprocess.CalledProcessError as err:
        return {"ok": False, "error": {"code": "process_failed", "message": tr("Subprocess failed"), "exit_code": err.returncode}}
    except (ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError) as err:
        return {"ok": False, "error": {"code": "invalid_data", "message": str(err)[:500]}}
    except OSError as err:
        return {"ok": False, "error": {"code": "io_error", "message": str(err)}}


def _append_image(content, path):
    p = Path(path)
    if p.is_file():
        suffix = p.suffix.lower()
        mime = "image/jpeg" if suffix in (".jpg", ".jpeg") else ("image/webp" if suffix == ".webp" else "image/png")
        content.append({"type": "image", "mimeType": mime, "data": base64.b64encode(p.read_bytes()).decode("ascii")})


def mcp():
    restricted = os.environ.get("VENUS_CREATION_RUN")
    if restricted is not None:
        from . import creation23
    versions = ("2025-11-25", "2025-06-18")
    for line in sys.stdin:
        rid = None
        try:
            req = json.loads(line)
            if not isinstance(req, dict) or req.get("jsonrpc") != "2.0":
                raise ValueError("Invalid JSON-RPC request")
            if "id" not in req:
                continue
            rid = req["id"]
            name = req.get("method")
            params = req.get("params", {})
            if not isinstance(params, dict):
                raise ValueError("params must be an object")
            if name == "initialize":
                version = params.get("protocolVersion")
                result = {
                    "protocolVersion": version if version in versions else versions[0],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "venus", "version": "3.0.0"},
                }
            elif name == "ping":
                result = {}
            elif name == "tools/list":
                result = {"tools": definitions() if restricted is None else creation23.broker_definitions()}
            elif name == "tools/call":
                tool = params.get("name")
                if not isinstance(tool, str):
                    raise ValueError("missing tool name")
                arguments = params.get("arguments", {})
                reply = (invoke(tool, arguments) if restricted is None
                         else creation23.broker_invoke(restricted, tool, arguments))
                content = [{"type": "text", "text": json.dumps(reply, ensure_ascii=False)}]
                if reply["ok"]:
                    res = reply["result"]
                    if tool in ("review.compare","creation.offer"):
                        for candidate in res.get("candidates", []):
                            for view in candidate.get("views", [])[:2]:
                                _append_image(content, view["after"])
                    elif tool in ("scene.propose", "scene.proposals", "review.submit") and res.get("views"):
                        for pair in res["views"][:3]:
                            for key in ("before","after"):
                                _append_image(content, pair[key])
                    elif tool == "scene.transaction" and res.get("preview"):
                        _append_image(content, res["preview"]["rgb"])
                    elif tool == "frame.capture":
                        _append_image(content, res["rgb"])
                        if arguments.get("include_diagnostic_images"):
                            for extra in ("mask", "water_layers", "rain_water"):
                                if extra in res:
                                    _append_image(content, res[extra])
                    elif tool == "frame.capture_grid":
                        _append_image(content, res["grid_png"])
                    elif tool == "playtest.run" and res.get("preview_png"):
                        _append_image(content, res["preview_png"])
                    elif tool == "playtest.session" and res.get("screenshot_png"):
                        _append_image(content, res["screenshot_png"])
                    elif tool == "asset.describe" and arguments.get("include_thumbnail") and res.get("thumbnail"):
                        try:
                            _append_image(content, library.member(res["thumbnail"], Path(res["library_root"])) if "library_root" in res else library.member(res["thumbnail"]))
                        except Fault:
                            pass
                    elif tool == "asset.search" and arguments.get("contact_sheet") and res.get("contact_sheet_png"):
                        _append_image(content, res["contact_sheet_png"])
                if restricted is not None:
                    reply = creation23.redact(reply)
                    content[0]["text"] = json.dumps(reply,ensure_ascii=False)
                result = {"content": content, "structuredContent": reply, "isError": not reply["ok"]}
            else:
                print(json.dumps({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "Method not found"}}), flush=True)
                continue
            response = {"jsonrpc": "2.0", "id": rid, "result": result}
        except json.JSONDecodeError:
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        except (ValueError, TypeError, KeyError, OSError, RecursionError) as err:
            response = {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": str(err)}}
        print(json.dumps(response, ensure_ascii=False), flush=True)
