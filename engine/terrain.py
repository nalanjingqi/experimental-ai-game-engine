"""Deterministic parametric heightfield terrain evaluation shared with native Swift TerrainAndPaths.swift."""
import math

STAMP_TYPES = ("hill", "plateau", "basin", "ridge", "valley", "flatten", "flatten_path", "noise")
FALLOFFS = ("smooth", "linear", "steep")


def _fract(v):
    return v - math.floor(v)


def _hash2(ix, iz, seed):
    return _fract(math.sin(ix * 127.1 + iz * 311.7 + seed * 19.19) * 43758.5453123)


def _smoothstep(edge0, edge1, x):
    if edge1 == edge0:
        return 1.0 if x >= edge1 else 0.0
    t = max(0.0, min(1.0, (x - edge0) / (edge1 - edge0)))
    return t * t * (3.0 - 2.0 * t)


def _value_noise(x, z, seed):
    ix = math.floor(x)
    iz = math.floor(z)
    fx = x - ix
    fz = z - iz
    ux = fx * fx * (3.0 - 2.0 * fx)
    uz = fz * fz * (3.0 - 2.0 * fz)
    a = _hash2(ix, iz, seed)
    b = _hash2(ix + 1, iz, seed)
    c = _hash2(ix, iz + 1, seed)
    d = _hash2(ix + 1, iz + 1, seed)
    return (a + (b - a) * ux) * (1.0 - uz) + (c + (d - c) * ux) * uz


def _fbm(x, z, freq, seed, octaves):
    total = 0.0
    amp = 1.0
    norm = 0.0
    f = freq
    for i in range(max(1, min(4, int(octaves)))):
        total += (_value_noise(x * f, z * f, seed + i * 37.0) * 2.0 - 1.0) * amp
        norm += amp
        amp *= 0.5
        f *= 2.03
    return total / norm if norm > 0.0 else 0.0


def _falloff_weight(dist, radius, falloff="smooth"):
    if radius <= 1e-6 or dist >= radius:
        return 0.0
    u = 1.0 - dist / radius
    if falloff == "linear":
        return u
    if falloff == "steep":
        return u * u * u * (u * (u * 6.0 - 15.0) + 10.0)
    return u * u * (3.0 - 2.0 * u)


def _closest_on_polyline(x, z, points):
    best_d2 = float("inf")
    best_pt = (points[0][0], points[0][1])
    for i in range(len(points) - 1):
        ax, az = points[i][0], points[i][1]
        bx, bz = points[i + 1][0], points[i + 1][1]
        vx, vz = bx - ax, bz - az
        l2 = vx * vx + vz * vz
        t = 0.0 if l2 <= 1e-12 else max(0.0, min(1.0, ((x - ax) * vx + (z - az) * vz) / l2))
        px, pz = ax + vx * t, az + vz * t
        d2 = (x - px) * (x - px) + (z - pz) * (z - pz)
        if d2 < best_d2:
            best_d2 = d2
            best_pt = (px, pz)
    return math.sqrt(best_d2), best_pt


def _apply_stamps(stamps, x, z, base_y, upto=None):
    y = base_y
    count = len(stamps) if upto is None else upto
    for idx in range(count):
        s = stamps[idx]
        stype = s["type"]
        if stype == "noise":
            ox, oz = s.get("origin_xz", (0, 0))
            y += float(s.get("amplitude_m", 1.0)) * _fbm(
                x+ox, z+oz, float(s.get("frequency", 0.05)), float(s.get("seed", 7241)), int(s.get("octaves", 3))
            )
        elif stype in ("hill", "basin"):
            cx, cz = float(s["center_xz"][0]), float(s["center_xz"][1])
            dist = math.hypot(x - cx, z - cz)
            w = _falloff_weight(dist, float(s.get("radius_m", 8.0)), s.get("falloff", "smooth"))
            amp = float(s.get("height_m", 3.0)) if stype == "hill" else -float(s.get("depth_m", s.get("height_m", 2.0)))
            y += amp * w
        elif stype == "plateau":
            cx, cz = float(s["center_xz"][0]), float(s["center_xz"][1])
            r = float(s.get("radius_m", 8.0))
            flat_r = r * max(0.0, min(0.95, float(s.get("flat_top_ratio", 0.5))))
            dist = math.hypot(x - cx, z - cz)
            if dist <= flat_r:
                w = 1.0
            elif dist < r:
                w = _falloff_weight(dist - flat_r, r - flat_r, s.get("falloff", "smooth"))
            else:
                w = 0.0
            y += float(s.get("height_m", 2.5)) * w
        elif stype in ("ridge", "valley"):
            pts = s.get("points_xz", [])
            if len(pts) >= 2:
                dist, _ = _closest_on_polyline(x, z, pts)
                half_w = float(s.get("width_m", 8.0)) * 0.5
                w = _falloff_weight(dist, half_w, s.get("falloff", "smooth"))
                amp = float(s.get("height_m", 4.0)) if stype == "ridge" else -float(s.get("depth_m", s.get("height_m", 2.0)))
                y += amp * w
        elif stype == "flatten":
            cx, cz = float(s["center_xz"][0]), float(s["center_xz"][1])
            r = float(s.get("radius_m", 6.0))
            blend = max(0.01, float(s.get("blend_m", 3.0)))
            dist = math.hypot(x - cx, z - cz)
            if dist < r + blend:
                w = 1.0 if dist <= r else _falloff_weight(dist - r, blend, "smooth")
                target = s.get("target_y_m")
                if target is None:
                    target = _apply_stamps(stamps, cx, cz, base_y, upto=idx)
                y = y + (float(target) - y) * w
        elif stype == "flatten_path":
            pts = s.get("points_xz", [])
            if len(pts) >= 2:
                dist, (px, pz) = _closest_on_polyline(x, z, pts)
                half_w = float(s.get("width_m", 3.0)) * 0.5
                blend = max(0.01, float(s.get("blend_m", 2.5)))
                if dist < half_w + blend:
                    w = 1.0 if dist <= half_w else _falloff_weight(dist - half_w, blend, "smooth")
                    target = s.get("target_y_m")
                    if target is None:
                        target = _apply_stamps(stamps, px, pz, base_y, upto=idx)
                    y = y + (float(target) - y) * w
    return y


def height_at(terrain_spec, x, z):
    if not terrain_spec:
        return 0.0
    base_y = float(terrain_spec.get("base_y_m", 0.0))
    stamps = terrain_spec.get("stamps", [])
    return _apply_stamps(stamps, float(x), float(z), base_y)


def station_ground(x, z):
    """Exact mirror of World.ground(x, z) + Creek.channel_z(x) for Station."""
    channel = 0.72 * math.sin(x * 0.145) + 0.25 * math.cos(x * 0.31)
    bank = abs(z - channel)
    distance = max(bank - 4.0, 0.0)
    grade = 0.19 if z < channel else 0.065
    hill = min(distance * grade, 3.8) + 0.12 * math.sin(x * 0.24 + z * 0.08)
    hill += 3.6 * _smoothstep(16.0, 32.0, abs(x)) * _smoothstep(3.6, 10.0, bank) * (0.74 + 0.26 * math.sin(z * 0.31 + x * 0.05))
    t = _smoothstep(2.15, 4.15, bank)
    return -1.05 + (0.31 + hill + 1.05) * t


def scene_ground_y(doc, x, z, layer=None):
    if layer is None:
        layer = doc.get("surface_layer",0)
    if doc.get("layout", "station") != "blank":
        return station_ground(x, z)
    tiles = []
    for e in doc["entities"]:
        if e["kind"] != "blank_ground" or e.get("layer", 0) != layer:
            continue
        spec = e.get("terrain") or {}
        off = e.get("offset_m", [0,0,0])
        cx, cz = e["at"][0]+off[0], e["at"][1]+off[2]
        tiles.append((-cx,-cz,e["id"],off[1],spec))
    tiles.sort()

    def owner(px,pz):
        for tile in tiles:
            nx,nz,_,y,spec = tile
            width,depth = spec.get("size_m",[80,80])
            if len(tiles)==1 or (abs(px+nx)<=width/2 and abs(pz+nz)<=depth/2):
                return tile

    def sample(px,pz):
        tile=owner(px,pz)
        if tile is None:
            return 0.0
        nx,nz,_,y,spec=tile
        return height_at(spec,px+nx,pz+nz)+y

    # Legacy one-tile maps use an unbounded analytical surface. Partitioned
    # meshes use the very same triangle diagonal and shared vertices as Swift.
    tile=owner(x,z)
    if len(tiles)<2 or tile is None:
        return sample(x,z)
    nx,nz,_,height,spec=tile
    if not spec:
        return height
    width,depth=spec.get("size_m",[80,80])
    n=max(8,min(int(spec.get("resolution",80)),160))
    sx,sz=width/n,depth/n
    u,v=(x+nx+width/2)/sx,(z+nz+depth/2)/sz
    i,j=min(math.floor(u),n-1),min(math.floor(v),n-1)
    px,pz=-nx-width/2+i*sx,-nz-depth/2+j*sz
    a,b=u-i,v-j
    if a+b<=1:
        return (1-a-b)*sample(px,pz)+a*sample(px+sx,pz)+b*sample(px,pz+sz)
    return (a+b-1)*sample(px+sx,pz+sz)+(1-b)*sample(px+sx,pz)+(1-a)*sample(px,pz+sz)


def scene_ground_normal(doc, x, z, eps=0.35):
    hx0 = scene_ground_y(doc, x - eps, z)
    hx1 = scene_ground_y(doc, x + eps, z)
    hz0 = scene_ground_y(doc, x, z - eps)
    hz1 = scene_ground_y(doc, x, z + eps)
    nx = hx0 - hx1
    ny = 2.0 * eps
    nz = hz0 - hz1
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length <= 1e-9:
        return (0.0, 1.0, 0.0), 0.0
    nx, ny, nz = nx / length, ny / length, nz / length
    slope_deg = math.degrees(math.acos(max(-1.0, min(1.0, ny))))
    return (nx, ny, nz), slope_deg
