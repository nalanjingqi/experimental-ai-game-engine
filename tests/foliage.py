"""Check deterministic biome edits, replay, stale revision and protection on an isolated copy."""
from pathlib import Path
import argparse, math, tempfile, sys, json, shutil
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine import workspace,state,api

def run(source):
    with tempfile.TemporaryDirectory() as tmp:
        target=Path(tmp)/"world"
        shutil.copytree(source,target)
        workspace.select(target)
        doc=state.load()
        before=state.content_hash(doc)
        opts=dict(center_xz=[-50,47],radius_m=18,count=35,brush="native.grove",spacing_m=2,seed=219)
        def call(**kw):return api.call("world.biome",{**opts,**kw})
        def error(code,**kw):
            res=api.invoke("world.biome",{**opts,**kw})
            assert not res["ok"] and res["error"]["code"]==code,res
        first=call()
        assert first==call() and first["affected"]==35 and state.content_hash(state.load())==before
        points=[[x,z] for x,y,z in first["points"]]
        assert all(math.dist(a,[-56,51])>=4 for a in points)
        assert all(math.dist(a,b)>=2-1e-6 for i,a in enumerate(points) for b in points[i+1:])
        commit=dict(dry_run=False,base_revision=doc["revision"],request_id="brush-1")
        saved=call(**commit)
        replay=call(**commit)
        assert saved["affected"]==35 and replay["receipt"]["replayed"] and replay["points"]==first["points"]
        error("request_id_conflict",**commit,seed=100)
        error("revision_conflict",**dict(commit,request_id="stale-retry"))
        planted=state.load()
        new=[e["id"] for e in planted["entities"] if saved["brush_tag"] in e.get("tags",[])]
        assert len(new)==35
        protected=call(clear=True,protect_ids=[new[0]],base_revision=planted["revision"],dry_run=False,request_id="protect")
        assert protected["affected"]==34 and new[0] in {e["id"] for e in state.load()["entities"]}
        cleared=call(clear=True,base_revision=state.load()["revision"],dry_run=False,request_id="clear")
        assert cleared["affected"]==1
        assert call(clear=True,base_revision=cleared["revision"],dry_run=False,request_id="clear")["receipt"]["replayed"]
        assert state.content_hash(state.load())==before
        return dict(ok=True,preview_points=points,seed=opts["seed"],protected=1,stale_rejected=True,duplicate_rejected=True,
                    replayed=True,base_sha256=before,restored_sha256=state.content_hash(state.load()))
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("world",type=Path);p=a.parse_args()
    print(json.dumps(run(p.world.resolve()),indent=2,ensure_ascii=False))
