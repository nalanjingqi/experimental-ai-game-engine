"""AI-native design-scale scene composition macros compiled to atomic, revertible scene edits."""
from .i18n import tr
import copy
import math
import random

from . import frames, library, state, terrain
from .state import Fault


def _next_id(prefix, used):
    idx = 1
    while True:
        cand = f"{prefix}_{idx:02d}"
        if cand not in used:
            used.add(cand)
            return cand
        idx += 1


def _collect_paths(doc, extra_paths=None):
    """Return list of (points_xz, half_width_m) for all roads/trails in the scene."""
    corridors = []
    for e in doc["entities"]:
        if e["kind"] == "trail":
            for pts in e.get("paths", []):
                if len(pts) >= 2:
                    corridors.append((pts, 1.2))
        elif e["kind"] == "path":
            pts = e.get("path", {}).get("points_xz", [])
            if len(pts) >= 2:
                corridors.append((pts, float(e["path"].get("width_m", 2.4)) * 0.5))
    for ep in extra_paths or []:
        if len(ep) >= 2:
            corridors.append((ep, 1.0))
    return corridors


def _collect_obstacles(doc):
    """Return list of (x, z, radius_m) for existing non-ground scene obstacles."""
    ignored = {"terrain", "blank_ground", "water", "trail", "path", "ridge", "grass", "light"}
    obstacles = []
    for e in doc["entities"]:
        if e["kind"] in ignored or e.get("visible") is False:
            continue
        off = e.get("offset_m", [0.0, 0.0, 0.0])
        x = float(e["at"][0]) + float(off[0])
        z = float(e["at"][1]) + float(off[2])
        if e["kind"] == "primitive":
            p = e.get("primitive", {})
            sc = state.effective_scale(e)
            if "size_m" in p:
                r = 0.5 * math.hypot(float(p["size_m"][0]) * sc[0], float(p["size_m"][2]) * sc[2])
            else:
                r = float(p.get("radius_m", 0.5)) * max(sc[0], sc[2])
        elif e["kind"] in ("cabin", "tower", "tower_roof"):
            r = 3.2
        elif e["kind"] == "bridge":
            r = 5.2
        elif e["kind"] == "rock":
            r = float(e.get("size", 1.0)) * 1.4
        elif e["kind"] == "library":
            r = 1.2 * max(state.effective_scale(e)[0], state.effective_scale(e)[2])
        else:
            r = 0.9
        obstacles.append((x, z, max(0.5, r)))
    return obstacles


def _dist_to_polyline(x, z, pts):
    best_d2 = float("inf")
    for i in range(len(pts) - 1):
        ax, az = float(pts[i][0]), float(pts[i][1])
        bx, bz = float(pts[i + 1][0]), float(pts[i + 1][1])
        vx, vz = bx - ax, bz - az
        l2 = vx * vx + vz * vz
        t = 0.0 if l2 <= 1e-12 else max(0.0, min(1.0, ((x - ax) * vx + (z - az) * vz) / l2))
        px, pz = ax + vx * t, az + vz * t
        d2 = (x - px) * (x - px) + (z - pz) * (z - pz)
        if d2 < best_d2:
            best_d2 = d2
    return math.sqrt(best_d2)


def _sample_polyline(pts, spacing_m):
    """Sample (x, z, tx, tz) along a polyline at uniform spacing_m intervals."""
    samples = []
    if len(pts) < 2:
        return samples
    seg_lengths = []
    total = 0.0
    for i in range(len(pts) - 1):
        dx = float(pts[i + 1][0]) - float(pts[i][0])
        dz = float(pts[i + 1][1]) - float(pts[i][1])
        seg_len = math.hypot(dx, dz)
        seg_lengths.append((seg_len, dx, dz))
        total += seg_len
    if total <= 1e-6:
        return samples
    d = 0.0
    while d <= total + 1e-6 and len(samples) < 128:
        rem = min(d, total)
        acc = 0.0
        for i, (seg_len, dx, dz) in enumerate(seg_lengths):
            if seg_len <= 1e-9:
                continue
            if acc + seg_len >= rem - 1e-9 or i == len(seg_lengths) - 1:
                t = max(0.0, min(1.0, (rem - acc) / seg_len))
                x = float(pts[i][0]) + dx * t
                z = float(pts[i][1]) + dz * t
                samples.append((x, z, dx / seg_len, dz / seg_len))
                break
            acc += seg_len
        d += spacing_m
    return samples


def _binding(spec):
    from . import model_sources
    binding = library.binding(spec["asset"])
    return model_sources.placement(binding,spec)


def _make_item_entity(doc, entities_map, eid, name, spec, at_xz, at_y=None, rotation_deg=None, scale=None, parent=None, collision=None, tags=None):
    if not state.valid_entity_id(eid):
        raise Fault("invalid_entity_id", tr("Entity ID including suffix must fit 80 characters"), id=eid)
    code = state.allocate_pick_code(entities_map)
    extra_tags = list(tags or [])
    if "asset" in spec:
        binding = spec.get("_binding") or _binding(spec)
        ent = {
            "id": eid,
            "name": name or binding["name"],
            "kind": "library",
            "asset": binding,
            "at": [float(at_xz[0]), float(at_xz[1])],
            "pick_code": code,
            "tags": list(dict.fromkeys(["library", binding["category"], *extra_tags])),
            "material": {"base_color": "#FFFFFF", "roughness": 0.8},
        }
        col = collision if collision is not None else spec.get("collision")
        if col and col != "none":
            ent["collision"] = {"mode": col}
    else:
        prim_src = spec["primitive"]
        shape = prim_src["shape"]
        prim = {"shape": shape, "anchor": prim_src.get("anchor", "bottom")}
        if shape in ("box", "ramp", "plane"):
            prim["size_m"] = [float(v) for v in prim_src.get("size_m", [1.0, 1.0, 1.0] if shape != "plane" else [4.0, 0.0, 4.0])]
        elif shape == "sphere":
            prim["radius_m"] = float(prim_src.get("radius_m", 0.5))
        elif shape in ("cylinder", "capsule"):
            prim["radius_m"] = float(prim_src.get("radius_m", 0.5))
            prim["height_m"] = float(prim_src.get("height_m", 1.5))
        ent = {
            "id": eid,
            "name": name or f"{shape} ({eid})",
            "kind": "primitive",
            "at": [float(at_xz[0]), float(at_xz[1])],
            "pick_code": code,
            "tags": list(dict.fromkeys(["primitive", shape, *prim_src.get("tags", []), *extra_tags])),
            "primitive": prim,
            "material": state.build_material_dict(prim_src.get("material")),
            "collision": {"mode": collision or prim_src.get("collision", "auto")},
        }
        if prim_src.get("body") == "rigid":
            ent["physics"] = {"body": "rigid", "mass_kg": float(prim_src.get("mass_kg", 10.0))}
    if at_y is not None:
        ent["at_y"] = float(at_y)
    if rotation_deg is not None:
        rot = [float(v) if v else 0.0 for v in rotation_deg]
        if any(rot):
            ent["rotation_deg"] = rot
    if scale is not None:
        sc = [float(v) for v in scale]
        if sc != [1.0, 1.0, 1.0]:
            ent["scale"] = sc
    if parent is not None:
        ent["parent"] = parent
    return ent


def _normal_to_euler_deg(normal, yaw_deg=0.0):
    nx, ny, nz = normal
    yaw = math.radians(yaw_deg)
    # Project normal into local frame rotated by yaw around Y.
    cy, sy = math.cos(yaw), math.sin(yaw)
    lx = nx * cy - nz * sy
    lz = nx * sy + nz * cy
    pitch = math.degrees(math.atan2(lz, max(ny, 1e-5)))
    roll = -math.degrees(math.atan2(lx, max(ny, 1e-5)))
    return [pitch, yaw_deg, roll]


def _execute_scatter(doc, params):
    prefix = params.get("prefix", "scatter.item")
    if not state.valid_entity_id(prefix):
        raise Fault("invalid_entity_id", tr("Invalid entity prefix"), prefix=prefix)
    count = int(params.get("count", 16))
    min_spacing = float(params.get("min_spacing_m", 2.5))
    rng = random.Random(int(params.get("seed", doc.get("seed", 7241))))
    max_slope = float(params.get("max_slope_deg", 28.0))
    min_h = params.get("min_height_m")
    max_h = params.get("max_height_m")
    avoid_paths = bool(params.get("avoid_paths", True))
    path_clear = float(params.get("path_clearance_m", 2.2))
    avoid_obs = bool(params.get("avoid_entities", True))
    obs_clear = float(params.get("obstacle_clearance_m", 1.5))
    yaw_random = bool(params.get("yaw_random", True))
    default_scale_range = params.get("scale_range", [0.9, 1.1])
    default_collision = params.get("collision")
    extra_tags = params.get("tags", [])

    # Normalize candidate specs
    candidates = []
    if "assets" in params and params["assets"]:
        for item in params["assets"]:
            if isinstance(item, str):
                candidates.append({"asset": item, "weight": 1.0, "scale_range": default_scale_range, "collision": default_collision})
            else:
                if not isinstance(item, dict) or not isinstance(item.get("asset"), str) or set(item) - {"asset", "weight", "scale_range", "collision","source_id","version","locked"}:
                    raise Fault("invalid_params", tr("Use asset IDs or objects containing asset"))
                if not state.finite_number(item.get("weight", 1)) or not 0 < item.get("weight", 1) <= 1e6:
                    raise Fault("invalid_params", tr("Weight must be positive and at most 1000000"))
                if "collision" in item and item["collision"] not in state.COLLISION_MODES:
                    raise Fault("invalid_params", tr("Unknown collision mode"))
                if ("version" in item and type(item["version"]) is not int or
                        "locked" in item and type(item["locked"]) is not bool or
                        "source_id" in item and (not isinstance(item["source_id"],str) or not item["source_id"])):
                    raise Fault("invalid_params", tr("Invalid source, version or lock"))
                candidates.append({
                    **{k:item[k] for k in ("source_id","version","locked") if k in item},
                    "asset": item["asset"],
                    "weight": float(item.get("weight", 1.0)),
                    "scale_range": item.get("scale_range", default_scale_range),
                    "collision": item.get("collision", default_collision),
                })
    elif "primitive" in params:
        candidates.append({"primitive": params["primitive"], "weight": 1.0, "scale_range": default_scale_range, "collision": default_collision})
    else:
        raise Fault("invalid_params", tr("scatter needs assets or primitive"))
    for candidate in candidates:
        bounds = candidate["scale_range"]
        if not isinstance(bounds, list) or len(bounds) != 2 or not all(map(state.finite_number, bounds)) or not 0.01 <= bounds[0] <= bounds[1] <= 100:
            raise Fault("invalid_params", tr("Use two ascending scale values from 0.01 to 100"))
        if "asset" in candidate:
            candidate.update({k:params[k] for k in ("source_id","version","locked") if k in params and k not in candidate})
            candidate["_binding"] = _binding(candidate)
    weights = [c["weight"] for c in candidates]

    region = params.get("region")
    bounds = params.get("bounds_xz")
    if not region and not bounds:
        raise Fault("invalid_params", tr("Specify region or bounds_xz for scatter"))

    def sample_xz():
        if region:
            cx, cz = float(region["center_xz"][0]), float(region["center_xz"][1])
            r = float(region["radius_m"])
            ang = rng.uniform(0.0, math.tau)
            rad = r * math.sqrt(rng.random())
            return cx + math.cos(ang) * rad, cz + math.sin(ang) * rad
        x0, z0, x1, z1 = map(float, bounds)
        return rng.uniform(min(x0, x1), max(x0, x1)), rng.uniform(min(z0, z1), max(z0, z1))

    corridors = _collect_paths(doc, params.get("extra_paths")) if avoid_paths else []
    obstacles = _collect_obstacles(doc) if avoid_obs else []
    entities_map = {e["id"]: e for e in doc["entities"]}
    used_ids = set(entities_map)
    placed_pts = []
    changes = []
    created_ids = []
    rejected = {"path": 0, "obstacle": 0, "spacing": 0, "slope": 0, "height": 0}
    max_attempts = max(count * 45, 200)

    for _ in range(max_attempts):
        if len(created_ids) >= count:
            break
        x, z = sample_xz()
        if corridors and any(_dist_to_polyline(x, z, pts) < hw + path_clear for pts, hw in corridors):
            rejected["path"] += 1
            continue
        if obstacles and any(math.hypot(x - ox, z - oz) < orad + obs_clear for ox, oz, orad in obstacles):
            rejected["obstacle"] += 1
            continue
        if any(math.hypot(x - px, z - pz) < min_spacing for px, pz in placed_pts):
            rejected["spacing"] += 1
            continue
        y = terrain.scene_ground_y(doc, x, z)
        if (min_h is not None and y < min_h) or (max_h is not None and y > max_h):
            rejected["height"] += 1
            continue
        _, slope = terrain.scene_ground_normal(doc, x, z)
        if slope > max_slope:
            rejected["slope"] += 1
            continue

        choice = rng.choices(candidates, weights=weights, k=1)[0]
        s_lo, s_hi = choice["scale_range"]
        sc_val = rng.uniform(float(s_lo), float(s_hi))
        yaw = rng.uniform(0.0, 360.0) if yaw_random else 0.0
        eid = _next_id(prefix, used_ids)
        ent = _make_item_entity(
            doc,
            entities_map,
            eid,
            None,
            choice,
            [x, z],
            rotation_deg=[0.0, yaw, 0.0],
            scale=[sc_val, sc_val, sc_val],
            collision=choice.get("collision"),
            tags=extra_tags,
        )
        changes.extend(state.asset_change(doc, eid, "$entity", {"index": len(doc["entities"]), "entity": ent}))
        entities_map[eid] = doc["entities"][-1]
        placed_pts.append((x, z))
        created_ids.append(eid)

    unsatisfied = []
    if len(created_ids) < count:
        unsatisfied.append(tr("Found {0}/{1} valid positions. Adjust min_spacing_m, max_slope_deg or region size.", f"{len(created_ids)}", f"{count}"))
    return changes, {
        "action": "scatter",
        "requested": count,
        "placed": len(created_ids),
        "created_ids": created_ids,
        "rejected": rejected,
        "unsatisfied_constraints": unsatisfied,
    }


def _execute_place_on_surface(doc, params):
    eid = params.get("id")
    entities_map = {e["id"]: e for e in doc["entities"]}
    if not eid:
        eid = _next_id("placed.item", set(entities_map))
    if eid in entities_map or eid == state.ENV_ID or not state.valid_entity_id(eid):
        raise Fault("invalid_entity_id", tr("Invalid or occupied entity ID"), id=eid)
    if "asset" not in params and "primitive" not in params:
        raise Fault("invalid_params", tr("place_on_surface needs asset or primitive"))

    spec = {k:params[k] for k in ("asset","source_id","version","locked") if k in params} if "asset" in params else {"primitive": params["primitive"]}
    parent_id = None
    at_y = None
    relocated = 0.0
    slope_deg = 0.0
    normal = (0.0, 1.0, 0.0)

    if "on_entity" in params:
        target_id = params["on_entity"]
        if target_id not in entities_map:
            raise Fault("entity_missing", tr("Support entity missing"), id=target_id, suggestions=state.suggest_ids(target_id, list(entities_map)))
        sp = frames.spatial({"mode": "bounds", "ids": [target_id], "include_ground": False}, doc)
        item = sp["items"][0]
        if not item.get("has_bounds"):
            raise Fault("invalid_target", tr("No usable geometry bounds"), id=target_id)
        cx, _cy, cz = item["center_m"]
        top_y = item["aabb_max_m"][1]
        off_xz = params.get("offset_xz", [0.0, 0.0])
        tx, tz = cx + float(off_xz[0]), cz + float(off_xz[1])
        if params.get("attach_as_child"):
            parent_id = target_id
            local = state.to_local(item, [tx, top_y, tz], point=True)
            at_xz = [local[0], local[2]]
            at_y = local[1]
        else:
            at_xz = [tx, tz]
            at_y = top_y
        world_xyz = [tx, top_y, tz]
    else:
        if "at_xz" not in params:
            raise Fault("invalid_params", tr("Specify on_entity or at_xz"))
        ox, oz = float(params["at_xz"][0]), float(params["at_xz"][1])
        max_slope = float(params.get("max_slope_deg", 25.0))
        search_r = float(params.get("search_radius_m", 0.0))
        bx, bz = ox, oz
        normal, slope_deg = terrain.scene_ground_normal(doc, bx, bz)
        if slope_deg > max_slope and search_r > 0.0:
            found = False
            best_slope = slope_deg
            step_r = max(0.5, search_r / 12.0)
            r = step_r
            while r <= search_r + 1e-6:
                steps = max(8, int(round(math.tau * r / max(0.6, step_r))))
                for k in range(steps):
                    ang = math.tau * k / steps
                    cx, cz = ox + math.cos(ang) * r, oz + math.sin(ang) * r
                    cn, cs = terrain.scene_ground_normal(doc, cx, cz)
                    if cs <= max_slope:
                        bx, bz, normal, slope_deg = cx, cz, cn, cs
                        relocated = math.hypot(bx - ox, bz - oz)
                        found = True
                        break
                    if cs < best_slope:
                        best_slope = cs
                if found:
                    break
                r += step_r
            if not found:
                raise Fault(
                    "slope_too_steep",
                    tr("No slope ≤ {1}° within {0} m", f"{search_r}", f"{max_slope}"),
                    min_slope_found_deg=round(best_slope, 2),
                    hint=tr("Increase search_radius_m or max_slope_deg or flatten with terrain_sculpt."),
                )
        if slope_deg > max_slope:
            raise Fault("slope_too_steep", tr("Slope exceeds limit"), slope_deg=slope_deg, max_slope_deg=max_slope)
        wy = terrain.scene_ground_y(doc, bx, bz)
        at_xz = [bx, bz]
        world_xyz = [bx, wy, bz]

    rot = list(params.get("rotation_deg", [0.0, 0.0, 0.0]))
    if params.get("align_to_normal"):
        rot = _normal_to_euler_deg(normal, yaw_deg=float(rot[1]))
    ent = _make_item_entity(
        doc,
        entities_map,
        eid,
        params.get("name"),
        spec,
        at_xz,
        at_y=at_y,
        rotation_deg=rot,
        scale=params.get("scale"),
        parent=parent_id,
        collision=params.get("collision"),
        tags=params.get("tags"),
    )
    # Off-centre pivots, tilted pieces and nested parents need the actual transformed mesh bounds.
    if ent.get("asset", {}).get("category") == "model" or parent_id or any(rot) or ent.get("primitive", {}).get("anchor") == "center":
        trial = dict(doc, entities=[*doc["entities"], ent])
        measured = frames.spatial({"mode": "bounds", "ids": [eid], "include_ground": False}, trial)["items"][0]
        if measured["has_bounds"]:
            correction = world_xyz[1] - measured["aabb_min_m"][1]
            if abs(correction) > 1e-5:
                delta = [0, correction, 0]
                ent["offset_m"] = state.to_local(item, delta) if parent_id else delta
    changes = state.asset_change(doc, eid, "$entity", {"index": len(doc["entities"]), "entity": ent})
    return changes, {
        "action": "place_on_surface",
        "placed_id": eid,
        "world_xyz_m": world_xyz,
        "slope_deg": round(slope_deg, 2),
        "relocated_m": round(relocated, 3),
        "parent": parent_id,
    }


def _execute_arrange(doc, params):
    layout = params.get("layout")
    if layout not in ("line", "grid", "circle", "arc", "along_path"):
        raise Fault("invalid_params", tr("Choose line, grid, circle, arc or along_path"))
    if "asset" not in params and "primitive" not in params:
        raise Fault("invalid_params", tr("arrange needs asset or primitive"))
    prefix = params.get("prefix", f"arr.{layout}")
    if not state.valid_entity_id(prefix):
        raise Fault("invalid_entity_id", tr("Invalid entity prefix"), prefix=prefix)
    spec = {k:params[k] for k in ("asset","source_id","version","locked") if k in params} if "asset" in params else {"primitive": params["primitive"]}
    placements = []  # (x, z, yaw_deg)

    if "asset" in spec:
        spec["_binding"] = _binding(spec)
    if layout == "line":
        if not {"from_xz", "to_xz"}.issubset(params):
            raise Fault("invalid_params", tr("Line requires from_xz and to_xz"))
        ax, az = map(float, params["from_xz"])
        bx, bz = map(float, params["to_xz"])
        length = math.hypot(bx - ax, bz - az)
        if "count" in params:
            n = int(params["count"])
        else:
            sp = max(0.2, float(params.get("spacing_m", 3.0)))
            n = max(2, int(length // sp) + 1)
        n = min(n, 128)
        line_yaw = math.degrees(math.atan2(-(bx - ax), -(bz - az))) if length > 1e-6 else 0.0
        for i in range(n):
            t = 0.0 if n == 1 else i / (n - 1)
            placements.append((ax + (bx - ax) * t, az + (bz - az) * t, line_yaw))

    elif layout == "grid":
        ox, oz = map(float, params.get("origin_xz", [0.0, 0.0]))
        cols = int(params.get("cols", 3))
        rows = int(params.get("rows", 3))
        sx = float(params.get("spacing_x_m", 3.0))
        sz = float(params.get("spacing_z_m", 3.0))
        if cols * rows > 128:
            raise Fault("invalid_params", tr("Grid limit is 128"))
        cx0 = ox - (cols - 1) * sx * 0.5
        cz0 = oz - (rows - 1) * sz * 0.5
        for r in range(rows):
            for c in range(cols):
                placements.append((cx0 + c * sx, cz0 + r * sz, 0.0))

    elif layout in ("circle", "arc"):
        cx, cz = map(float, params.get("center_xz", [0.0, 0.0]))
        rad = float(params.get("radius_m", 6.0))
        n = min(128, int(params.get("count", 8)))
        start_deg = float(params.get("start_deg", 0.0))
        end_deg = float(params.get("end_deg", 360.0 if layout == "circle" else 180.0))
        face_center = bool(params.get("face_center", True))
        span = end_deg - start_deg
        for i in range(n):
            t = (i / n) if layout == "circle" else (0.0 if n == 1 else i / (n - 1))
            ang = math.radians(start_deg + span * t)
            x = cx + math.sin(ang) * rad
            z = cz + math.cos(ang) * rad
            yaw = math.degrees(math.atan2(-(cx - x), -(cz - z))) if face_center else math.degrees(ang)
            placements.append((x, z, yaw))

    elif layout == "along_path":
        pts = params.get("points_xz")
        if not pts and "path_id" in params:
            pid = params["path_id"]
            ent = next((e for e in doc["entities"] if e["id"] == pid), None)
            if not ent:
                raise Fault("entity_missing", tr("Road entity missing"), id=pid)
            if ent["kind"] == "path":
                pts = ent["path"]["points_xz"]
            elif ent["kind"] == "trail" and ent.get("paths"):
                pts = ent["paths"][0]
            else:
                raise Fault("invalid_target", tr("Expected a road or path"), id=pid)
        if not pts or len(pts) < 2:
            raise Fault("invalid_params", tr("Provide path_id or at least two points_xz"))
        spacing = max(0.5, float(params.get("spacing_m", 5.0)))
        lat = float(params.get("lateral_offset_m", 1.8))
        both = bool(params.get("both_sides", False))
        face_path = bool(params.get("face_path", True))
        samples = _sample_polyline(pts, spacing)
        sides = (-1.0, 1.0) if both else (1.0,)
        for sx, sz, tx, tz in samples:
            nx, nz = -tz, tx
            for side in sides:
                if len(placements) >= 128:
                    break
                x = sx + nx * lat * side
                z = sz + nz * lat * side
                yaw = math.degrees(math.atan2(-(sx - x), -(sz - z))) if face_path else math.degrees(math.atan2(-tx, -tz))
                placements.append((x, z, yaw))

    entities_map = {e["id"]: e for e in doc["entities"]}
    used_ids = set(entities_map)
    yaw_offset = float(params.get("yaw_offset_deg", 0.0))
    changes = []
    created_ids = []
    for x, z, yaw in placements:
        eid = _next_id(prefix, used_ids)
        ent = _make_item_entity(
            doc,
            entities_map,
            eid,
            params.get("name"),
            spec,
            [x, z],
            rotation_deg=[0.0, yaw + yaw_offset, 0.0],
            scale=params.get("scale"),
            collision=params.get("collision"),
            tags=params.get("tags"),
        )
        changes.extend(state.asset_change(doc, eid, "$entity", {"index": len(doc["entities"]), "entity": ent}))
        entities_map[eid] = doc["entities"][-1]
        created_ids.append(eid)

    return changes, {
        "action": "arrange",
        "layout": layout,
        "placed": len(created_ids),
        "created_ids": created_ids,
    }


def _execute_align(doc, params):
    ids = params.get("ids", [])
    if not ids:
        raise Fault("invalid_params", tr("align requires nonempty ids"))
    entities_map = {e["id"]: e for e in doc["entities"]}
    for eid in ids:
        if eid not in entities_map:
            raise Fault("entity_missing", tr("Entity missing from scene"), id=eid, suggestions=state.suggest_ids(eid, list(entities_map)))
    query_ids = list(ids)
    face_target = params.get("face_target")
    if isinstance(face_target, str):
        if face_target not in entities_map:
            raise Fault("entity_missing", tr("Facing target missing"), id=face_target, suggestions=state.suggest_ids(face_target, list(entities_map)))
        if face_target not in query_ids:
            query_ids.append(face_target)

    if len(set(ids)) != len(ids):
        raise Fault("invalid_params", tr("Duplicate alignment ID"))
    if isinstance(face_target, list) and not state.valid_vec3(face_target):
        raise Fault("invalid_params", tr("face_target needs an ID or 3D position"))
    sp = frames.spatial({"mode": "bounds", "ids": query_ids, "limit": len(query_ids),
                         "include_ground": bool(params.get("snap_to_ground", False))}, doc)
    bounds = {item["id"]: item for item in sp["items"]}
    ops = []
    delta_map = {eid: [0.0, 0.0, 0.0] for eid in ids}

    if params.get("snap_to_ground"):
        lift = float(params.get("ground_offset_m", 0.0))
        for eid in ids:
            rec = bounds[eid]
            if "height_above_ground_m" in rec:
                delta_map[eid][1] += lift - float(rec["height_above_ground_m"])

    for axis_idx, key in ((0, "align_x"), (1, "align_y"), (2, "align_z")):
        mode = params.get(key)
        if not mode:
            continue
        vals = [bounds[eid]["center_m"][axis_idx] for eid in ids]
        ref = min(vals) if mode == "min" else (max(vals) if mode == "max" else sum(vals) / len(vals))
        for eid in ids:
            delta_map[eid][axis_idx] += ref - bounds[eid]["center_m"][axis_idx]

    dist_axis = params.get("distribute_axis")
    if dist_axis in ("x", "z") and len(ids) >= 3:
        ax = 0 if dist_axis == "x" else 2
        ordered = sorted(ids, key=lambda i: bounds[i]["center_m"][ax])
        v0 = bounds[ordered[0]]["center_m"][ax]
        v1 = bounds[ordered[-1]]["center_m"][ax]
        for idx, eid in enumerate(ordered):
            target_v = v0 + (v1 - v0) * (idx / (len(ordered) - 1))
            delta_map[eid][ax] += target_v - bounds[eid]["center_m"][ax]

    for eid in ids:
        d = delta_map[eid]
        if any(abs(v) > 1e-4 for v in d):
            ops.append({"op": "translate", "id": eid, "space": "world", "delta_m": d})

    if face_target is not None:
        if isinstance(face_target, str):
            tx, ty, tz = bounds[face_target]["center_m"]
        else:
            tx, ty, tz = map(float, face_target)
        for eid in ids:
            cx, _cy, cz = bounds[eid]["center_m"]
            cx += delta_map[eid][0]
            cz += delta_map[eid][2]
            if math.hypot(tx - cx, tz - cz) > 1e-5:
                yaw = math.degrees(math.atan2(-(tx - cx), -(tz - cz)))
                prev_rot = state.effective_rotation(entities_map[eid])
                ops.append({"op": "set", "id": eid, "field": state.ROTATION, "value": [prev_rot[0], yaw, prev_rot[2]]})

    changes = state.apply_changes(doc, ops) if ops else []
    updated = sorted({c["id"] for c in changes})
    return changes, {"action": "align", "updated_ids": updated, "operation_count": len(ops)}


def _ray_aabb_intersects(origin, direction, seg_len, bmin, bmax, pad=0.0):
    tmin, tmax = 0.25, max(0.25, seg_len - 0.25)
    for axis in range(3):
        lo = bmin[axis] - pad
        hi = bmax[axis] + pad
        d = direction[axis]
        o = origin[axis]
        if abs(d) < 1e-9:
            if o < lo or o > hi:
                return None
        else:
            t1 = (lo - o) / d
            t2 = (hi - o) / d
            if t1 > t2:
                t1, t2 = t2, t1
            tmin = max(tmin, t1)
            tmax = min(tmax, t2)
            if tmin > tmax:
                return None
    return 0.5 * (tmin + tmax)


def _execute_clear_sightline(doc, params):
    target_id = params.get("target")
    entities_map = {e["id"]: e for e in doc["entities"]}
    if not target_id or target_id not in entities_map:
        raise Fault("entity_missing", tr("Sightline target missing"), id=str(target_id), suggestions=state.suggest_ids(str(target_id), list(entities_map)))
    if "camera" in params:
        cam = next((c for c in state.cameras(doc) if c["id"] == params["camera"]), None)
        if not cam:
            raise Fault("camera_missing", tr("Camera missing from scene"), camera=params["camera"])
        fx, fy, fz = map(float, cam["position"])
    elif "from_m" in params:
        fx, fy, fz = map(float, params["from_m"])
    else:
        raise Fault("invalid_params", tr("Specify camera or from_m"))

    strategy = params.get("strategy", "shift_lateral")
    allowed_kinds = set(params.get("kinds", ["pine", "broadleaf", "library", "primitive", "rock"]))
    clearance = float(params.get("clearance_m", 1.2))
    max_shift = float(params.get("max_shift_m", 14.0))

    sp = frames.spatial({"mode": "bounds", "include_ground": False, "limit": len(entities_map)}, doc)
    bounds = {item["id"]: item for item in sp["items"]}
    tgt = bounds[target_id]
    tx, ty, tz = tgt["center_m"]

    vx, vy, vz = tx - fx, ty - fy, tz - fz
    seg_len = math.sqrt(vx * vx + vy * vy + vz * vz)
    if seg_len <= 1e-4:
        raise Fault("invalid_params", tr("Eye and target coincide"))
    dx, dy, dz = vx / seg_len, vy / seg_len, vz / seg_len
    horiz_len = math.hypot(dx, dz)
    rx, rz = (1.0, 0.0) if horiz_len <= 1e-5 else (-dz / horiz_len, dx / horiz_len)

    ops = []
    shifts = []
    for eid, rec in bounds.items():
        if "ids" in params and eid not in params["ids"]:
            continue
        if eid == target_id or rec["kind"] not in allowed_kinds or not rec["visible"] or not rec["has_bounds"]:
            continue
        bmin, bmax = rec["aabb_min_m"], rec["aabb_max_m"]
        t_hit = _ray_aabb_intersects((fx, fy, fz), (dx, dy, dz), seg_len, bmin, bmax, pad=0.35)
        if t_hit is None:
            continue
        if strategy == "hide":
            ops.append({"op": "set", "id": eid, "field": "visible", "value": False})
            shifts.append({"id": eid, "action": "hide"})
        else:
            cx, _cy, cz = rec["center_m"]
            px, pz = fx + dx * t_hit, fz + dz * t_hit
            lat_signed = (cx - px) * rx + (cz - pz) * rz
            # Exact projected half-extent of the AABB along horizontal lateral axis (rx, rz)
            half_ext = 0.5 * (abs(rx) * rec["size_m"][0] + abs(rz) * rec["size_m"][2])
            needed = half_ext + clearance + 0.5
            direction = 1.0 if lat_signed >= 0.0 else -1.0
            shift_dist = min(max_shift, max(0.5, needed - abs(lat_signed)))
            delta = [rx * direction * shift_dist, 0.0, rz * direction * shift_dist]
            ops.append({"op": "translate", "id": eid, "space": "world", "delta_m": delta})
            shifts.append({"id": eid, "action": "shift_lateral", "delta_m": [round(v, 3) for v in delta]})

    changes = state.apply_changes(doc, ops) if ops else []
    return changes, {"action": "clear_sightline", "target": target_id, "cleared_count": len(shifts), "shifts": shifts}


def execute(doc, params):
    action = params["action"]
    if action == "scatter":
        return _execute_scatter(doc, params)
    if action == "place_on_surface":
        return _execute_place_on_surface(doc, params)
    if action == "arrange":
        return _execute_arrange(doc, params)
    if action == "align":
        return _execute_align(doc, params)
    if action == "clear_sightline":
        return _execute_clear_sightline(doc, params)
    raise Fault("invalid_params", tr("Unknown composition operation"), action=action)
