"""End-to-end project integrity tests. No changes outside temporary workspaces."""
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import api, state, workspace


def edit(*ops):
    return {"op": "scene.apply", "operations": list(ops)}


def field(eid, key, value):
    return {"op": "set", "id": eid, "field": key, "value": value}


def box(eid, **params):
    return {"op": "add_primitive", "shape": "box", "id": eid, "at_xyz": [0,0,0], **params}


class Integrity(unittest.TestCase):
    def setUp(self):
        mode = patch.dict(os.environ, VENUS_NO_WORKER="1")
        mode.start()
        self.addCleanup(mode.stop)
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.root = Path(sandbox.name).resolve()
        self.project = self.root / "Project"
        workspace.create(self.project, "Scene", "blank")
        context = workspace.use_project(self.project)
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.original = state.content_hash(state.load())

    def apply(self, *operations):
        rev = state.load()["revision"]
        return api.call("scene.apply", {"base_revision":rev, "request_id":str(rev), "operations":list(operations)})

    def undo(self, rev):
        return api.call("scene.revert", {"base_revision":state.load()["revision"], "request_id":"undo", "to_revision":rev})

    def test_crate_physics_round_trip(self):
        initial = self.apply({"op":"add_crate","id":"c","at_xz":[1,2]})
        changed = self.apply(field("c","physics.drag",1.2),field("c","physics.material","metal"),
                             field("c","physics.restitution",0.25),field("c","physics.buoyancy_scale",1.8))
        self.assertNotEqual(changed["content_sha256"], initial["content_sha256"])
        got = state.query({"id":"c"})["items"][0]["physics"]
        self.assertEqual((got["mass_kg"], got["material"], got["drag"]), (20.0,"metal",1.2))
        self.assertEqual(self.undo(1)["content_sha256"], initial["content_sha256"])

    def test_invalid_edits_never_persist(self):
        self.apply(box("a"))
        previous = workspace.SOURCE.read_bytes()
        for operation in ({"op":"duplicate_entity","source_id":"a","id":"b","scale":[-1,1,1]},
                          {"op":"duplicate_entity","source_id":"a","id":"c","offset_delta_m":[0,1e9,0]},
                          box("d",at_xyz=[1e200,2,3])):
            with self.assertRaises(state.Fault):
                self.apply(operation)
            self.assertEqual(workspace.SOURCE.read_bytes(), previous)

    def test_scripts_owned_only_and_rollback(self):
        scripts = self.project / "Scripts"
        scripts.mkdir()
        external = scripts / "mine.js"
        external.write_text("user source")
        self.apply(box("a"))
        self.assertEqual(external.read_text(), "user source")
        op = {"op":"script_set","id":"logic.tick","code":"function tick() {}"}
        dest = scripts / "logic_tick.js"
        old = workspace.SOURCE.read_bytes()
        replace = os.replace
        def fail(src, dst):
            if dst == workspace.SOURCE:
                raise OSError("simulated scene IO failure")
            replace(src, dst)
        with patch.object(os, "replace", fail), self.assertRaises(OSError):
            self.apply(op)
        self.assertFalse(dest.exists())
        self.assertEqual(workspace.SOURCE.read_bytes(), old)
        self.apply(op)
        with self.assertRaises(state.Fault):
            self.apply(dict(op, id="logic_tick"))
        dest.write_text("external change")
        with self.assertRaises(state.Fault):
            self.undo(0)
        self.assertEqual(dest.read_text(), "external change")
        self.assertEqual(state.load()["revision"], 2)

    def test_candidate_and_commit(self):
        params = {"base_revision":0, "request_id":"build", "checks":{"max_entities":4, "required_ids":["lamp"]},
                  "steps":[edit(box("base", at_xyz=[0,0,0], rotation_deg=[0,90,0], scale=[2,3,1])),
                           {"op":"scene.compose","action":"place_on_surface","primitive":{"shape":"sphere","radius_m":0.3},
                            "id":"lamp","on_entity":"base","offset_xz":[0.2,0.4],"attach_as_child":True},
                           edit({"op":"translate","space":"world","id":"lamp","delta_m":[0.6,0,0.2]})]}
        before = workspace.SOURCE.read_bytes()
        preview = api.call("scene.transaction", dict(params, dry_run=True, preview={"width":320,"height":200,"target":"lamp"}))
        self.assertTrue(Path(preview["preview"]["rgb"]).is_file())
        self.assertEqual(preview["content_sha256"], preview["preview"]["content_sha256"])
        self.assertEqual(workspace.SOURCE.read_bytes(), before)
        rejected = api.invoke("scene.transaction", dict(params,expected_sha256="0"*64))
        self.assertEqual(rejected["error"]["code"], "preview_mismatch")
        self.assertEqual(workspace.SOURCE.read_bytes(), before)
        params["expected_sha256"] = preview["content_sha256"]
        receipt = api.call("scene.transaction", params)
        self.assertEqual(receipt["revision"], 1)
        self.assertTrue(api.call("scene.transaction",params)["replayed"])
        rec = api.call("scene.spatial", {"ids":["lamp"]})["items"][0]
        self.assertLess(math.dist(rec["position_m"], [0.8,3,0.6]), 1e-4)
        self.assertEqual(api.call("scene.history", {})["items"][0]["affected_ids"], ["base","lamp"])
        self.assertEqual(self.undo(0)["content_sha256"], self.original)

    def test_abort_mid_batch(self):
        before = workspace.SOURCE.read_bytes()
        body = {"base_revision":0,"request_id":"bad","steps":[edit(box("anchor")),edit(box("anchor"))]}
        self.assertEqual(api.invoke("scene.transaction",body)["error"]["step_index"], 1)
        body.update(steps=body["steps"][:1], checks={"max_entities":1})
        self.assertEqual(api.invoke("scene.transaction",body)["error"]["code"], "scene_check_failed")
        self.assertEqual(workspace.SOURCE.read_bytes(), before)

    def test_repeated_undo_is_linear(self):
        for i in range(11):
            self.apply(box("piece" + str(i)))
        for target in reversed(range(11)):
            reply = api.call("scene.revert", {"request_id":"undo-" + str(target),
                             "base_revision":state.load()["revision"], "to_revision":target})
            self.assertEqual(len(reply["changes"]), 1)
        self.assertEqual(state.content_hash(state.load()), self.original)

    def test_stale_writers(self):
        cmd = [sys.executable,str(ROOT / "venus"),"--project",str(self.project),"scene.apply"]
        writers = [subprocess.Popen([*cmd, json.dumps({"base_revision":0,"request_id":str(i),"operations":[box("b"+str(i))]})],
                                    stdout=subprocess.PIPE, text=True) for i in range(4)]
        replies = [json.loads(p.communicate(timeout=20)[0]) for p in writers]
        self.assertEqual(sum(r["ok"] for r in replies),1)
        self.assertEqual(sum(r.get("error",{}).get("code") == "revision_conflict" for r in replies),3)
        self.assertEqual(len(state.load()["entities"]),2)

    def test_large_selection_and_malformed_scatter(self):
        ids = ["b" + str(i) for i in range(75)]
        self.apply(*(box(key, at_xyz=[i,0,i]) for i,key in enumerate(ids)))
        result = api.call("scene.compose", {"action":"align","ids":ids, "align_z":"min","request_id":"align","base_revision":1})
        self.assertEqual(len(result["changes"]), 74)
        p = {"base_revision":2, "request_id":"bad", "action":"scatter","bounds_xz":[-4,-4,4,4]}
        for item in (False, {}, {"asset":"model.bad","weight":-1}, {"asset":"other","scale_range":[0,3]}):
            self.assertEqual(api.invoke("scene.compose",dict(p,assets=[item]))["error"]["code"],"invalid_params")
        self.assertEqual(state.load()["revision"],2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
