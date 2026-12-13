"""Atlas graph, publish, transactional editing and compatibility regressions."""
import copy
import json
from pathlib import Path
import shutil
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from engine import api,atlas30,frames,state,workspace


def expect(code,fn):
    try:fn()
    except state.Fault as exc:
        assert exc.info["code"]==code,exc.info
        return code
    raise AssertionError("expected "+code)


def matrix():
    plans=[];rejected={}
    for count in range(2,7):
        for structure in ("hub","chain"):
            for seed in (0,300,2026,2147483647):
                args=dict(seed=seed,compose=dict(count=count,structure=structure,target_m=175*count))
                result=api.call("atlas.plan",args)
                graph=result["plan"];ranking=result["search"]
                spec=graph["atlas"]
                assert len(ranking["ranked"])==10
                assert abs(ranking["ranked"][0]["distance_m"]-175*count)==min(
                    abs(v["distance_m"]-175*count) for v in ranking["ranked"])
                assert len(spec["regions"])==count and len(spec["links"])==count-1
                assert api.call("atlas.plan",dict(seed=seed,atlas=spec))["plan"]==graph
                assert len(result["analysis"]["endings"])==(1 if count==2 else 2)
                plans.append(dict(count=count,structure=structure,seed=seed,states=result["analysis"]["states"],
                                  best=ranking["ranked"][0],hash=state.digest(graph)))
    a=api.call("atlas.plan",{})
    assert api.call("atlas.plan",{})==a
    original=a["plan"]["atlas"]
    assert len(a["analysis"]["endings"])==3
    def invalid(k,code,modify):
        data=copy.deepcopy(original);modify(data)
        rejected[k]=expect(code,lambda:api.call("atlas.plan",dict(atlas=data)))
    invalid("collision","atlas_spacing",lambda d:d["sites"][1].update(xz=[0,46]))
    invalid("bounds","atlas_bounds",lambda d:d["sites"][1].update(xz=[0,-106]))
    invalid("wrong_type","invalid_params",lambda d:d["regions"][0].update(id=True))
    invalid("cycle","story_cycle",lambda d:d["story"]["steps"][0].update(requires=["sun"]))
    invalid("alias","atlas_id",lambda d:d["sites"][1].update(id="port"))
    invalid("cross_road","atlas_link",lambda d:d["roads"][0].update(b="ferry"))
    invalid("duplicate_link","atlas_gate",lambda d:d["links"][0].update(b="pass"))
    invalid("ghost","atlas_link",lambda d:d["roads"][-1].update(a="bend.1.0"))
    invalid("closed","story_unreachable",lambda d:d["links"][0].update(requires=["sun"]))
    invalid("stranded","story_dead_end",lambda d:(d["links"][0].update(return_requires=["moon"]),d["story"]["steps"][3].update(excludes=[])))
    invalid("ambiguous","story_ambiguous",lambda d:d["story"]["steps"][2].update(site="ember"))
    invalid("unused_gate","atlas_gate",lambda d:d["links"].pop())
    invalid("gate_task","story_site",lambda d:d["story"]["steps"][0].update(site="east"))
    invalid("unknown","atlas_gate",lambda d:d["links"][0].update(requires=["x"]))
    invalid("isolated","atlas_unreachable",lambda d:d["sites"].append(dict(id="island",name="Peak",xz=[94,93],layer=2,kind="camp")))
    assert len(set(r["hash"] for r in plans))>=36
    return dict(plans=plans,candidates=10*len(plans),rejections=rejected)


def transactions(source,tmp):
    target=tmp/"Map"
    shutil.copytree(source,target,ignore=shutil.ignore_patterns("Proof",".venus"))
    with workspace.use_project(target):
        doc=state.load();current=state.content_hash(doc)
        info=api.call("atlas.inspect",{})
        expect("project_exists",lambda:api.call("atlas.create",dict(directory=str(target))))
        expect("story_ending_unavailable",lambda:api.call("atlas.route",dict(ending="dusk",blocked=["west"])))
        expect("route_unreachable",lambda:api.call("atlas.route",dict(blocked=["chart"])))
        assert api.call("atlas.route",dict(blocked=["west"]))["id"]=="spring"
        story=copy.deepcopy(info["atlas"]["story"])
        story["steps"][-1]["ending"]="Echoes lit the river."
        links=copy.deepcopy(info["atlas"]["links"])
        links[0]["return_requires"]=["sun"]
        changes=dict(moves=[dict(id="east",xz=[40,8]),dict(id="frost",xz=[-16,-43])],
                     curves=[dict(index=0,via=[[-6,29]])],story=story,links=links)
        p=dict(base_revision=0,request_id="move-roads",atlas_changes=changes)
        def revise(**kw):return api.call("atlas.revise",dict(p,**kw))
        expect("preview_required",lambda:revise(dry_run=False))
        expect("atlas_curve",lambda:revise(atlas_changes=dict(curves=[dict(index=47,via=[])])))
        expect("no_change",lambda:revise(atlas_changes={}))
        expect("revision_conflict",lambda:revise(base_revision=1))
        preview=revise()
        assert preview["dry_run"] and len(preview["proofs"])==3 and state.content_hash(state.load())==current
        expect("preview_mismatch",lambda:revise(dry_run=False,expected_sha256="stale"))
        assert state.content_hash(state.load())==current
        def commit():return revise(dry_run=False,expected_sha256=preview["content_sha256"])
        receipt=commit()
        assert receipt["revision"]==1 and commit()["replayed"] and state.load()["revision"]==1
        expect("request_id_conflict",lambda:revise(dry_run=False,expected_sha256="other"))
        modified=state.load()
        def rows(d):return {e["id"]:e for e in d["entities"]}
        before,after=map(rows,(doc,modified))
        assert before.keys()==after.keys()
        assert all(after[k]["guid"]==before[k]["guid"] for k in before)
        assert after["land.1"]==before["land.1"] and after["road.0"]["path"]["points_xz"][1]==[-6,29]
        assert after["east"]["at"]==after["east.altar"]["at"]==[40,8]
        assert after["frost"]["at"]==[-16,-43] and after["frost.watch"]["at"]==[-16,-49]
        assert next(p for p in modified["passages"] if p["entity"]=="pass")["landing"]==[40,.1,10.8]
        assert api.call("atlas.route",dict(ending="confluence"))["message"]==story["steps"][-1]["ending"]
        assert modified["adventure"]["story_key"]!=doc["adventure"]["story_key"]
        assert next(a for a in modified["soundscapes"] if a["anchor"]=="east")["xz"]==[40,8]
        api.call("scene.revert",dict(base_revision=1,to_revision=0,request_id="rollback"))
        assert state.content_hash(state.load())==current
        damaged=state.load()
        rows(damaged)["west"]["at"]=[1,2]
        expect("stale_node",lambda:atlas30.live(damaged))
        # A wall beside the shrine is climbable. Enclosing the interaction
        # itself makes it unreachable even when the route graph is unchanged.
        climb=state.load()
        wall=dict(op="add_primitive",id="wall.probe",shape="box",at_xyz=[0,0,24],size_m=[37,10,6])
        state.apply_changes(climb,[wall])
        trial=frames._playtest_custom(climb,dict(actions=[dict(type="traverse",mode="interact",entity="chart",
             xz=climb["adventure"]["nodes"]["chart"]["xz"],max_ticks=1400,tolerance_m=.8)],headless=True,
             output=str(tmp/"climb")),strict_moves=True)
        peak=trial["action_results"][0]["peak_y"]
        assert peak>=10 and trial["action_results"][0]["interaction"]=="chart"
        obstacle=dict(wall,at_xyz=[1,0,12],size_m=[7,14,7])
        api.call("scene.apply",dict(base_revision=2,request_id="obstacle",operations=[obstacle]))
        sha=state.content_hash(state.load())
        expect("story_failed",lambda:revise(base_revision=3,request_id="collision",atlas_changes=dict(story=story)))
        assert sha==state.content_hash(state.load())
        return dict(preview=True,changed_cells=len(receipt["dirty_cells"]),replayed=True,rollback=True,
            climb_peak_m=peak,guids=len(after),original_sha256=current,hash_mismatch_rejected=True,collision_rejected=True,
            revision_conflict=True,proofs=receipt["proofs"])


def main(original,out):
    out.mkdir(exist_ok=False,parents=True)
    report={"ok":False}
    def record(name,value):
        report[name]=value
        (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print("PASS",name,flush=True)
    record("matrix",matrix())
    with tempfile.TemporaryDirectory(prefix="venus-regions-") as tmp:
        record("editing",transactions(original,Path(tmp)))
        for n,mode in [(6,"chain"),(4,"hub")]:
            destination=Path(tmp)/mode
            args=dict(count=n,structure=mode,target_m=1100 if n==6 else 820)
            r=api.call("atlas.create",dict(directory=str(destination),compose=args))
            assert r["verified"] and len(r["proofs"])==2 and len(r["proofs"][-1]["passages"])==2*(n-1)
            shutil.copytree(destination/"Proof",out/mode)
            record(mode,dict(entities=r["entities"],states=r["states"],cells=r["cells"],routes=[
                dict(meters=row["distance_m"],ending=row["ending"],passages=len(row["passages"])) for row in r["proofs"]]))
    record("ok",True)


if __name__=="__main__":
    main(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
