"""Reproducible adventure regression. No writes to the input world."""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from engine import api,expedition24,frames,pages24,routes24,state,workspace


def dump(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False))
def reject(call,code):
    try:call()
    except state.Fault as err:
        assert err.info["code"]==code,err.info
        return code
    raise AssertionError("expected "+code)


def graph_matrix():
    count=0;topologies=set()
    for seed in range(48):
        for n in (2,3,4):
            cfg=dict(seed=seed,shrines=n,required=n-1,radius_m=[36,64,92][seed%3])
            g=api.call("adventure.plan",cfg)["plan"]
            assert g==routes24.plan(cfg)
            topologies.add(state.digest(g["nodes"]))
            for blocked in ("seal1","seal2"):
                r=routes24.solve(g,[blocked])
                assert len(r["seals"])==n-1 and blocked not in r["seals"]
                assert r["order"][-5:]==["gate","rune","heart","exit","tower"]
                count+=1
            assert routes24.solve(g,first="seal2")["seals"][0]=="seal2"
            assert len(routes24.solve(g,complete=True)["seals"])==n
            reject(lambda:routes24.solve(g,["gate"]),"route_unreachable")
    reject(lambda:api.call("adventure.plan",dict(seed=-1)),"invalid_params")
    reject(lambda:routes24.plan(dict(shrines=2,required=3)),"invalid_count")
    reject(lambda:routes24.plan(dict(anchors=[dict(id="seal1",xz=[0,0])])),"anchor_conflict")
    assert routes24.plan(dict(brief="Autumn maple tutorial"))["style"]=="autumn"
    assert routes24.plan(dict(brief="Moonlight sailing"))["style"]=="moon"
    assert routes24.plan(dict(anchors=[dict(id="tower",xz=[10,-75])]))["nodes"]["tower"]["xz"]==[10,-75]
    return dict(distinct_layouts=len(topologies),alternates=count,first_choice=144,completionist=144,unreachable=144)


def mutate(tmp,source):
    copy_to=tmp/"editable"
    shutil.copytree(source,copy_to,ignore=shutil.ignore_patterns(".venus","Proof"))
    with workspace.use_project(copy_to):
        d=state.load();gates=d["passages"];old=state.content_hash(d)
        def patch(name,**kw):return api.call("world.patch",dict(base_revision=0,request_id=name,**kw))
        reject(lambda:patch("oneway",passages=gates[:1]),"passage_stranded")
        reject(lambda:patch("far",passages=[dict(gates[0],landing=[200,-16,200]),gates[1]]),"unsafe_landing")
        reject(lambda:patch("buried",passages=[dict(gates[0],landing=[0,-30,0]),gates[1]]),"unsafe_landing")
        reject(lambda:patch("variable",passages=[dict(gates[0],requires=["missing"]),gates[1]]),"invalid_passage")
        reject(lambda:patch("duplicate",passages=gates+gates),"invalid_passage")
        changed=[dict(gates[0],label="Return test"),gates[1]]
        draft=patch("valid",passages=changed,dry_run=True)
        assert state.content_hash(state.load())==old
        args=dict(passages=changed,expected_sha256=draft["content_sha256"])
        result=patch("valid",**args)
        assert patch("valid",**args)["replayed"] and result["revision"]==1
        assert state.load()["passages"]==changed
        api.call("world.revert",dict(base_revision=1,request_id="undo",to_revision=0))
        assert state.content_hash(state.load())==old
        key=dict(moving="port.pier",target="tower.body",moving_socket=1,target_socket=0)
        preview=api.call("model.snap",key)
        assert state.content_hash(state.load())==old and preview["operations"]
        reject(lambda:api.call("model.snap",dict(key,target_socket=200)),"invalid_socket")
        reject(lambda:api.call("model.snap",dict(key,target="exit.ring")),"invalid_socket")
        api.call("scene.apply",dict(base_revision=2,request_id="snap",operations=preview["operations"]))
        aligned=api.call("model.snap",key)
        assert not aligned["operations"],aligned
        reject(lambda:api.call("adventure.create",dict(directory=str(copy_to))),"project_exists")
        return dict(portal_guards=5,preview=True,replay=True,undo=True,socket_error=aligned["delta_m"],overwrite_rejected=True)


def play(doc,out):
    reports={}
    for label,args in [("alternative",dict(blocked=["seal1"])),("completion",dict(complete=True))]:
        result=api.call("adventure.verify",dict(args,output=str(out/label)))
        reports[label]=result
        samples=json.loads(Path(result["trajectory"]).read_bytes())["samples"]
        assert {p["surface_layer"] for p in samples}=={0,-1}
        assert not any(p.get("in_water") for p in samples)
        assert all(p["position_m"][1]<-10 for p in samples if p["surface_layer"]==-1)
    def use(k):return dict(type="traverse",mode="interact",xz=doc["adventure"]["nodes"][k]["xz"],entity=k)
    locked=frames._playtest_custom(doc,dict(actions=[use("gate"),use("tower"),use("gate"),use("seal1"),
        dict(type="wait",seconds=1),use("seal1")],output=str(out/"locked"),
        assertions=[dict(type="game_status",value="playing"),dict(type="var",var="tones",value=1),dict(type="var",var="dawn",value=0)]),strict_moves=True)
    assert not locked["passages"] and locked["surface_layer"]==0 and len(locked["action_results"])==6
    reports["locked"]=dict(status="playing",duplicate_count=1,passages=0)
    # Return early, then re-enter. Local lights and global objectives must agree.
    acts=expedition24.route(doc,{})["actions"]
    idx=next(i for i,a in enumerate(acts) if a.get("entity")=="rune")
    replay=acts[:idx+1]+[use("exit"),use("gate"),dict(type="checkpoint"),dict(type="restore")]+acts[idx+1:]
    # The shortest valid route varies with the seed. Assert every seal's actual state.
    activated = {a["entity"] for a in acts if a.get("entity", "").startswith("seal")}
    assert len(activated) >= doc["adventure"]["required"]
    lights = [dict(type="entity", entity="light."+name, visible=name in activated)
              for name in doc["adventure"]["nodes"] if name.startswith("seal")]
    result=frames._playtest_custom(doc,dict(actions=replay,output=str(out/"return"),
        assertions=[dict(type="game_status",value="won"),*lights]),strict_moves=True)
    assert len(result["passages"])==4
    reports["reentry"]=dict(passages=4,actions=len(replay),won=True)
    return reports


def captures(doc, out):
    results = {}
    for camera, floor in [("view.port", 0), ("view.vault", -1)]:
        shot = frames.capture(dict(camera=camera, width=288, height=162, output=str(out/camera)), doc)
        metadata = json.loads(Path(shot["manifest"]).read_bytes())
        assert metadata["content_sha256"] == state.content_hash(doc)
        assert metadata["camera"]["layer"] == floor
        rows = list(metadata["entities"].values())
        assert any(row["visible_pixels"] > 0 for row in rows)
        assert any(row["id"] == "vault" for row in rows) == (floor == -1)
        for row in rows:
            source = doc["entities"][int(row["source_pointer"].split("/")[-1])]
            assert source["id"] == row["id"]
            assert source.get("layer", 0) == floor or source["kind"] == "player"
        results[camera] = len(rows)
    return results


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("project",type=Path)
    parser.add_argument("out",type=Path)
    args=parser.parse_args()
    source=args.project.resolve();out=args.out.resolve()
    out.mkdir(exist_ok=False,parents=True)
    workspace.select(source)
    doc=state.load()
    original=state.content_hash(doc)
    report={}
    with tempfile.TemporaryDirectory() as tmp:
        for name,run in [("plans",graph_matrix),("editing",lambda:mutate(Path(tmp),source)),("play",lambda:play(doc,out)),("captures",lambda:captures(doc,out))]:
            report[name]=run()
            print("PASS",name,flush=True)
            dump(out/"report.json",report)
    assert state.content_hash(state.load())==original
    report.update(ok=True,world_sha256=original)
    dump(out/"report.json",report)
if __name__=="__main__":main()
