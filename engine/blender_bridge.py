"""Private Blender worker. Only the trusted, installed script is passed to --python."""
import hashlib
import json
import math
import mmap
import struct
from pathlib import Path
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector


def to_blender(xyz):
    x, y, z = xyz
    return Vector((x, -z, y))


def rotation(degrees):
    # Venus uses Ry * Rx * Rz. The glTF exporter maps Blender +Z to engine +Y.
    x, y, z = map(math.radians, degrees)
    return (Matrix.Rotation(y, 3, "Z") @ Matrix.Rotation(x, 3, "X") @ Matrix.Rotation(-z, 3, "Y")).to_quaternion()


def linear_rgba(hex_color):
    def channel(i):
        value = int(hex_color[i:i + 2], 16) / 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
    return channel(1), channel(3), channel(5), 1.0


def material(spec, name):
    mat = bpy.data.materials.new(name)
    if not mat.use_nodes:
        mat.use_nodes = True
    base = linear_rgba(spec.get("base_color", "#C8C4B8"))
    mat.diffuse_color = base
    inputs = mat.node_tree.nodes.get("Principled BSDF").inputs
    inputs["Base Color"].default_value = base
    inputs["Metallic"].default_value = spec.get("metallic", 0)
    inputs["Roughness"].default_value = spec.get("roughness", 0.65)
    inputs["Emission Color"].default_value = linear_rgba(spec.get("emission_color", "#FFFFFF"))
    inputs["Emission Strength"].default_value = spec.get("emission_energy", 0)
    return mat


def solid(name, vertices, faces, smooth):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    # Per-face box projection in metre units. Suitable for tiling textures on architectural forms.
    uv = mesh.uv_layers.new(name="UVMap")
    for poly in mesh.polygons:
        axis = max(range(3), key=lambda i: abs(poly.normal[i]))
        u, v = ((1, 2), (0, 2), (0, 1))[axis]
        for loop in poly.loop_indices:
            p = mesh.vertices[mesh.loops[loop].vertex_index].co
            uv.data[loop].uv = (p[u], p[v])
        poly.use_smooth = smooth and abs(poly.normal.z) < .999
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    return obj


def lathe(part, segments):
    profile = part["profile_m"]
    vertices = [(r * math.cos(math.tau * i / segments), r * math.sin(math.tau * i / segments), height)
                for r, height in profile for i in range(segments)]
    faces = [tuple(reversed(range(segments))), tuple(range(len(vertices) - segments, len(vertices)))]
    for row in range(len(profile) - 1):
        for i in range(segments):
            a, b = row * segments + i, row * segments + (i + 1) % segments
            faces.append((a, b, b + segments, a + segments))
    obj = solid("Lathe", vertices, faces, part.get("smooth", True))
    # Keep the seam at +X. End caps retain planar UVs.
    mesh = obj.data
    uv = mesh.uv_layers.active.data
    height = profile[-1][1] - profile[0][1]
    for face in mesh.polygons:
        if abs(face.normal.z) > .999:
            continue
        indices = [mesh.loops[i].vertex_index for i in face.loop_indices]
        wraps = {0, segments - 1} <= {i % segments for i in indices}
        for loop, index in zip(face.loop_indices, indices):
            row, col = divmod(index, segments)
            u = 1.0 if wraps and col == 0 else col / segments
            uv[loop].uv = (u, (profile[row][1] - profile[0][1]) / height)
    return obj


def arch(part, segments):
    vertices, faces = [], [(0, 1, 2, 3)]
    depth = part["depth_m"] / 2
    for i in range(segments + 1):
        angle = math.pi * i / segments
        for radius, y in ((part["radius_m"], -depth), (part["radius_m"], depth),
                          (part["inner_radius_m"], depth), (part["inner_radius_m"], -depth)):
            vertices.append((radius * math.cos(angle), y, radius * math.sin(angle)))
        if i:
            for j in range(4):
                a, b = (i - 1) * 4 + j, (i - 1) * 4 + (j + 1) % 4
                faces.append((a, b, b + 4, a + 4))
    faces.append(tuple(range(len(vertices) - 4, len(vertices))))
    return solid("Arch", vertices, faces, False)


def tube(part, segments):
    curve = bpy.data.curves.new("Tube", type="CURVE")
    curve.dimensions = "3D"
    curve.resolution_u = 6
    curve.bevel_depth = part["radius_m"]
    curve.bevel_resolution = max(0, round(segments / 2) - 2)
    curve.use_fill_caps = True
    spline = curve.splines.new("BEZIER")
    spline.bezier_points.add(len(part["points_m"]) - 1)
    for point, xyz in zip(spline.bezier_points, part["points_m"]):
        point.co = to_blender(xyz)
        point.handle_left_type = point.handle_right_type = "AUTO"
    spline.use_smooth = part.get("smooth", True)
    obj = bpy.data.objects.new("Tube", curve)
    bpy.context.collection.objects.link(obj)
    return obj


def primitive(part):
    ops = bpy.ops.mesh
    shape = part["shape"]
    n = part.get("segments", 32)
    if shape == "tube":
        return tube(part, n)
    if shape == "lathe":
        return lathe(part, n)
    if shape == "arch":
        obj = arch(part, n)
    else:
        if shape == "box":
            ops.primitive_cube_add(size=1)
            x, y, z = part["size_m"]
            bpy.context.object.data.transform(Matrix.Diagonal((x, z, y, 1.0)))
        elif shape == "cylinder":
            ops.primitive_cylinder_add(radius=part["radius_m"], depth=part["height_m"], vertices=n)
        elif shape == "cone":
            ops.primitive_cone_add(radius1=part["radius_m"], radius2=part.get("top_radius_m", 0),
                                   depth=part["height_m"], vertices=n)
        elif shape == "sphere":
            ops.primitive_uv_sphere_add(radius=part["radius_m"], segments=n, ring_count=max(3, n // 2))
        elif shape == "torus":
            ops.primitive_torus_add(major_radius=part["radius_m"], minor_radius=part["tube_m"],
                                    major_segments=n, minor_segments=max(6, n // 3))
        else:
            raise ValueError("Unknown primitive")
        obj = bpy.context.object
    smooth = part.get("smooth", shape in {"sphere", "torus"} or (shape in {"cylinder", "cone"} and n >= 24))
    for poly in obj.data.polygons:
        poly.use_smooth = smooth and (shape not in {"cylinder", "cone"} or abs(poly.normal.z) < .999)
    return obj


def generate(job, recipe):
    objects, materials = {}, {}
    bpy.data.texts.new("Venus.recipe.json").write(recipe.read_text(encoding="utf-8"))
    for index, part in enumerate(job["parts"]):
        pid = part.get("id", f"part.{index + 1}")
        obj = primitive(part)
        obj.name = obj.data.name = pid
        obj.location = to_blender(part.get("at_xyz", (0, 0, 0)))
        obj.rotation_mode = "QUATERNION"
        obj.rotation_quaternion = rotation(part.get("rotation_deg", (0, 0, 0)))
        spec = part.get("material", {})
        key = json.dumps(spec, sort_keys=True)
        if key not in materials:
            materials[key] = material(spec, "PBR." + pid)
        obj.data.materials.append(materials[key])
        objects[pid] = obj
    for (pid, obj), part in zip(objects.items(), job["parts"]):
        for item in part.get("boolean", []):
            mod = obj.modifiers.new("CSG." + item["target"], "BOOLEAN")
            mod.operation = item["operation"].upper()
            mod.object = objects[item["target"]]
            mod.solver = "EXACT"
        if "bevel_m" in part:
            mod = obj.modifiers.new("Edge finish", "BEVEL")
            mod.width = part["bevel_m"]
            mod.segments = part.get("bevel_segments", 3)
            mod.limit_method = "ANGLE"
            mod.angle_limit = math.radians(30)
            mod.harden_normals = True
            mod.use_clamp_overlap = True
        if "array" in part:
            mod = obj.modifiers.new("Linear array", "ARRAY")
            mod.count = part["array"]["count"]
            mod.use_relative_offset = False
            mod.use_constant_offset = True
            mod.constant_offset_displace = obj.rotation_quaternion.inverted() @ to_blender(part["array"]["step_m"])
        if pid in job["cutters"]:
            obj.hide_render = True
            obj.display_type = "WIRE"
            obj.hide_set(True)
    bpy.ops.object.select_all(action="DESELECT")
    first = next(obj for pid, obj in objects.items() if pid not in job["cutters"])
    first.select_set(True)
    bpy.context.view_layer.objects.active = first
    bpy.context.view_layer.update()


def snapshot(job, export):
    """Evaluate current-frame geometry into a disposable scene, leaving authoring files untouched."""
    context = bpy.context
    graph = context.evaluated_depsgraph_get()
    objects = []
    for instance in graph.object_instances:
        obj = instance.object
        if obj.type not in {"MESH", "CURVE", "FONT", "SURFACE", "META"} or obj.hide_render or not instance.show_self:
            continue
        if not instance.is_instance and not obj.original.visible_get():
            continue
        # Blender 5.2 reports bevelled curves twice, once as the curve and again as its
        # generated surface. new_from_object(curve) already includes the latter.
        if (instance.is_instance and instance.parent and obj.type == "MESH" and
                obj.original.type != "MESH" and obj.original == instance.parent.original):
            continue
        objects.append((obj.original, instance.matrix_world.copy()))
        if len(objects) > job["max_objects"]:
            raise ValueError("Visible object count exceeds model budget")
    vertices = triangles = 0
    low, high = [math.inf] * 3, [-math.inf] * 3
    materials, meshes = set(), []
    for source, xf in objects:
        obj = source.evaluated_get(graph)
        mesh = bpy.data.meshes.new_from_object(obj, preserve_all_data_layers=True, depsgraph=graph)
        if mesh is None or not mesh.polygons:
            continue
        vertices += len(mesh.vertices)
        triangles += sum(p.loop_total - 2 for p in mesh.polygons)
        if triangles > job["max_triangles"] or vertices > 2_000_000:
            raise ValueError("Evaluated geometry exceeds model budget")
        for index, slot in enumerate(obj.material_slots):
            if slot.material:
                materials.add(slot.material.name)
                if index < len(mesh.materials):
                    mesh.materials[index] = slot.material
        for v in mesh.vertices:
            x, y, z = xf @ v.co
            for k, value in enumerate((x, z, -y)):
                if not math.isfinite(value) or abs(value) > 1e7:
                    raise ValueError("Invalid mesh coordinates")
                low[k] = min(low[k], value)
                high[k] = max(high[k], value)
        if job["action"] == "model.generate" and mesh.uv_layers.active:
            # Bevel interpolation varies by a few float ULPs between Blender invocations.
            # Quantize generated UVs only. Preserve hand-edited UVs on .blend import.
            for loop in mesh.uv_layers.active.data:
                loop.uv = tuple(round(value, 5) for value in loop.uv)
        meshes.append((source.name, mesh, xf))
    if not meshes:
        raise ValueError("No visible surface geometry in active scene")
    if export:
        staging = bpy.data.scenes.new("Venus export")
        for name in dict.fromkeys(name for name, _, _ in meshes):
            original = bpy.data.objects.get(name)
            if original and not original.library:
                original.name = "Source." + name
        for name, mesh, xf in meshes:
            frozen = bpy.data.objects.new(name, mesh)
            staging.collection.objects.link(frozen)
            # Matrix decomposition loses shear from rotated children of non-uniformly scaled parents.
            if any(abs((Matrix.LocRotScale(*xf.decompose()) - xf)[i][j]) > 1e-5 for i in range(3) for j in range(3)):
                mesh.transform(xf)
                if xf.determinant() < 0:
                    mesh.flip_normals()
            else:
                frozen.matrix_world = xf
        context.window.scene = staging
        context.view_layer.update()
        result = bpy.ops.export_scene.gltf(
            filepath=str(export), export_format="GLB", use_active_scene=True, export_yup=True,
            export_animations=False, export_skins=False, export_morph=False, export_cameras=False,
            export_lights=False, export_normals=True, export_texcoords=True, export_materials="EXPORT",
        )
        if "FINISHED" not in result:
            raise RuntimeError("glTF export failed")
    return {"blender": bpy.app.version_string, "objects": len(meshes), "materials": len(materials),
            "vertices": vertices, "triangles": triangles, "bounds": [low, high],
            "size_m": [b - a for a, b in zip(low, high)]}


def canonical_indices(path):
    """Stabilize the opaque procedural mesh hash when Blender emits triangles in a different order."""
    # Keep all winding, vertex data and primitive boundaries intact. Transparent imported meshes
    # can depend on their draw order, so this only runs for our own opaque generated geometry.
    with path.open("r+b") as stream, mmap.mmap(stream.fileno(), 0) as data:
        length = struct.unpack_from("<I", data, 12)[0]
        doc = json.loads(data[20:20 + length])
        for mesh in doc["meshes"]:
            for primitive in mesh["primitives"]:
                if "indices" not in primitive or primitive.get("mode", 4) != 4:
                    continue
                accessor = doc["accessors"][primitive["indices"]]
                view = doc["bufferViews"][accessor["bufferView"]]
                if "byteStride" in view or "sparse" in accessor:
                    continue
                kind = {5121: "B", 5123: "H", 5125: "I"}[accessor["componentType"]]
                triangle = struct.Struct("<3" + kind)
                start = 28 + length + view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
                stop = start + triangle.size * (accessor["count"] // 3)
                for i, row in enumerate(sorted(triangle.iter_unpack(data[start:stop]))):
                    triangle.pack_into(data, start + i * triangle.size, *row)


def main():
    directory = Path(sys.argv[sys.argv.index("--") + 1]).parent
    job = json.loads((directory / "job.json").read_text(encoding="utf-8"))
    output = directory / "output"
    action = job["action"]
    if bpy.context.preferences.filepaths.use_scripts_auto_execute:
        raise RuntimeError("Expected auto-execution to be disabled")
    if action == "blender.import":
        result = bpy.ops.wm.open_mainfile(filepath=job["source"], load_ui=False, use_scripts=False)
        if "FINISHED" not in result:
            raise RuntimeError("Could not open Blender file")
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.context.scene.unit_settings.system = "METRIC"
        if action == "model.generate":
            generate(job, output / "recipe.json")
        elif action == "blender.export":
            result = bpy.ops.import_scene.gltf(filepath=job["source"], import_pack_images=True)
            if "FINISHED" not in result:
                raise RuntimeError("Could not import GLB")
        else:
            raise ValueError("Unknown modeling operation")
        bpy.context.preferences.filepaths.save_version = 0
        result = bpy.ops.wm.save_as_mainfile(filepath=str(output / "model.blend"), compress=True)
        if "FINISHED" not in result:
            raise RuntimeError("Could not save Blender file")
    stats = snapshot(job, None if action == "blender.export" else output / "model.glb")
    if action == "model.generate":
        canonical_indices(output / "model.glb")
    if job.get("check_recipe"):
        source = bpy.data.texts.get("Venus.recipe.json")
        stats["recipe_sha256"] = (hashlib.sha256(source.as_string().encode("utf-8")).hexdigest()
                                 if source else None)
        stats["file_version"] = ".".join(map(str, bpy.data.version))
    (directory / "report.json").write_text(json.dumps(stats, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main()
