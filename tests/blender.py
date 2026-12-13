#!/usr/bin/env python3
"""Run against the installed Blender in a temporary blank project. No user scene is modified."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

from engine import api, workspace
from engine.glb import inspect_glb

BOX = {"shape": "box", "size_m": [2, 1, 4]}
RECIPE = {
    "name": "Stone Gate Test",
    "parts": [
        {"id": "wall", "shape": "box", "size_m": [3, 4, .4], "at_xyz": [0, 2, 0],
         "material": {"base_color": "#F0E8C5", "roughness": .64}, "bevel_m": .025,
         "array": {"count": 2, "step_m": [4, 0, 0]},
         "boolean": [{"operation": "difference", "target": "portal"}]},
        {"id": "portal", "shape": "cylinder", "height_m": 2, "radius_m": 1.1,
         "rotation_deg": [90, 0, 0], "at_xyz": [0, 2, 0]},
    ],
}


class BridgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="venus-bridge-")
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        self.project = self.temp / "Test Project"
        workspace.create(self.project, "Model Workflow", "blank")
        self.scene = self.project / "Scenes" / "main.json"
        self.original = self.scene.read_bytes()

    def invoke(self, method, **kwargs):
        return api.invoke(method, {**kwargs, "project": str(self.project)})

    def ok(self, method, **kwargs):
        result = self.invoke(method, **kwargs)
        self.assertTrue(result["ok"], result)
        return result["result"]

    def expect_error(self, code, method, **kwargs):
        result = self.invoke(method, **kwargs)
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["error"]["code"], code, result)
        return result["error"]

    def check_dimensions(self, stats, expected):
        for value, size in zip(stats["size_m"], expected):
            self.assertAlmostEqual(value, size, places=4)

    def test_check_only(self):
        with patch.dict(os.environ, VENUS_BLENDER=str(self.temp / "missing")):
            self.assertFalse(self.ok("blender.status")["available"])
            plan = self.ok("model.generate", **RECIPE, dry_run=True)
            self.assertEqual(plan["plan"]["cutters"], ["portal"])
            self.assertEqual(plan["plan"]["expanded_parts"], 3)
            self.expect_error("blender_missing", "model.generate", **RECIPE)
        self.assertFalse((self.project / "Models").exists())
        self.assertEqual(self.scene.read_bytes(), self.original)

    def test_reject_invalid_recipe(self):
        bad = [
            [{"shape": "box"}], [{**BOX, "radius_m": 1}], [{**BOX, "bevel_m": 1}],
            [{**BOX, "bevel_segments": 2}], [{**BOX, "material": {"base_color": "red"}}],
            [{**BOX, "rotation_deg": [float("nan"), 0, 0]}], [{**BOX, "at_xyz": [0, True, 0]}],
            [{**BOX, "id": "same"}, {**BOX, "id": "same"}],
            [{**BOX, "boolean": [{"operation": "union", "target": "part.1"}]}],
            [{**BOX, "boolean": [{"operation": "union", "target": "missing"}]}],
            [{"shape": "arch", "inner_radius_m": 2, "radius_m": 1, "depth_m": .25}],
            [{"shape": "tube", "radius_m": .1, "points_m": [[0, 0, 0], [0, 0, 0]]}],
            [{"shape": "lathe", "profile_m": [[1, 1], [1, 0]]}],
            [{"shape": "torus", "radius_m": .4, "tube_m": .5}],
            [{**BOX, "array": {"count": 4, "step_m": [0, 0, 0]}}],
            [{**BOX, "array": {"count": 128, "step_m": [5, 0, 0]}}] * 9,
            [{"shape": "sphere", "segments": 128, "radius_m": .2,
              "array": {"count": 64, "step_m": [1, 0, 0]}}],
        ]
        for i, parts in enumerate(bad):
            with self.subTest(invalid_case=i):
                err = self.expect_error("invalid_params", "model.generate", name="x", parts=parts, dry_run=True)
                self.assertIn("parts", err["field"])
        self.assertFalse((self.project / "Models").exists())

    def test_confinement_and_sources(self):
        outside = self.temp / "outside"
        outside.mkdir()
        (self.project / "Models").symlink_to(outside)
        self.expect_error("unsafe_model_path", "model.generate", **RECIPE)
        self.assertEqual(list(outside.iterdir()), [])
        self.expect_error("invalid_params", "blender.export", path="a", asset="b")
        self.expect_error("invalid_params", "blender.export")
        self.expect_error("invalid_params", "blender.import", path=str(self.scene))
        bad_glb = self.temp / "bad.glb"
        bad_glb.write_bytes(b"fake glb")
        self.expect_error("model_invalid", "blender.export", path=str(bad_glb), dry_run=True)
        bad_blend = self.temp / "bad.blend"
        bad_blend.write_bytes(b"fake blend")
        self.expect_error("invalid_params", "blender.import", path=str(bad_blend), dry_run=True)

    def test_all_shapes(self):
        parts = RECIPE["parts"] + [
            {"shape": "sphere", "radius_m": .5, "at_xyz": [0, 2, 1]},
            {"shape": "cone", "radius_m": .5, "top_radius_m": .12, "height_m": 1.3},
            {"shape": "torus", "radius_m": 1, "tube_m": .07, "at_xyz": [0, 3, 1],
             "material": {"emission_color": "#FAD794", "emission_energy": 2}},
            {"shape": "tube", "radius_m": .1, "points_m": [[0, 1, 0], [.4, 2, .2], [1, 1, 0]]},
            {"shape": "lathe", "profile_m": [[.6, 0], [.4, 1], [.45, 1.1]]},
            {"shape": "arch", "inner_radius_m": 1, "radius_m": 1.2, "depth_m": .44},
        ]
        p = self.ok("model.generate", name="../../Eight Parts", parts=parts)
        self.assertTrue(Path(p["blend"]).is_relative_to(self.project / "Models" / "Blender"))
        self.assertEqual(p["stats"]["objects"], 7)  # one hidden cutter, one tube
        self.assertGreaterEqual(p["stats"]["materials"], 3)
        report = inspect_glb(Path(p["glb"]).read_bytes())
        self.assertEqual(report["instances"], 7)
        self.assertEqual(report["triangles"], p["stats"]["triangles"])
        self.assertEqual(self.scene.read_bytes(), self.original)

    def test_real_roundtrip_and_scene_history(self):
        status = self.ok("blender.status")
        self.assertTrue(status["available"], "Blender or VENUS_BLENDER required")
        p = self.ok("model.generate", **RECIPE)
        self.assertEqual(json.loads(Path(p["recipe"]).read_bytes()), RECIPE)
        self.check_dimensions(p["stats"], [7, 4, .4])
        self.assertEqual(p["stats"]["objects"], 1)
        self.assertGreater(p["stats"]["triangles"], 128)
        self.assertEqual(p["asset"], "model." + hashlib.sha256(Path(p["glb"]).read_bytes()).hexdigest())
        reopened = self.ok("blender.export", asset=p["asset"])
        self.assertNotEqual(reopened["blend"], p["blend"])
        self.check_dimensions(reopened["stats"], [7, 4, .4])
        # Confirm that source modifiers remain editable, change a real parameter and save a new file.
        # A harmless registered text would move the wall if a later import allowed autorun.
        edited = self.temp / "Modified Model.blend"
        code = """
import bpy, sys
wall = bpy.data.objects["wall"]
assert "Venus.recipe.json" in bpy.data.texts
assert [m.type for m in wall.modifiers] == ["BOOLEAN", "BEVEL", "ARRAY"]
wall.modifiers[-1].count = 3
text = bpy.data.texts.new("check_autorun.py")
text.write("import bpy\\nbpy.data.objects['wall'].location.x = 1234")
text.use_module = True
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
"""
        proc = subprocess.run([status["executable"], "--background", "--factory-startup", "--offline-mode",
                               "--disable-autoexec", "--python-exit-code", "5", p["blend"],
                               "--python-expr", code, "--", str(edited)], capture_output=True, timeout=45)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        before = edited.read_bytes()
        fresh = self.ok("blender.import", path=str(edited), name="Triple Arch")
        self.assertEqual(before, edited.read_bytes())
        self.assertNotEqual(fresh["asset"], p["asset"])
        self.check_dimensions(fresh["stats"], [11, 4, .4])
        self.assertAlmostEqual(fresh["stats"]["bounds"][0][0], -1.5, places=4)
        self.assertEqual(self.scene.read_bytes(), self.original)
        self.ok("asset.place", base_revision=0, request_id="insert", asset=p["asset"], id="gate",
                at_xyz=[3, 4, 5], rotation_deg=[0, 30, 0], collision="trimesh")
        self.ok("scene.apply", base_revision=1, request_id="update",
                operations=[{"op": "replace_model", "id": "gate", "asset": fresh["asset"]}])
        gate = self.ok("scene.query", id="gate")["items"][0]
        self.assertEqual(gate["asset"]["id"], fresh["asset"])
        self.assertEqual(gate["position_xyz_m"], [3, 4, 5])
        self.assertEqual(gate["transform"]["rotation_deg"], [0, 30, 0])
        self.ok("scene.revert", base_revision=2, request_id="revert", to_revision=1)
        self.assertEqual(self.ok("scene.query", id="gate")["items"][0]["asset"]["id"], p["asset"])

    def test_observatory_repeatable(self):
        recipe = json.loads((ROOT / "tools/examples/observatory.json").read_bytes())
        first = self.ok("model.generate", **recipe)
        first_blend = Path(first["blend"])
        pristine = first_blend.read_bytes()
        # Simulate a hand edit to the authoring file before repeating the same request.
        first_blend.write_bytes(pristine + b"artist edit")
        second = self.ok("model.generate", **recipe)
        self.assertFalse(first["recipe_reused"])
        self.assertTrue(second["recipe_reused"])
        self.assertEqual(first_blend.read_bytes(), pristine + b"artist edit")
        self.assertFalse(Path(second["blend"]).read_bytes().endswith(b"artist edit"))
        self.assertEqual(Path(first["glb"]).read_bytes(), Path(second["glb"]).read_bytes())
        self.check_dimensions(first["stats"], [7.08, 8.975, 7.08])
        self.assertNotEqual(first["blend"], second["blend"])
        self.assertEqual(first["asset"], second["asset"])
        self.assertEqual(len(list((self.project / "Models").glob("*.glb"))), 1)
        self.assertTrue(Path(first["blend"]).exists())

    def test_array_world_axes(self):
        p = self.ok("model.generate", name="90 degrees", parts=[
            {**BOX, "rotation_deg": [0, 90, 0], "array": {"count": 2, "step_m": [6, 0, 0]}},
        ])
        self.check_dimensions(p["stats"], [10, 1, 2])
        self.check_dimensions(self.ok("blender.export", path=p["glb"])["stats"], [10, 1, 2])

    def test_no_partial_output_on_failure(self):
        self.expect_error("blender_failed", "model.generate", name="Empty Model", parts=[
            {**BOX, "boolean": [{"target": "outer", "operation": "difference"}]},
            {"id": "outer", "shape": "box", "size_m": [8, 8, 8]},
        ])
        self.assertEqual(list((self.project / "Models" / "Blender").iterdir()), [])
        self.assertEqual(self.scene.read_bytes(), self.original)


if __name__ == "__main__":
    unittest.main(verbosity=2)
