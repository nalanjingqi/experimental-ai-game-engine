#!/usr/bin/env python3
"""T10. Build real Blender modules, place 100 instances, reimport and verify rollback."""
import argparse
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
from engine import api, state, world23, workspace, frames, models, worker


def check_error(code,method,**params):
    reply=api.invoke(method,params)
    assert not reply["ok"] and reply["error"]["code"]==code,(method,reply)
    return reply["error"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def create_kits(base):
    project=base/"authoring"
    workspace.create(project,"Three Workshops","sandbox")
    with workspace.use_project(project):
        world23.enable()
        status=api.call("blender.status",{})
        assert status["available"],status
        kits={}
        for kind in ("bridge","tower","boat"):
            result=api.call("model.module",dict(kind=kind,style="lagoon",length_m=10,lod=True))
            meta=result["module"]
            assert meta["unit"]=="m" and meta["up"]=="Y"
            l0,l1=result["lod0"],result["lod1"]
            for row in (l0,l1):
                assert row["stats"]["materials"]>=2 and row["stats"]["triangles"]>0
                assert digest(Path(row["blend"]))==row["source_sha256"]
                assert digest(Path(row["glb"]))==row["asset"][6:]
                lo,hi=row["stats"]["bounds"]
                for plug in meta["sockets_m"]:
                    assert all(a-.12<=b<=c+.12 for a,b,c in zip(lo,plug,hi)),(kind,lo,plug,hi)
            assert l0["stats"]["triangles"]>l1["stats"]["triangles"]
            x,y,z=l0["stats"]["size_m"]
            if kind=="bridge":
                assert 9.98<=z<=10.02 and 4<=x<=4.5 and 1<y<2
                assert meta["sockets_m"]==[[0,0,-5],[0,0,5]]
            if kind=="tower": assert 24<y<28 and x<10 and z<10
            if kind=="boat": assert y>9 and 9<=z<=11 and x<7
            print(kind,l0["stats"],l1["stats"],flush=True)
            kits[kind]=result
        (base/"kits.json").write_text(json.dumps(kits,ensure_ascii=False))
    return kits


def install(kits):
    steps=[]
    def place(kind,eid,at,locked=False,lod="lod0"):
        row=kits[kind][lod]
        steps.append(dict(op="asset.place",id=eid,asset=row["asset"],source_id=row["source_id"],
                          version=row["version"],collision="trimesh",locked=locked,at_xyz=at))
    for i in range(100):
        x=(i%10-5)*32
        z=(i//10-5)*32
        if i==55: z=16
        place("bridge",f"deck.{i:03d}",[x,0,z],i<10)
    for kind,z in (("tower",-12),("boat",-30)):
        place(kind,kind,[0,0,z])
        place(kind,kind+".far",[128,0,z],lod="lod1")
    place("bridge","bridge.far",[128,0,16],lod="lod1")
    rev=0
    for start in range(0,len(steps),25):
        req=dict(base_revision=rev,request_id=f"place.{start}",steps=steps[start:start+25])
        result=api.call("scene.transaction",req)
        assert len(result["changes"])==len(req["steps"])
        rev=result["revision"]
    return rev


def edit_blend(source):
    # Only touch this test's generated .blend. Scale all evaluated parts on
    # Blender X; the length between sockets on Venus Z must stay unchanged.
    exe=api.call("blender.status",{})["executable"]
    expr="""
import bpy
bpy.context.preferences.filepaths.save_version=0
for obj in bpy.context.scene.objects:
    if obj.type != 'MESH':
        continue
    obj.location.x *= 1.15
    obj.scale.x *= 1.15
bpy.ops.wm.save_as_mainfile(filepath=bpy.data.filepath)
"""
    cmd=[exe,"--background","--factory-startup","--offline-mode","--disable-autoexec",
         "--python-exit-code","5",str(source),"--python-expr",expr]
    proc=subprocess.run(cmd,timeout=75,capture_output=True,text=True)
    assert proc.returncode==0,(proc.stdout+proc.stderr)[-2000:]


def spatial(ids):
    rows=api.call("scene.spatial",dict(mode="bounds",include_ground=False,ids=ids))["items"]
    records={e["id"]:e for e in rows}
    assert set(records)==set(ids),records.keys()
    for row in rows:
        assert row["has_collider"] and row["has_bounds"],row
    return {k:v["size_m"] for k,v in records.items()}


def verify_published(app,base):
    # Execute the shipped runtime and shipped snapshot with no authoring path
    # in the environment. Check the player actually moves on the published map.
    home=app/"Contents/Resources/Engine"
    binary=app/"Contents/MacOS/VenusEngine"
    stage=base/"playtest"
    stage.mkdir()
    env={k:v for k,v in os.environ.items() if not k.startswith("VENUS_")}
    env.update(VENUS_ENGINE_HOME=str(home),VENUS_PROJECT=str(home/"Venus.venus"),
               VENUS_LIBRARY=str(home/"ArtLibrary"),VENUS_SCENE=str(home/"Station/station.json"))
    opts=dict(actions=[dict(type="wait",seconds=.3),
                       dict(type="move_to",target_xz=[3,5],tolerance_m=.32,timeout_s=5)],
              assertions=[dict(type="player_near",target_xz=[3,5],within_m=.5)],width=320,height=200)
    args=[str(binary),"--playtest-custom",env["VENUS_SCENE"],str(stage),json.dumps(opts),"--headless"]
    proc=subprocess.run(args,cwd=home,env=env,capture_output=True,text=True,timeout=120)
    out=proc.stdout+"\n"+proc.stderr
    marker="VENUS_CUSTOM_PLAYTEST "
    result=next((json.loads(row[len(marker):]) for row in out.splitlines() if row.startswith(marker)),None)
    assert proc.returncode==0 and result and result["ok"],out[-1800:]
    assert result["action_results"][-1]["ok"],result
    assert not list(home.rglob("*.blend"))
    assert not (home/"Models/Sources").exists()
    subprocess.run(["codesign","--verify","--deep","--strict",str(app)],check=True)
    trajectory=json.loads((stage/"trajectory.json").read_bytes())["samples"]
    return dict(headless_ok=True,signature="ad-hoc",checks=result["assertions"],ticks=result["ticks"],
                first_position_m=trajectory[0]["position_m"],last_position_m=trajectory[-1]["position_m"],
                binary_sha256=digest(binary),snapshot_sha256=digest(Path(env["VENUS_SCENE"])),
                runtime_glbs=len(list((home/"Models").glob("*.glb"))),blend_in_bundle=False)


def run(root,kits,archive):
    project=root/"authoring"
    with workspace.use_project(project):
        base_rev=install(kits)
        initial=state.load()
        base_hash=state.content_hash(initial)
        ids=["deck.000","deck.055","bridge.far","tower","tower.far","boat","boat.far"]
        before=spatial(ids)
        print("bounds before",before,flush=True)
        source=Path(kits["bridge"]["lod0"]["blend"])
        sid=kits["bridge"]["lod0"]["source_id"]
        old_asset=kits["bridge"]["lod0"]["asset"]
        old_blob=models.model_path(old_asset)
        old_glb=digest(old_blob)
        before_blend=digest(source)
        batch=dict(source_ids=[sid])
        clean=api.call("model.batch",batch)
        assert not clean["sources"][0]["update"]
        edit_blend(source)
        edited=digest(source)
        assert edited!=before_blend and digest(old_blob)==old_glb
        check_error("source_preview_required","model.batch",**batch,dry_run=False,request_id="stale",
                    base_revision=base_rev,preview_sha256=clean["preview_sha256"])
        preview=api.call("model.batch",batch)
        planned=preview["sources"][0]
        assert planned["changed"] and len(planned["update"])==90 and len(planned["locked"])==10
        assert len(planned["cells"])>=4
        assert state.content_hash(state.load())==base_hash
        request={**batch,"dry_run":False,"request_id":"deck.v2","base_revision":base_rev,"preview_sha256":preview["preview_sha256"]}
        commit=api.call("model.batch",request)["receipt"]
        assert commit["revision"]==base_rev+1 and sorted(d["id"] for d in commit["changes"])==sorted(planned["update"])
        replay=api.call("model.batch",request)["receipt"]
        assert replay["replayed"] and replay["revision"]==commit["revision"]
        doc=state.load()
        updated_hash=state.content_hash(doc)
        assert updated_hash==commit["content_sha256"]
        entities={e["id"]:e for e in doc["entities"]}
        updated_asset=entities["deck.055"]["asset"]["id"]
        assert updated_asset!=old_asset
        for e in initial["entities"]:
            after=entities[e["id"]]
            if e["id"] not in planned["update"]:
                assert after==e,e
            else:
                assert {**after,"asset":e["asset"]}==e and not e["asset"]["locked"]
                assert after["asset"]["id"]==updated_asset and after["asset"]["version"]==2
        assert not api.call("model.batch",batch)["sources"][0]["update"]
        after=spatial(ids)
        print("bounds after",after,flush=True)
        for key in ids:
            if key=="deck.055":
                assert abs(after[key][0]/before[key][0]-1.15)<.0001 and abs(after[key][2]-10)<.001
            else: assert before[key]==after[key],key
        check_error("model_source_mismatch","world.patch",base_revision=base_rev+1,request_id="wrong.version",
                    operations=[dict(op="replace_model",id="deck.055",asset=old_asset,source_id=sid,version=2)])
        check_error("model_locked","world.patch",base_revision=base_rev+1,request_id="locked.instance",
                    operations=[dict(op="replace_model",id="deck.000",asset=updated_asset,source_id=sid,version=2)])
        # Preserve external Blender edits. Reject bad source data and keep both
        # historical runtime GLBs intact even when the authoring tree is gone.
        saved=source.with_suffix(".held")
        source.rename(saved)
        check_error("model_source_missing","model.batch",**batch)
        source.write_bytes(b"invalid Blender test fixture")
        check_error("model_source_invalid","model.batch",**batch)
        assert digest(saved)==edited and digest(old_blob)==old_glb and state.content_hash(state.load())==updated_hash
        source.unlink()
        assert api.call("model.batch",request)["receipt"]["replayed"]
        game=root/"T10.app"
        package=api.call("build.export",dict(output=str(game)))
        assert package["source_sha256"]==updated_hash
        assert old_asset[6:]+".glb" in {Path(x).name for x in package["included_dependencies"]}
        assert updated_asset[6:]+".glb" in {Path(x).name for x in package["included_dependencies"]}
        relative=saved.relative_to(project)
    moved=root/"moved"
    project.rename(moved)
    with workspace.use_project(moved):
        assert spatial(ids)==after and state.content_hash(state.load())==updated_hash
        published=verify_published(game,root)
        revert=api.call("world.revert",dict(request_id="restore",base_revision=base_rev+1,to_revision=base_rev))
        assert revert["content_sha256"]==base_hash and spatial(ids)==before
        assert digest(moved/relative)==edited
        assert digest(models.model_path(old_asset))==old_glb and digest(models.model_path(updated_asset))==updated_asset[6:]
        assert state.load()["entities"]==initial["entities"]
    report=dict(ok=True,blender=kits["bridge"]["lod0"]["stats"]["blender"],
                modules={k:dict(metadata=v["module"],lod0=v["lod0"]["stats"],lod1=v["lod1"]["stats"],
                         asset0=v["lod0"]["asset"],asset1=v["lod1"]["asset"]) for k,v in kits.items()},
                instances=100,locked=10,updated=90,source_sha256_before=before_blend,source_sha256_after=edited,
                before_revision=base_rev,after_revision=base_rev+1,undo_revision=base_rev+2,
                before_bounds=before,after_bounds=after,revision_hash=updated_hash,initial_hash=base_hash,
                rollback_hash=revert["content_sha256"],affected_cells=planned["cells"],old_asset=old_asset,new_asset=updated_asset,
                preview_sha256=preview["preview_sha256"],stale_preview_refused=True,retry_idempotent=True,
                wrong_version_refused=True,locked_instance_refused=True,missing_source_refused=True,
                corrupt_source_refused=True,moved_project_reloaded=True,historical_glbs_intact=True,
                external_blend_edit_preserved=True,published=published)
    archive.mkdir(exist_ok=True,parents=True)
    (archive/"T10.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    (archive/"preview.json").write_text(json.dumps(preview,ensure_ascii=False,indent=2)+"\n")
    (archive/"receipt.json").write_text(json.dumps(commit,ensure_ascii=False,indent=2)+"\n")
    shutil.copy2(root/"playtest/trajectory.json",archive/"trajectory.json")
    print("T10 OK",updated_hash,published,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    if (args.output/"T10.json").exists():
        parser.error("Provide a new report directory")
    with tempfile.TemporaryDirectory(prefix="venus-t10-") as tmp:
        base=Path(tmp).resolve()
        os.environ.update(TMPDIR=str(base),VENUS_SETTINGS_DIR=str(base/"settings"),VENUS_WORKER_IDLE_S="30")
        try:
            run(base,create_kits(base),args.output.resolve())
        finally:
            worker.stop_all()
