"""Admission checks and scene-space budgets for self-contained static glTF 2.0."""
from .i18n import tr
import itertools
import json
import math
import struct

from .state import Fault

MAX_BYTES = 256 << 20
_MAX_VERTICES = 2_000_000
_MAX_INDICES = 6_000_000


def require(condition, message):
    if not condition:
        raise Fault("model_invalid", message)


def uint(n):
    require(type(n) is int and n >= 0, tr("Expected a nonnegative index or offset"))
    return n


def ref(items, i):
    require(uint(i) < len(items), tr("GLB index out of range"))
    return items[i]


def numbers(values, n):
    require(isinstance(values, list) and len(values) == n and
            all(type(x) in (float, int) and abs(x) <= 1e8 for x in values), tr("Invalid GLB vector or matrix"))
    return values


def multiply(a, b):
    return [sum(a[i + 4*k] * b[k + 4*j] for k in range(4)) for j in range(4) for i in range(4)]


def node_matrix(node):
    if "matrix" in node:
        require(not any(k in node for k in ("translation", "scale", "rotation")), tr("Do not combine matrix and component transforms"))
        m = numbers(node["matrix"], 16)
        require(m[3::4] == [0, 0, 0, 1], tr("Expected affine matrix"))
        return m
    t = numbers(node.get("translation", [0, 0, 0]), 3)
    s = numbers(node.get("scale", [1, 1, 1]), 3)
    x, y, z, w = numbers(node.get("rotation", [0, 0, 0, 1]), 4)
    require(abs(x*x + y*y + z*z + w*w - 1) < 0.002, tr("Expected unit quaternion"))
    cols = ((1-2*(y*y+z*z), 2*(x*y+z*w), 2*(x*z-y*w), 0),
            (2*(x*y-z*w), 1-2*(x*x+z*z), 2*(y*z+x*w), 0),
            (2*(x*z+y*w), 2*(y*z-x*w), 1-2*(x*x+y*y), 0))
    return [v*s[i] for i, col in enumerate(cols) for v in col] + [*t, 1]


def inspect_glb(data):
    try:
        return _inspect(data)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError,
            OverflowError, RecursionError, struct.error) as err:
        raise Fault("model_invalid", tr("Incomplete or malformed GLB"), detail=str(err)[:240]) from err


def _inspect(data):
    require(28 <= len(data) <= MAX_BYTES, tr("Invalid GLB size. Maximum 256 MiB"))
    magic, version, total, length, kind = struct.unpack_from("<4sIII4s", data)
    require(magic == b"glTF" and version == 2 and total == len(data), tr("Expected complete GLB 2.0 file"))
    require(kind == b"JSON" and 0 < length <= 32 << 20 and length % 4 == 0, tr("Invalid GLB JSON chunk"))
    doc = json.loads(data[20:20 + length].decode("utf8"))
    require(doc["asset"]["version"] == "2.0", tr("Only glTF 2.0 is supported"))
    require(set(doc.get("extensionsRequired", [])) <= {"KHR_materials_emissive_strength"},
            tr("Unsupported required extension. Export uncompressed GLB from Blender."))
    require(not (doc.get("skins") or doc.get("animations")), tr("Bake poses and disable animation for static project meshes"))
    n, kind = struct.unpack_from("<I4s", data, 20 + length)
    require(kind == b"BIN\x00" and n % 4 == 0 and len(data) == 28 + length + n, tr("Provide a single complete BIN chunk"))
    require(len(doc["buffers"]) == 1 and "uri" not in doc["buffers"][0], tr("Embed all model data"))
    size = uint(doc["buffers"][0]["byteLength"])
    require(0 <= n - size <= 3, tr("Invalid BIN length"))
    raw = memoryview(data)[28 + length:]
    views = doc["bufferViews"]
    for v in views:
        require(uint(v["buffer"]) == 0 and uint(v.get("byteOffset", 0)) + uint(v["byteLength"]) <= size,
                tr("bufferView exceeds BIN"))
        if "byteStride" in v:
            require(4 <= uint(v["byteStride"]) <= 252 and v["byteStride"] % 4 == 0, tr("Invalid vertex stride"))
    images = doc.get("images", [])
    image_bytes = 0
    for im in images:
        require("uri" not in im and im.get("mimeType") in ("image/png", "image/jpeg"),
                tr("Embed PNG or JPEG textures"))
        v = ref(views, im["bufferView"])
        image_bytes += v["byteLength"]
        require(image_bytes <= MAX_BYTES, tr("Texture budget exceeded"))
        pos = v.get("byteOffset", 0)
        require(v["byteLength"] >= 8 and (raw[pos:pos+8] == b"\x89PNG\r\n\x1a\n" if im["mimeType"] == "image/png"
                else raw[pos:pos+2] == b"\xff\xd8"), tr("Texture header mismatch"))
    textures = doc.get("textures", [])
    for tex in textures:
        ref(images, tex["source"])
    materials = doc.get("materials", [])
    for mat in materials:
        pbr = mat.get("pbrMetallicRoughness", {})
        for host in (mat, pbr):
            for key, val in host.items():
                if key.endswith("Texture"):
                    ref(textures, val["index"])
                    require(uint(val.get("texCoord", 0)) <= 1, tr("Only UV0 and UV1 supported"))
        if "baseColorFactor" in pbr:
            numbers(pbr["baseColorFactor"], 4)
        if "emissiveFactor" in mat:
            numbers(mat["emissiveFactor"], 3)

    accessors = []
    for a in doc["accessors"]:
        require("sparse" not in a, tr("Sparse accessors unsupported"))
        v = ref(views, a["bufferView"])
        arity = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[a["type"]]
        fmt = {5120:"b", 5121:"B", 5122:"h", 5123:"H", 5125:"I", 5126:"f"}[a["componentType"]]
        unit = struct.Struct("<" + fmt * arity)
        count = uint(a["count"])
        stride = v.get("byteStride", unit.size)
        offset = uint(a.get("byteOffset", 0))
        require(0 < count <= _MAX_INDICES and stride >= unit.size and
                offset + (count - 1)*stride + unit.size <= v["byteLength"], tr("Accessor exceeds buffer"))
        accessors.append((count, arity, fmt, unit, v.get("byteOffset", 0) + offset, stride, a.get("normalized", False)))

    def rows(a):
        count, _, _, unit, start, stride, _ = a
        if stride == unit.size:
            return unit.iter_unpack(raw[start:start+count*stride])
        return (unit.unpack_from(raw, start+i*stride) for i in range(count))

    meshes = []
    primitive_count = 0
    total_vertices = total_indices = 0
    for mesh in doc["meshes"]:
        vertices = indices = 0
        lo, hi = [math.inf]*3, [-math.inf]*3
        primitive_count += len(mesh["primitives"])
        require(primitive_count <= 16384, tr("Primitive limit exceeded"))
        for p in mesh["primitives"]:
            require(p.get("mode", 4) == 4 and not p.get("targets"), tr("Use static triangle meshes"))
            if "material" in p:
                ref(materials, p["material"])
            attrs = p["attributes"]
            pos = ref(accessors, attrs["POSITION"])
            require(pos[1:3] == (3, "f"), tr("POSITION must contain VEC3 floats"))
            vertices += pos[0]
            total_vertices += pos[0]
            require(total_vertices <= _MAX_VERTICES, tr("Vertex count exceeds two million"))
            for name, idx in attrs.items():
                a = ref(accessors, idx)
                require(a[0] == pos[0], tr("Vertex attribute counts differ"))
                dims = {"NORMAL": (3,), "TANGENT": (4,), "TEXCOORD_0": (2,), "TEXCOORD_1": (2,),
                        "COLOR_0": (3, 4)}.get(name)
                if dims:
                    require(a[1] in dims and (a[2] == "f" or (a[2] in "bBhH" and a[-1] is True)), tr("Invalid vertex attribute format"))
                    if a[2] == "f":
                        require(all(all(abs(x) <= 1e8 for x in r) for r in rows(a)), tr("Invalid vertex attribute value"))
            for r in rows(pos):
                for j, x in enumerate(r):
                    require(abs(x) <= 1e8, tr("Invalid vertex coordinates"))
                    if x < lo[j]:
                        lo[j] = x
                    if x > hi[j]:
                        hi[j] = x
            ix = ref(accessors, p["indices"]) if "indices" in p else None
            count = ix[0] if ix else pos[0]
            indices += count
            total_indices += count
            require(count % 3 == 0 and total_indices <= _MAX_INDICES, tr("Invalid triangle index count or over six million"))
            if ix:
                require(ix[1] == 1 and ix[2] in "BHI" and not ix[-1] and ix[5] == ix[3].size and
                        max(x[0] for x in rows(ix)) < pos[0], tr("Mesh index invalid or out of bounds"))
        require(vertices > 0, tr("Empty mesh"))
        meshes.append((vertices, indices, list(itertools.product(*zip(lo, hi)))))

    nodes = doc["nodes"]
    require(0 < len(nodes) <= 16384, tr("Node count out of range"))
    parents = set()
    for node in nodes:
        for child in node.get("children", []):
            ref(nodes, child)
            require(child not in parents, tr("Multiple node parents"))
            parents.add(child)
    visited = set()
    total_vertices = total_indices = instances = expanded_primitives = 0
    low, high = [math.inf]*3, [-math.inf]*3

    def visit(i, parent, depth, active):
        nonlocal total_vertices, total_indices, instances, expanded_primitives
        node = ref(nodes, i)
        require(depth <= 128 and i not in visited, tr("Cyclic, duplicate or deeply nested node"))
        visited.add(i)
        m = multiply(parent, node_matrix(node))
        require(all(abs(x) <= 1e8 for x in m), tr("Transform outside numeric range"))
        det = sum(m[r] * (m[4+(r+1)%3]*m[8+(r+2)%3] - m[4+(r+2)%3]*m[8+(r+1)%3]) for r in range(3))
        require(abs(det) > 1e-18, tr("Singular node transform"))
        if "mesh" in node:
            v, ix, corners = ref(meshes, node["mesh"])
            if active:
                total_vertices += v
                total_indices += ix
                instances += 1
                expanded_primitives += len(doc["meshes"][node["mesh"]]["primitives"])
                require(expanded_primitives <= 32768, tr("Instanced primitive limit exceeded"))
                require(total_vertices <= _MAX_VERTICES and total_indices <= _MAX_INDICES, tr("Instanced model budget exceeded"))
                for corner in corners:
                    for j in range(3):
                        x = m[j+12] + sum(m[j+4*k] * corner[k] for k in range(3))
                        require(abs(x) <= 1e7, tr("Model bounds out of range"))
                        low[j] = min(low[j], x)
                        high[j] = max(high[j], x)
        for child in node.get("children", []):
            visit(child, m, depth + 1, active)

    roots = set(range(len(nodes))) - parents
    active = ref(doc["scenes"], doc.get("scene", 0))["nodes"] if "scenes" in doc else list(roots)
    require(all(uint(i) in roots for i in active), tr("Invalid scene root"))
    identity = node_matrix({})
    for i in active:
        visit(i, identity, 1, True)
    for i in roots - visited:
        visit(i, identity, 1, False)
    require(len(visited) == len(nodes) and instances, tr("Cyclic model or no mesh in default scene"))
    return {"bounds": [low, high], "triangles": total_indices // 3, "vertices": total_vertices,
            "meshes": len(meshes), "instances": instances, "materials": len(materials), "images": len(images)}
