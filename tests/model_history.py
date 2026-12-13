#!/usr/bin/env python3
"""Portable project model identity, explicit reimport, bulk migration and damage recovery."""
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
from engine import api, models, workspace


def triangle(size):
    raw = struct.pack("<9f", 0, 0, 0, size, 0, 0, 0, 1, 0)
    doc = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": len(raw)}],
           "bufferViews": [{"buffer": 0, "byteLength": len(raw)}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
                          "min": [0, 0, 0], "max": [size, 1, 0]}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
           "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}]}
    header = json.dumps(doc).encode()
    header += b" " * (-len(header) % 4)
    return (struct.pack("<4sIII4s", b"glTF", 2, 28+len(header)+len(raw), len(header), b"JSON")
            + header + struct.pack("<I4s", len(raw), b"BIN\0") + raw)


class Sources(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="venus-source-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.project = self.tmp / "A"
        workspace.create(self.project, "Trial", "blank")
        self.scene = self.project / "Scenes/main.json"

    def invoke(self, method, params):
        result = api.invoke(method, {**params, "project": str(self.project)})
        if hasattr(self, "calls"):
            self.calls.append({"tool":method, "params":params, "reply":result})
        return result

    def call(self, method, **params):
        result = self.invoke(method, params)
        self.assertTrue(result["ok"], result)
        return result["result"]

    def refused(self, code, method, **params):
        initial = self.scene.read_bytes()
        result = self.invoke(method, params)
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["error"]["code"], code)
        self.assertEqual(self.scene.read_bytes(), initial)

    def cli(self, method, **params):
        out = subprocess.run([sys.executable, str(ROOT / "venus"), "--project", str(self.project),
                              method, json.dumps(params)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        return json.loads(out.stdout)["result"]

    def register(self, size=1, **kwargs):
        source = self.tmp / "external.glb"
        source.write_bytes(triangle(size))
        return self.call("model.import", path=str(source), **kwargs)

    @property
    def rev(self):
        return json.loads(self.scene.read_bytes())["revision"]

    def place(self, model, eid):
        return self.call("asset.place", id=eid, asset=model["asset"], source_id=model["source_id"],
                         base_revision=self.rev, request_id="place." + eid, at_xyz=[1, 2, 3], collision="trimesh")

    def ops(self, *ops):
        return self.call("scene.apply", operations=list(ops), request_id=f"edit.{self.rev}", base_revision=self.rev)

    def replace(self, model, eid, scope="selected"):
        return {"op": "replace_model", "id": eid, "asset": model["asset"], "source_id": model["source_id"],
                "version": model["version"], "scope": scope}

    def test_two_sources_same_geometry_restart_and_move(self):
        params = {"name": "Twin Pillars", "parts": [
            {"shape": "box", "id": "base", "size_m": [1, 2, 1], "bevel_m": .02,
             "array": {"count": 2, "step_m": [2, 0, 0]}}]}
        a, b = [self.cli("model.generate", **params) for _ in range(2)]
        self.assertEqual(a["asset"], b["asset"])
        self.assertNotEqual(a["logical_id"], b["logical_id"])
        self.assertNotEqual(a["source_id"], b["source_id"])
        self.assertNotEqual(a["blend"], b["blend"])
        self.place(a, "first")
        self.place(b, "second")
        matches = self.call("asset.search", category="model")["items"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(set(matches[0]["source_ids"]), {a["source_id"], b["source_id"]})
        self.assertNotIn("source_id", matches[0])
        self.project = self.project.rename(self.tmp / "Moved Project")
        self.scene = self.project / "Scenes/main.json"
        executable = self.call("blender.status")["executable"]
        for idx, (eid, original) in enumerate((("first", a), ("second", b)), 3):
            row = self.cli("model.source", id=eid)
            self.assertEqual(row["source_id"], original["source_id"])
            self.assertEqual(row["status"], "clean")
            path = self.project / original["source_path"]
            self.assertEqual(Path(row["blend"]), path)
            # A new OS process edits the surviving ARRAY modifier, not a baked GLB mesh.
            expr = ("import bpy; o=bpy.data.objects['base']; assert o.modifiers[-1].type=='ARRAY'; "
                    f"o.modifiers[-1].count={idx}; bpy.ops.wm.save_as_mainfile(filepath=bpy.data.filepath)")
            process = subprocess.run([executable, "--background", "--factory-startup", "--disable-autoexec",
                                      "--offline-mode", "--python-exit-code", "7", str(path), "--python-expr", expr],
                                     capture_output=True, timeout=45)
            self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
            current = self.cli("model.source", id=eid)
            self.assertEqual(current["status"], "modified")
            self.refused("model_source_changed", "model.reimport", source_id=row["source_id"],
                         expected_sha256=row["current_sha256"])
            ready = self.cli("model.reimport", source_id=row["source_id"], expected_sha256=current["current_sha256"])
            self.assertEqual(ready["source_id"], row["source_id"])
            self.assertEqual(ready["logical_id"], row["logical_id"])
            self.assertEqual(ready["version"], 2)
            self.assertAlmostEqual(ready["stats"]["size_m"][0], 2 * idx - 1, places=4)
            self.assertTrue(self.cli("model.source", id=eid)["outdated"])
            self.ops(self.replace(ready, eid))
            self.assertEqual(self.cli("model.source", id=eid)["asset"], ready["asset"])
        self.assertEqual(self.call("model.sources")["total"], 2)

    def test_100_instances_lock_10_update_90_and_revert(self):
        self.exercise_bulk(self.project, [])

    def exercise_bulk(self, project, calls):
        """Run the same 100-reference scenario on a disposable blank or populated project."""
        self.calls = calls
        self.project = project
        self.scene = project / "Scenes/main.json"
        base = self.call("model.generate", name="Coastal Arch", parts=[
            {"id": "columns", "shape": "box", "size_m": [.5, 2, .65], "at_xyz": [-1.5, 1, 0],
             "array": {"count": 2, "step_m": [3, 0, 0]}},
            {"id": "canopy", "shape": "arch", "inner_radius_m": 1.25, "radius_m": 1.75,
             "depth_m": .65, "at_xyz": [0, 2, 0], "bevel_m": .03}])
        self.call("asset.place", id="gate.0", asset=base["asset"], source_id=base["source_id"],
                  base_revision=self.rev, request_id="place.gate.0", at_xyz=[-18, 2, -18], collision="trimesh")
        self.ops({"op": "component_set", "id": "gate.0", "component": {"type": "interactable", "radius_m": 2}},
                 *[{"op": "duplicate_entity", "source_id": "gate.0", "id": f"gate.{i}",
                    "offset_delta_m": [i % 10 * 4, 0, i // 10 * 4]} for i in range(1, 100)])
        self.ops(*[{"op": "model_lock", "id": f"gate.{i}", "locked": True} for i in range(10)])
        before = json.loads(self.scene.read_bytes())
        initial = self.call("project.describe")["content_sha256"]
        source = self.call("model.source", id="gate.99")
        self.assertEqual((source["references"], source["locked_count"]), (100, 10))
        # Deepen both the soffit and the piers by 50% in the original editable Blender file.
        program = ("import bpy; bpy.data.objects['columns'].scale.y=1.5; "
                   "bpy.data.objects['canopy'].scale.y=1.5; bpy.ops.wm.save_as_mainfile(filepath=bpy.data.filepath)")
        proc = subprocess.run([self.call("blender.status")["executable"], "--background", "--factory-startup",
                               "--disable-autoexec", "--offline-mode", "--python-exit-code", "7",
                               source["blend"], "--python-expr", program], capture_output=True, timeout=45)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        modified = self.call("model.source", id="gate.99")
        self.assertEqual(modified["status"], "modified")
        next_version = self.call("model.reimport", source_id=base["source_id"],
                                 expected_sha256=modified["current_sha256"])
        self.assertNotEqual(next_version["asset"], base["asset"])
        self.assertEqual(next_version["source_id"], base["source_id"])
        self.assertEqual(next_version["logical_id"], base["logical_id"])
        self.assertAlmostEqual(next_version["stats"]["size_m"][2], .975, places=4)
        self.assertEqual(self.rev, before["revision"])
        self.refused("model_locked", "scene.apply", base_revision=self.rev, request_id="blocked",
                     operations=[self.replace(next_version, "gate.0")])
        args = dict(base_revision=self.rev, request_id="sync",
                    operations=[self.replace(next_version, "gate.99", "unlocked")])
        preview = self.call("scene.apply", dry_run=True, **args)
        self.assertEqual(len(preview["changes"]), 90)
        receipt = self.call("scene.apply", **args)
        self.assertEqual(receipt["content_sha256"], preview["content_sha256"])
        self.assertTrue(self.call("scene.apply", **args)["replayed"])
        self.assertEqual(self.rev, before["revision"] + 1)
        after = json.loads(self.scene.read_bytes())
        locked = {f"gate.{i}" for i in range(10)}
        updated = {f"gate.{i}" for i in range(10, 100)}
        self.assertEqual([e["id"] for e in before["entities"]], [e["id"] for e in after["entities"]])
        for old, new in zip(before["entities"], after["entities"]):
            if old["id"] in locked | updated:
                self.assertTrue(old.get("components"))
                self.assertEqual(bool(old["asset"].get("locked")), old["id"] in locked)
            if old["id"] in updated:
                self.assertEqual(new["asset"]["version"], 2)
                self.assertEqual(new["asset"]["id"], next_version["asset"])
                self.assertEqual(old, {**new, "asset": old["asset"]})
            else:
                self.assertEqual(old, new)
        inventory = self.call("model.sources")
        versions = {item["version"]:set(item["entities"]) for item in inventory["items"]
                    if item.get("source_id") == base["source_id"]}
        self.assertEqual(versions, {1:locked,2:updated})
        undo = self.call("scene.revert", base_revision=self.rev, request_id="undo", to_revision=before["revision"])
        self.assertEqual(undo["content_sha256"], initial)
        self.assertEqual(json.loads(self.scene.read_bytes())["entities"], before["entities"])
        self.assertEqual(self.rev, before["revision"] + 2)
        return {"receipt": receipt, "undo": undo, "initial_sha256": initial, "arch_depth_m": next_version["stats"]["size_m"][2],
                "references": source["references"], "locked": len(versions[1]), "updated": len(versions[2]),
                "restored": source["references"], "source_id": base["source_id"]}

    def test_selected_only_and_validation(self):
        first, other = self.register(), self.register(2)
        self.place(first, "A")
        self.place(first, "B")
        self.refused("model_source_mismatch", "scene.apply", base_revision=2, request_id="wrong",
                     operations=[self.replace(other, "A", "unlocked")])
        self.refused("model_source_mismatch", "asset.place", asset=other["asset"], source_id=first["source_id"],
                     base_revision=2, request_id="different")
        self.refused("model_source_mismatch", "asset.place", asset=first["asset"], source_id=first["source_id"],
                     version=9, base_revision=2, request_id="different")
        self.refused("model_source_invalid", "model.source", source_id="../../bad")
        self.ops(self.replace(other, "A"))
        self.assertEqual(self.call("model.source", id="B")["source_id"], first["source_id"])
        self.assertEqual(self.call("model.source", id="A")["source_id"], other["source_id"])

    def test_legacy_no_mutation_and_fork(self):
        raw = self.tmp / "old.glb"
        raw.write_bytes(triangle(2))
        with workspace.use_project(self.project):
            model = models.import_model({"path": str(raw)}, register_source=False)
        self.call("asset.place", id="old", asset=model["asset"], base_revision=0, request_id="v2.1")
        old = self.scene.read_bytes()
        self.assertEqual(self.call("model.source", id="old")["status"], "legacy")
        self.assertEqual(self.call("model.sources")["items"][0]["status"], "legacy")
        self.assertEqual(self.scene.read_bytes(), old)
        self.assertFalse((self.project / "Models" / "Sources").exists())
        fork = self.call("blender.export", asset=model["asset"])
        self.ops(self.replace(fork, "old"))
        self.assertEqual(self.cli("model.source", id="old")["blend"], fork["blend"])

    def test_unavailable_source_still_runs(self):
        r = self.register()
        self.place(r, "gate")
        sid = r["source_id"]
        metadata = self.project / "Models/Sources" / (sid + ".json")
        original = metadata.read_bytes()
        writable = self.project / r["source_path"]
        runtime = Path(r["glb"])
        writable.write_bytes(b"bad model")
        self.assertEqual(self.call("model.source", id="gate")["status"], "invalid")
        self.refused("model_source_invalid", "model.reimport", source_id=sid)
        writable.unlink()
        self.refused("model_source_missing", "model.reimport", source_id=sid)
        self.assertEqual(self.call("model.source", id="gate")["status"], "missing")
        writable.symlink_to(self.tmp / "external.glb")
        self.refused("model_source_invalid", "model.reimport", source_id=sid)
        self.assertNotIn("glb", self.call("model.source", id="gate"))
        self.assertEqual(metadata.read_bytes(), original)
        metadata.write_text("{broken")
        self.assertEqual(self.call("model.source", id="gate")["status"], "invalid")
        self.assertTrue(self.call("project.audit")["ok"])
        self.assertEqual(runtime.read_bytes(), triangle(1))
        self.assertEqual(self.rev, 1)

    def test_corrupt_blender_source(self):
        r = self.call("model.generate", name="Trial", parts=[{"shape": "sphere", "radius_m": .5}])
        self.place(r, "gate")
        source = Path(r["blend"])
        source.write_bytes(b"corrupt")
        self.refused("model_source_invalid", "model.reimport", source_id=r["source_id"])
        self.assertTrue(self.call("project.audit")["ok"])
        self.assertEqual("model." + hashlib.sha256(Path(r["glb"]).read_bytes()).hexdigest(), r["asset"])
        self.assertEqual(self.call("model.source", id="gate")["version"], 1)

    def test_interrupted_version_publish_and_stale_client(self):
        r = self.register()
        self.place(r, "gate")
        sid = r["source_id"]
        source = self.project / r["source_path"]
        source.write_bytes(triangle(3))
        old = self.call("model.source", id="gate")
        self.assertTrue(self.call("model.reimport", source_id=sid, dry_run=True)["dry_run"])
        self.assertEqual(old, self.call("model.source", id="gate"))
        with patch.object(Path, "replace", side_effect=OSError("read only")):
            self.refused("io_error", "model.reimport", source_id=sid)
        self.assertEqual(old, self.call("model.source", id="gate"))
        r2 = self.call("model.reimport", source_id=sid)
        self.assertEqual(self.call("model.reimport", source_id=sid)["version"], 2)
        self.ops({"op": "model_lock", "id": "gate", "locked": True})
        self.refused("revision_conflict", "scene.apply", request_id="stale", base_revision=1,
                     operations=[self.replace(r2, "gate")])

    def test_explicit_adoption_with_multiple_legacy_sources(self):
        spec = {"name": "Old Gate", "parts": [{"shape": "box", "size_m": [3, 1, 1]}]}
        a, b = [self.call("model.generate", **spec) for _ in range(2)]
        # The 2.1 fixture predates source records. Its GLBs and Blender folders remain.
        sources = self.project / "Models" / "Sources"
        for row in (a, b):
            (sources / (row["source_id"] + ".json")).unlink()
        sources.rmdir()
        self.call("asset.place", id="old", asset=a["asset"], base_revision=0, request_id="old")
        self.ops({"op": "duplicate_entity", "source_id": "old", "id": "second"})
        initial = self.scene.read_bytes()
        self.assertEqual(self.call("model.adopt", asset=a["asset"], dry_run=True)["total"], 2)
        self.refused("model_source_ambiguous", "model.adopt", asset=a["asset"])
        self.refused("model_source_mismatch", "model.adopt", asset=a["asset"], path=str(self.tmp / "absent.blend"))
        self.assertFalse(sources.exists())
        Path(a["recipe"]).write_text(json.dumps(dict(spec, name="wrong")))
        self.refused("model_source_mismatch", "model.adopt", asset=a["asset"], path=a["source_path"])
        adopted = self.call("model.adopt", asset=b["asset"], path=b["source_path"])
        repeated = self.call("model.adopt", asset=b["asset"], path=b["blend"])
        self.assertEqual(adopted["source_id"], repeated["source_id"])
        self.assertEqual(initial, self.scene.read_bytes())
        result = self.ops(self.replace(adopted, "old", "unlocked"))
        self.assertEqual(len(result["changes"]), 2)
        self.assertEqual(self.cli("model.source", id="second")["blend"], b["blend"])

    def test_manifest_portability(self):
        r = self.register(origin="Workshop test", license="test-only", rights="restricted")
        self.register(2)
        self.place(r, "gate")
        summary = self.call("model.sources")
        self.assertEqual(summary["total"], 1)
        self.assertEqual(self.call("model.sources", include_unused=True)["total"], 2)
        self.assertNotIn(str(self.tmp), json.dumps(summary))
        self.assertIn("rights_restricted", {warning["code"] for warning in summary["warnings"]})
        row = summary["items"][0]
        self.assertEqual(row["origin"], "Workshop test")
        self.assertEqual(row["license"], "test-only")
        self.assertEqual(row["source_sha256"], r["source_sha256"])
        self.assertEqual(row["path"], r["source_path"])
        self.assertEqual(self.call("project.audit")["model_sources"], summary)
        self.call("model.provenance", source_id=r["source_id"], rights="licensed", dry_run=True)
        self.assertEqual(self.call("model.sources"), summary)
        self.call("model.provenance", source_id=r["source_id"], rights="licensed", license="studio-only")
        self.assertEqual(self.call("model.sources")["warnings"], [])
        self.assertEqual(self.rev, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
