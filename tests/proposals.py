"""Review queue integrity, gameplay isolation, crash recovery and path editing."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from engine import api, state, workspace


def box(i="anchor", p=(0,0,0)):
    return {"op":"add_primitive","id":i,"at_xyz":list(p),"shape":"box","size_m":[1,1,1]}


def edit(*ops):
    return {"op":"scene.apply","operations":list(ops)}


class Review(unittest.TestCase):
    def setUp(self):
        environment=patch.dict(os.environ,VENUS_NO_WORKER="1")
        environment.start()
        self.addCleanup(environment.stop)
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project=Path(tmp.name).resolve()/"Duplicate"
        workspace.create(self.project,"Creation Test","blank")
        context=workspace.use_project(self.project)
        context.__enter__()
        self.addCleanup(context.__exit__,None,None,None)
        self.original=workspace.SOURCE.read_bytes()
        self.h0=state.content_hash(state.load())

    def propose(self,*ops,**options):
        return api.call("scene.propose",dict({"base_revision":0,"request_id":"review","steps":[edit(*ops)],
                    "views":[{"width":240,"height":150,"target":"anchor"}]},**options))

    def test_reject_never_mutates(self):
        row=self.propose(box(),views=[{"camera":"camera.origin"},{"view":{"preset":"top_down"}},{"view":{"preset":"iso"}}])
        self.assertEqual(len(row["views"]),3)
        key={"proposal_id":row["proposal_id"]}
        self.assertEqual(api.call("scene.proposals",key)["status"],"pending")
        api.call("scene.reject",key)
        self.assertEqual(api.invoke("scene.accept",key)["error"]["code"],"proposal_not_ready")
        self.assertEqual(workspace.SOURCE.read_bytes(),self.original)

    def test_terrain_road_and_scatter(self):
        steps=[
            edit(dict(op="terrain_sculpt",id="ground",stamps=[{"type":"flatten","radius_m":4,
                  "target_y_m":1.25,"center_xz":[0,0]}])),
            edit(dict(op="add_path",id="coast",points_xz=[[-5,1],[0,1],[5,1]],width_m=1.25)),
            dict(op="scene.compose",action="scatter",primitive={"shape":"box"},bounds_xz=[-6,-6,6,6],
                 count=5,seed=314,min_spacing_m=1.5,avoid_paths=True,path_clearance_m=1)]
        r=self.propose(steps=steps,views=[{"target":"coast","view":{"preset":"iso"}}])
        self.assertEqual(r["status"],"pending")
        key={"proposal_id":r["proposal_id"]}
        saved=api.call("scene.accept",key)
        self.assertEqual(saved["content_sha256"],r["content_sha256"])
        self.assertEqual(saved["revision"],1)
        self.assertTrue(api.call("scene.accept",key)["replayed"])
        self.assertEqual(len(state.load()["entities"]),7)
        self.assertEqual(api.call("scene.revert",dict(base_revision=1,request_id="revert",to_revision=0))["content_sha256"],self.h0)

    def test_external_writer_and_refresh(self):
        row=self.propose(box())
        key={"proposal_id":row["proposal_id"]}
        api.call("scene.apply",dict(request_id="external",base_revision=0,operations=[box("keep",(3,0,4))]))
        self.assertEqual(api.invoke("scene.accept",key)["error"]["code"],"revision_conflict")
        self.assertEqual(api.call("scene.proposals",key)["status"],"stale")
        replacement=api.call("scene.propose",dict(base_revision=1,request_id="fresh",from_proposal=key["proposal_id"]))
        key={"proposal_id":replacement["proposal_id"]}
        saved=api.call("scene.accept",key)
        self.assertTrue(api.call("scene.accept",key)["replayed"])
        self.assertEqual(saved["revision"],2)
        self.assertEqual({e["id"] for e in state.load()["entities"]},{"keep","anchor","ground"})
        print(json.dumps(dict(task="A09",revision=saved["revision"],sha=saved["content_sha256"])))

    def test_failed_route_and_budget(self):
        failed=self.propose(box(),checks={"max_entities":1},
                            routes=[{"actions":[{"type":"move_to","entity":"does.not.exist"}]}])
        self.assertEqual(failed["status"],"failed")
        self.assertFalse(failed["playtests"][0]["ok"])
        self.assertTrue(any(i["code"]=="budget_exceeded" for i in failed["issues"]))
        self.assertFalse(api.invoke("scene.accept",{"proposal_id":failed["proposal_id"]})["ok"])
        self.assertEqual(workspace.SOURCE.read_bytes(),self.original)

    def test_tampered_frame_and_hash(self):
        row=self.propose(box())
        path=Path(row["views"][0]["after"])
        path.write_bytes(b"changed")
        self.assertEqual(api.invoke("scene.accept",{"proposal_id":row["proposal_id"]})["error"]["code"],"proposal_evidence_missing")
        self.assertEqual(workspace.SOURCE.read_bytes(),self.original)
        self.assertFalse(api.invoke("scene.proposals",{"proposal_id":"../"+"x"*23})["ok"])

    def test_bounded_reroute(self):
        row=self.propose(dict(op="add_player",id="walker",at_xz=[0,4],use_mannequin=False),
            {**box(),"size_m":[6,4,1],"tags":["no_climb"]},auto_repair=True,
            routes=[dict(actions=[dict(type="move_to",target_xz=[0,-4],timeout_s=8,tolerance_m=0.4)])])
        self.assertEqual(len(row["repairs"]),1,row.get("issues"))
        self.assertTrue(row["playtests"][0]["ok"],row.get("issues"))
        self.assertEqual(workspace.SOURCE.read_bytes(),self.original)

    def test_direct_move_must_pass_even_with_unrelated_assertion(self):
        row=self.propose(dict(op="add_player",id="walker",at_xz=[0,4],use_mannequin=False),
            {**box(),"size_m":[6,4,1],"tags":["no_climb"]},
            routes=[dict(actions=[dict(type="move_to",target_xz=[0,-4],timeout_s=3,tolerance_m=0.4)],
                         assertions=[dict(type="distance_min",meters=0)])])
        self.assertEqual(row["status"],"failed")
        self.assertFalse(row["playtests"][0]["ok"])
        self.assertFalse(api.invoke("scene.accept",{"proposal_id":row["proposal_id"]})["ok"])
        self.assertEqual(workspace.SOURCE.read_bytes(),self.original)

    def test_route_receipt_integrity(self):
        row=self.propose(box(),dict(op="add_player",id="walker",at_xz=[0,4],use_mannequin=False),
            routes=[dict(actions=[dict(type="wait",seconds=.35)])])
        self.assertEqual(row["status"],"pending")
        key={"proposal_id":row["proposal_id"]}
        for field in ("trajectory","report"):
            path=Path(row["playtests"][0][field])
            expected=path.read_bytes()
            path.write_bytes(b"{}")
            self.assertEqual(api.invoke("scene.accept",key)["error"]["code"],"proposal_evidence_missing")
            self.assertEqual(workspace.SOURCE.read_bytes(),self.original)
            path.write_bytes(expected)
        self.assertEqual(api.call("scene.accept",key)["revision"],1)

    def test_specific_height_only(self):
        h={"id":"anchor","min_m":1.9,"max_m":2.1,"reason":"Floating Prop"}
        r=self.propose(box(p=(0,2,0)),checks={"height_exceptions":[h],"max_floating":0})
        self.assertEqual(r["status"],"pending")
        self.assertEqual(len(r["checks"]["spatial_samples"]["intentional_heights"]),1)
        r=self.propose(box(p=(0,3,0)),request_id="other",checks={"height_exceptions":[h],"max_floating":0})
        self.assertEqual(r["status"],"failed")

    def test_path_identity_and_restore(self):
        start=api.call("scene.apply",dict(request_id="path",base_revision=0,operations=[
            {"op":"add_path","id":"walk","points_xz":[[0,0],[2,3]]}]))
        code=state.load()["entities"][-1]["pick_code"]
        api.call("scene.apply",dict(request_id="update",base_revision=1,operations=[
            {"op":"update_path","id":"walk","points_xz":[[0,0],[2,2],[4,6]],"width_m":1.7}]))
        ent=state.load()["entities"][-1]
        self.assertEqual(ent["pick_code"],code)
        self.assertEqual(ent["path"]["width_m"],1.7)
        self.assertEqual(api.call("scene.revert",dict(base_revision=2,request_id="undo",to_revision=1))["content_sha256"],start["content_sha256"])

    def test_interrupted_script_commit(self):
        child = """
from engine import api,state,workspace
import os,sys
with workspace.use_project(sys.argv[1]):
    rename=os.replace
    def interrupt(a,b):
        if b==workspace.SOURCE:
            if sys.argv[2]=='after':
                rename(a,b)
            os._exit(72)
        rename(a,b)
    os.replace=interrupt
    api.call('scene.apply',dict(base_revision=0,request_id='crash',operations=[
        dict(op='script_set',id='tick',code='function tick() {}')]))
"""
        script=self.project/"Scripts/tick.js"
        for phase in ("before","after"):
            proc=subprocess.run([sys.executable,"-c",child,str(self.project),phase],cwd=ROOT,timeout=20)
            self.assertEqual(proc.returncode,72)
            self.assertTrue(state._journal().exists())
            self.assertEqual(state.load()["revision"],int(phase=="after"))
            self.assertEqual(script.exists(),phase=="after")
            self.assertFalse(state._journal().exists())


if __name__=="__main__":
    unittest.main(verbosity=2)
