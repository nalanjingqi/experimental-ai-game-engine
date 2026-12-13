"""Exercise deterministic planning, liveness, alternate endings, editing and rollback."""
import copy
import json
from pathlib import Path
import shutil
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from engine import api,frames,workspace,state,story_graph25,story25,story_world25


def expect(code,fn):
    try:fn()
    except state.Fault as ex:
        assert ex.info["code"]==code,ex.info
        return ex.info
    raise AssertionError("expected "+code)


def matrix():
    distinct=set();planned=0;routes=0;rejected={}
    for preset,count in (("letters",2),("echoes",3)):
        for seed in range(72):
            cfg=dict(preset=preset,seed=seed,radius_m=[36,64,92][seed%3])
            result=api.call("story.plan",cfg)
            assert api.call("story.plan",cfg)==result
            g=result["plan"];info=result["analysis"]
            assert len(info["endings"])==count
            assert info["reachable_tasks"]==len(g["story"]["steps"])
            distinct.add(state.digest(g["nodes"]))
            planned+=1
            routes+=count
            assert len(story_graph25.analyze(g,["heart"])["endings"])==count-1
            expect("route_unreachable",lambda:story_graph25.analyze(g,["seal1"]))
    original=story_graph25.preset("letters")
    def test(key,code,change):
        spec=copy.deepcopy(original)
        change(spec["steps"])
        result=expect(code,lambda:api.call("story.plan",dict(story=spec)))
        rejected[key]=result
    test("Cycle","story_cycle",lambda rows:rows[0].update(requires=["key"]))
    test("Unknown reference","story_reference",lambda rows:rows[1].update(requires=["missing"]))
    test("Duplicate ID","story_id",lambda rows:rows[1].update(id="letter"))
    test("Invalid site","story_site",lambda rows:rows[0].update(site="gate"))
    test("Double trigger","story_ambiguous",lambda rows:rows[3].update(site="rune"))
    test("Unmet prerequisite","story_unreachable",lambda rows:rows[0].update(site="heart"))
    # Every action and ending is reachable here, but taking the extra action
    # first makes winning impossible. A forward-only checker misses this.
    def trap(rows):
        rows.append(dict(id="discard",site="seal3",title="Drop letter",hint="Return to station",excludes=["key","dawn","rain"]))
        rows[0].update(excludes=["discard"])
        rows[1].update(excludes=["discard"])
    test("Dead end","story_dead_end",trap)
    assert "discard" in rejected["Dead end"]["completed"]
    test("No ending","story_endings",lambda rows:rows.__delitem__(slice(-2,None)))
    test("Empty text","story_text",lambda rows:rows[0].update(hint="     "))
    test("Path characters","story_id",lambda rows:rows[0].update(id="../x"))
    test("Unknown effect","invalid_params",lambda rows:rows[0].update(weather="wind"))
    return dict(plans=planned,layouts=len(distinct),routes=routes,deterministic_replays=planned,
                avoidable=planned,blocked=planned,negative_cases=rejected)


def edits(project,scratch,out):
    folder=scratch/"candidate"
    shutil.copytree(project,folder,ignore=shutil.ignore_patterns("Proof",".venus"))
    with workspace.use_project(folder):
        original=state.content_hash(state.load())
        info=api.call("story.inspect",{})
        spec=info["story"]
        assert len(info["endings"])==2
        assert api.call("story.route",dict(blocked=["heart"]))["id"]=="end_dawn"
        expect("story_ending_unavailable",lambda:api.call("story.route",dict(ending="end_rain",blocked=["heart"])))
        expect("project_exists",lambda:api.call("story.create",dict(directory=str(folder))))
        # Change both prerequisite structure and text. Recompile normal gameplay
        # rules while keeping the author's physical world untouched.
        spec["steps"][1]["requires"]=[]
        spec["steps"][1]["hint"]="Find the reply before entering the gate"
        spec["steps"][0]["requires"]=["key"]
        spec["steps"][0]["hint"]="Take the letter to the central chamber"
        spec["start"]="First get the key from Wind Terrace"
        spec["gate"]=["letter"]
        spec["steps"][-1]["ending"]="Rain trickled from pine needles into the well."
        p=dict(story=spec,base_revision=info["base_revision"],request_id="revise-fixture")
        def request(**kw):return api.call("story.revise",dict(p,**kw))
        expect("preview_required",lambda:request(dry_run=False))
        expect("revision_conflict",lambda:request(base_revision=77))
        preview=request()
        assert preview["dry_run"] and len(preview["proofs"])==2 and state.content_hash(state.load())==original
        assert all(row["order"][:2]==["seal2","seal1"] for row in preview["proofs"])
        expect("preview_mismatch",lambda:request(dry_run=False,expected_sha256="invalid"))
        assert state.content_hash(state.load())==original
        def commit():return request(dry_run=False,expected_sha256=preview["content_sha256"])
        saved=commit()
        assert saved["revision"]==1 and saved["content_sha256"]==state.content_hash(state.load())
        assert commit()["replayed"] and state.load()["revision"]==1
        expect("request_id_conflict",lambda:request(dry_run=False,expected_sha256="wrong"))
        assert api.call("story.inspect",{})["story"]==spec
        assert api.call("story.route",dict(ending="end_rain"))["message"]==spec["steps"][-1]["ending"]
        api.call("scene.revert",dict(base_revision=1,to_revision=0,request_id="rollback"))
        assert state.content_hash(state.load())==original
        doc=state.load()
        doc["gameplay"]["variables"]["custom"]=1
        expect("story_modified",lambda:story25.rewrite(doc,spec))
        # Place a real obstacle over a route, force a failed rehearsal and make
        # sure the writer cannot publish even if the graph alone is solvable.
        x,z=doc["adventure"]["nodes"]["seal1"]["xz"]
        block=dict(op="add_primitive",id="test.obstacle",shape="box",at_xyz=[x,0,z],size_m=[9,14,9])
        api.call("scene.apply",dict(base_revision=2,request_id="obstacle",operations=[block]))
        pre=state.content_hash(state.load())
        failure=expect("story_failed",lambda:request(base_revision=3,request_id="blocked"))
        assert state.content_hash(state.load())==pre
        return dict(preview=True,replay=True,undo=True,sha256=original,version_conflict=True,
                    manual_edit_preserved=True,hash_mismatch_rejected=True,proofs=saved["proofs"],
                    physical_failure=failure["reason"],original_unchanged=True)


def exercise(project,out):
    out.mkdir(exist_ok=False,parents=True)
    report=dict(ok=False)
    def save():
        (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    report["matrix"]=matrix();save()
    print("PASS matrix",flush=True)
    with tempfile.TemporaryDirectory(prefix="v25-tests-") as tmp:
        tmp=Path(tmp)
        target=tmp/"Mountain Letters"
        alt=api.call("story.create",dict(directory=str(target),preset="echoes",seed=17,radius_m=36,style="moon"))
        assert len(alt["proofs"])==3 and not alt["proofs"][2]["passages"]
        assert [round(p["weather"]["rate"],2) for p in alt["proofs"]]==[0,.78,0]
        shutil.copytree(target/"Proof",out/"Three endings")
        report["three"]=[dict(ending=r["ending"],distance_m=r["distance_m"],order=r["order"]) for r in alt["proofs"]]
        save();print("PASS three",flush=True)
        # Author a third story from structured data with independent tasks, no preset route.
        custom=dict(start="Collect two oral histories",gate=["east","west"],steps=[
            dict(id="east",site="seal1",title="Record wind",hint="Record rain at the other station"),
            dict(id="west",site="seal2",title="Record rain",hint="Enter the gate with both recordings"),
            dict(id="archive",site="heart",title="Mountain Memory",hint="Both memories recorded",
                 requires=["east","west"],ending="Wind carried the sound of rain to every home.")])
        target=tmp/"Mountain Memory"
        proof=api.call("story.create",dict(directory=str(target),seed=6,shrines=2,radius_m=42,story=custom))["proofs"][0]
        assert proof["passages"][-1]["to"]==-1 and len(proof["passages"])==1
        shutil.copytree(target/"Proof",out/"Custom Quest")
        report["custom"]=dict(order=proof["order"],distance_m=proof["distance_m"],underground_ending=True)
        save();print("PASS custom",flush=True)
        report["edit"]=edits(project,tmp,out)
        print("PASS revision",flush=True)
    report["ok"]=True;save()


if __name__=="__main__":
    exercise(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
