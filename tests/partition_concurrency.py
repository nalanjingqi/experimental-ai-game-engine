"""Concurrent authoring in independent CLI processes. Reports use temporary projects."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from engine import api, state, workspace, world23
from partitions import fixture, move


def workers(project,requests):
    cmd=[sys.executable,"-B",str(ROOT/"venus"),"--project",str(project),"world.patch","-"]
    children=[subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,cwd=ROOT)
              for _ in requests]
    for child,request in zip(children,requests):
        child.stdin.write(json.dumps(request))
        child.stdin.close()
    reads=0
    while any(child.poll() is None for child in children):
        # A reader may observe either revision, never an inconsistent snapshot.
        store=world23.Store()
        h=store.current()
        data=world23._doc(store,history=True)
        assert state.content_hash(data)==h["content_sha256"]
        assert len(set(e["id"] for e in data["entities"]))==len(data["entities"])==6
        reads+=1
        time.sleep(.002)
    results=[json.loads(p.stdout.read()) for p in children]
    assert reads
    return dict(readers=reads,writers=len(children),committed=sum(
        item["ok"] and not item["result"].get("replayed",False) for item in results),
        replayed=sum(item["ok"] and item["result"].get("replayed",False) for item in results),
        rebased=sum(item["ok"] and item["result"].get("rebased",False) for item in results),
        failures=[item["error"]["code"] for item in results if not item["ok"]])


def run(project):
    def req(i,name):
        return dict(request_id=f"race.{i}",base_revision=0,client_id=f"user.{i}",
                    read_versions={name:0},operations=[move(name,.125)])
    fixture(project)
    with workspace.use_project(project):
        result=workers(project,[req(i,"beacon.0") for i in range(6)])
        assert result["committed"]==1 and result["failures"]==["revision_conflict"]*5,result
        b=api.call("world.query",dict(ids=["beacon.0"]))["items"][0]
        assert b["position_xz_m"]==[-8.875,-4]
        others=workers(project,[req(i+6,name) for i,name in enumerate(
            ("beacon.1","ground.0","ground.1","ground.2","ground.3"))])
        assert others["committed"]==5 and others["rebased"]==5 and not others["failures"],others
        same=dict(request_id="race.12",base_revision=6,operations=[move("beacon.1",-.125)])
        retries=workers(project,[same]*6)
        assert retries["committed"]==1 and retries["replayed"]==5 and not retries["failures"],retries
        s=world23.Store()
        h=s.current()
        state.validate_scene(state.load())
        assert h["revision"]==len(h["history"])==len(h["requests"])==7
        for e in state.load()["entities"]:
            assert s.lookup(e["id"])[0]==world23._owner(e,h["cell_size_m"])
        return dict(ok=True,same_object=result,independent_objects=others,duplicate_request=retries,
                    final_revision=h["revision"],content_sha256=h["content_sha256"],
                    module_sha256=hashlib.sha256((ROOT/"engine/world23.py").read_bytes()).hexdigest())


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    output=parser.parse_args().output
    if output.exists():parser.error("Choose a new file")
    with tempfile.TemporaryDirectory(prefix="venus-concurrent-") as tmp:
        report=run(Path(tmp).resolve()/"world")
        output.write_text(json.dumps(report,indent=2)+"\n")
        print(report)
