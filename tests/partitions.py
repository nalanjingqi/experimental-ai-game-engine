"""T03/T04/T11 checks against new temporary 2.3 worlds. Never edit the user's projects."""
import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from engine import api, frames, state, terrain, workspace, world23


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def expect(code,name,**params):
    reply=api.invoke(name,params)
    assert not reply["ok"] and reply["error"]["code"]==code,(name,reply)
    return reply["error"]


def fixture(path,size=128):
    workspace.create(path,"Four Valleys","blank")
    with workspace.use_project(path):
        doc=state.load()
        tile=doc["entities"].pop()
        for z in (-1,0):
            for x in (-1,0):
                row=copy.deepcopy(tile)
                i=len(doc["entities"])
                row.update(id=f"ground.{i}",name=f"{x},{z}",pick_code=1+i,
                           at=[(x+.5)*size,(z+.5)*size],
                           terrain=dict(size_m=[size,size],resolution=64,base_y_m=0,stamps=[]))
                doc["entities"].append(row)
        for i,(x,z) in enumerate([(-9,-4),(70,5)]):
            doc["entities"].append(dict(id=f"beacon.{i}",name="Beacon {0}".format(f"{i}"),kind="primitive",
                tags=["landmark"],pick_code=0xffffffff-i,at=[x,z],collision={"mode":"none"},
                primitive=dict(shape="box",size_m=[1,3,1]),material={"base_color":"#42A871","roughness":.8}))
        workspace.SOURCE.write_text(json.dumps(doc,ensure_ascii=False))
        assert len(state.load()["entities"])==6
        return world23.enable(size)


def terrain_test():
    before=api.call("world.summary",{})
    stamps=[dict(type="noise",frequency=.011,amplitude_m=.35,seed=1234),
            dict(type="hill",center_xz=[-15,4],radius_m=68,height_m=8),
            dict(type="valley",points_xz=[[-45,-54],[-14,-3],[65,44]],depth_m=4,width_m=21),
            dict(type="flatten_path",points_xz=[[-61,8],[0,0],[63,-5]],width_m=6,blend_m=4,target_y_m=.5)]
    args=dict(request_id="ridge",base_revision=0,world_stamps=stamps)
    preview=api.call("world.patch",{**args,"dry_run":True})
    assert preview["metrics"]["write_bytes"]==0
    changed=api.call("world.patch",dict(args,expected_sha256=preview["content_sha256"]))
    assert changed["revision"]==1 and len(changed["dirty_cells"])==4,changed
    doc=state.load()
    rnd=random.Random(230125)
    points=[]
    for _ in range(256):
        points.extend([(rnd.uniform(-.01,.01),rnd.uniform(-.01,.01)),
                       (rnd.uniform(-120,-10),rnd.uniform(-120,-10)),
                       (rnd.uniform(-60,60),rnd.uniform(-7,7)),
                       (rnd.uniform(-22,22),rnd.uniform(-16,16))])
    max_delta=0
    top=None
    hits={}
    for k in range(0,len(points),64):
        batch=points[k:k+64]
        out=api.call("scene.spatial",dict(mode="ground",points_xz=[list(p) for p in batch]))
        assert out["count"]==len(batch)
        for pt,row in zip(batch,out["samples"]):
            assert row["hit"] and row["entity"].startswith("ground."),(pt,row)
            hits[row["entity"]]=hits.get(row["entity"],0)+1
            y=terrain.scene_ground_y(doc,*pt)
            delta=abs(row["y_m"]-y)
            if delta>max_delta:
                max_delta=delta
                top=dict(point=pt,swift=row["y_m"],python=y)
    assert max_delta<=.01,(max_delta,top)
    seams=[]
    for i in range(1025):
        d=(i-512)/4
        for x,z in ((d,0),(0,d)):
            heights=[]
            for tile in doc["entities"]:
                if tile["kind"]!="blank_ground": continue
                a,b=tile["at"]
                if abs(x-a)<=64 and abs(z-b)<=64:
                    heights.append(terrain.height_at(tile["terrain"],x-a,z-b))
            assert len(heights)>=2,(x,z)
            seams.append(max(heights)-min(heights))
    assert max(seams)<=.01,max(seams)
    undo=api.call("world.revert",dict(request_id="ridge.undo",base_revision=1,to_revision=0))
    assert undo["revision"]==2 and undo["content_sha256"]==before["content_sha256"]==state.content_hash(state.load())
    return dict(points=len(points),swift_colliders=hits,max_delta_m=max_delta,worst=top,
                seam_pairs=len(seams),max_seam_delta_m=max(seams),brush_revision=1,undo_revision=2,
                original_sha256=before["content_sha256"],restored_sha256=undo["content_sha256"])


def move(alias,delta=1):
    return dict(op="translate",space="world",id=alias,delta_m=[delta,0,0])


def collaborative(temp):
    call=api.call
    old=call("world.query",dict(limit=2))
    a,b="beacon.0","beacon.1"
    sample=call("world.query",dict(ids=[a,b],detail="full"))
    identities={row["id"]:row["guid"] for row in sample["items"]}
    r=call("world.patch",dict(base_revision=0,request_id="client.1",client_id="A",operations=[move(a,90)]))
    assert r["dirty_cells"]==["-1,-1","0,-1"] and r["metrics"]["validation"]=="local",r
    expect("cursor_expired","world.query",limit=2,cursor=old["next_cursor"])
    one=call("world.query",dict(guids=[identities[a]]))
    assert one["count"]==1 and one["items"][0]["cell_id"]=="0,-1"
    assert one["items"][0]["appearance_seed"]==0xffffffff
    expect("revision_conflict","world.patch",base_revision=0,request_id="client.2",client_id="B",
           read_versions={a:0},operations=[move(a)])
    r=call("world.patch",dict(base_revision=0,request_id="client.3",client_id="B",read_versions={b:0},operations=[move(b)]))
    assert r["rebased"] and r["revision"]==2
    stamps=[dict(type="hill",center_xz=[0,0],height_m=1,radius_m=12)]
    cells={x["id"]:x["revision"] for x in call("world.summary",{})["cells"]}
    r=call("world.patch",dict(base_revision=2,request_id="client.4",world_stamps=stamps))
    assert len(r["dirty_cells"])==4
    expect("revision_conflict","world.patch",base_revision=2,request_id="client.5",
           cell_versions=cells,world_stamps=stamps)
    # Child from another cell must keep a valid parent, including partial bakes.
    op=dict(op="add_primitive",shape="box",id="attachment",size_m=[1,1,1],at_xyz=[-2,0,0],parent=a)
    r=call("world.patch",dict(base_revision=3,request_id="client.6",operations=[op]))
    assert "0,-1" in call("world.bake",{"cells":["-1,0"]})["dependencies"]
    expect("entity_has_children","world.patch",request_id="client.7",base_revision=4,operations=[dict(op="remove_entity",id=a)])
    lock=dict(ids=[b],client_id="A")
    call("world.lock",dict(lock,action="acquire"))
    expect("world_locked","world.patch",request_id="client.8",base_revision=4,client_id="B",operations=[move(b)])
    expect("world_locked","scene.apply",request_id="legacy.8",base_revision=4,operations=[move(b)])
    expect("world_locked","world.lock",action="release",ids=[b],client_id="B")
    call("world.lock",dict(lock,action="release"))
    pending=dict(base_revision=4,request_id="author",operations=[move(b)])
    draft=call("world.patch",dict(pending,dry_run=True))
    call("world.patch",dict(base_revision=4,request_id="other",operations=[move(b,-2)]))
    expect("revision_conflict","world.patch",expected_sha256=draft["content_sha256"],**pending)
    pack=temp/"exchange.json"
    call("world.exchange",dict(action="export",path=str(pack),patch=dict(pending,base_revision=5)))
    preview=call("world.exchange",dict(action="import",path=str(pack)))
    assert preview["dry_run"] and preview["revision"]==5
    imported=call("world.exchange",dict(action="import",path=str(pack),dry_run=False))
    assert imported["revision"]==6 and imported["content_sha256"]==preview["content_sha256"]
    pack.write_text(pack.read_text().replace("author","intruder"))
    expect("world_corrupt","world.exchange",action="import",path=str(pack))
    # Recreate an old alias, then restore its original GUID from the manifest chain.
    old_guid=identities[b]
    change=dict(request_id="recreate",base_revision=6,operations=[
        dict(op="remove_entity",id=b),dict(op="add_primitive",id=b,shape="box",size_m=[1,1,1],at_xz=[1,1])])
    call("world.patch",change)
    fresh=call("world.query",dict(ids=[b]))["items"][0]
    assert fresh["guid"]!=old_guid
    undo=call("world.revert",dict(request_id="restore",base_revision=7,to_revision=6))
    assert undo["content_sha256"]==imported["content_sha256"]
    assert call("world.query",dict(ids=[b]))["items"][0]["guid"]==old_guid
    original=state.load()
    assert state.content_hash(original)==undo["content_sha256"]
    r=call("scene.apply",dict(base_revision=8,request_id="legacy",operations=[
        dict(op="duplicate_entity",source_id=b,id="copy",offset_delta_m=[1,0,0])]))
    copied=call("world.query",dict(ids=["copy"]))["items"][0]
    assert copied["guid"]!=old_guid and r["content_sha256"]==state.content_hash(state.load())
    workspace.PROJECT["roles"]={"alice":"author","bob":"viewer"}
    try:
        expect("world_readonly","world.patch",request_id="deny",client_id="bob",base_revision=9,operations=[move(b)])
    finally:
        workspace.PROJECT.pop("roles",None)
    return dict(same_field_rejected=True,independent_merged=True,shared_terrain_rejected=True,
                cross_cell_parent_kept=True,locked_target_rejected=True,stale_review_rejected=True,
                cursor_invalidated=True,offline_import_verified=True,tampered_exchange_rejected=True,
                guid_restored=True,duplicate_unique=True,readonly_enforced=True)


def extra_cases(temp):
    from model_history import triangle
    call=api.call
    src=temp/"landmark.glb"
    src.write_bytes(triangle(1))
    a=call("model.import",dict(path=str(src)))
    src.write_bytes(triangle(2))
    b=call("model.import",dict(path=str(src)))
    call("asset.place",dict(request_id="place",base_revision=0,asset=a["asset"],source_id=a["source_id"],
                           id="spire",at_xyz=[-4,0,3]))
    call("world.patch",dict(request_id="lock",base_revision=1,
                           operations=[dict(op="model_lock",id="spire",locked=True)]))
    expect("model_locked","world.patch",request_id="replace",base_revision=2,operations=[
           dict(op="replace_model",id="spire",asset=b["asset"],source_id=b["source_id"] )])
    # Test layer selection and a concrete underground entrance at the same x,z.
    r=call("world.patch",dict(request_id="cave",base_revision=2,layer=-1,
           tiles=[dict(id="cave",cell_id="0,0,-1",entrance_xz=[5,5],base_y_m=-16)],
           operations=[dict(op="add_primitive",id="crystal",at_xz=[5,5],shape="sphere",radius_m=1)]))
    assert r["dirty_cells"]==["0,0,-1"]
    cave=call("world.bake",dict(layer=-1,include_entities=True))
    assert cave["baked_count"]==2 and terrain.scene_ground_y(cave["scene"],5,5)==-16
    assert terrain.scene_ground_y(state.load(),5,5)==0
    assert set(x["id"] for x in call("world.query",dict(layer=-1))["items"])=={"cave","crystal"}
    assert call("world.summary",dict(layer=-1))["cells"][0]["entrances"][0]["xz"]==[5,5]
    assert not cave["blocks"][0]["reused"]
    assert call("world.bake",dict(layer=-1))["blocks"][0]["reused"]
    call("world.patch",dict(request_id="surface",base_revision=3,operations=[move("beacon.1")]))
    assert call("world.bake",dict(layer=-1))["blocks"][0]["reused"]
    call("world.patch",dict(request_id="cave.brush",base_revision=4,layer=-1,world_stamps=[
        dict(type="hill",center_xz=[6,6],radius_m=4,height_m=1)]))
    assert not call("world.bake",dict(layer=-1))["blocks"][0]["reused"]
    assert terrain.scene_ground_y(state.load(),6,6,layer=-1)==-15
    # Swift F5/F6 save schema. Conversion must preserve progress and refuse
    # unresolvable IDs without touching the source or existing output.
    legacy=dict(format="venus.save/1",world="main-Four Valleys-7241",revision=0,
                player=dict(position=[-1,0,0],velocity=[0,0,0]),
                delta={"beacon.1":{"visible":False,"position":[70,0,5]}},
                collected=["beacon.1"],triggers=["beacon.0"],vars={"count":1},fired={"reward":1})
    save=temp/"save.json"
    out=temp/"converted.json"
    save.write_text(json.dumps(legacy))
    old=sha(save)
    check=call("world.checkpoint",dict(path=str(save),output=str(out)))
    data=json.loads(out.read_bytes())
    assert check["compatible"] and check["migrated"] and sha(save)==old and data["vars"]==legacy["vars"]
    guid=call("world.query",dict(ids=["beacon.1"]))["items"][0]["guid"]
    assert data["delta"][guid]==legacy["delta"]["beacon.1"] and data["fired"]==legacy["fired"]
    expect("invalid_destination","world.checkpoint",path=str(save),output=str(out))
    prev=out.with_name(out.name+".previous")
    prev.write_bytes(out.read_bytes())
    out.write_text(json.dumps(dict(data,delta={"deleted":{}})))
    damaged=sha(out)
    err=expect("checkpoint_incompatible","world.checkpoint",path=str(out))
    assert err["alternative"]==str(prev)
    assert call("world.checkpoint",dict(path=str(out),use_previous=True))["compatible"]
    assert damaged==sha(out) and old==sha(save)
    return dict(model_version_lock=True,layer_filter=True,layer_ground_height_m=-15,layer_entrance=True,
                remote_bake_cache_retained=True,local_bake_invalidated=True,save_migration=True,
                fired_counts_retained=True,old_save_sha256=old,stale_counterpart_refused=True,fallback=True)


def crash_request(index):
    return dict(base_revision=index,request_id=f"interrupt.{index}",operations=[
        move("beacon.0",130 if index%2==0 else -130),
        dict(op="script_set",id="recovery",code=f"function onStart() {{ return {index}; }}\n")])


def interrupt(phase,project,index):
    def terminate(step):
        if step==phase:
            os._exit(93)
    world23._stage=terminate
    api.call("world.patch",dict(crash_request(int(index)),project=project))
    raise AssertionError("injection site not reached")


def recovery(count):
    doc=state.load()
    runs=[]
    script=workspace.ROOT/"Scripts/recovery.js"
    for phase in ("cells","index","scripts","head","receipt"):
        old=new=0
        for _ in range(count):
            index=doc["revision"]
            request=crash_request(index)
            before_script=script.read_bytes() if script.exists() else None
            old_hash=state.content_hash(doc)
            next_hash=api.call("world.patch",dict(request,dry_run=True))["content_sha256"]
            proc=subprocess.run([sys.executable,"-B",str(Path(__file__).resolve()),"--interrupt",
                                 phase,str(workspace.MANIFEST),str(index)],cwd=ROOT,timeout=45)
            assert proc.returncode==93,(phase,index,proc.returncode)
            reloaded=state.load()
            after_script=script.read_bytes() if script.exists() else None
            if phase in ("head","receipt"):
                assert reloaded["revision"]==index+1 and state.content_hash(reloaded)==next_hash
                assert after_script==request["operations"][1]["code"].encode()
                new+=1
            else:
                assert reloaded["revision"]==index and state.content_hash(reloaded)==old_hash
                assert after_script==before_script
                old+=1
            assert not state._journal().exists()
            result=api.call("world.patch",request)
            assert result["revision"]==index+1 and result["content_sha256"]==next_hash
            assert api.call("world.patch",request)["replayed"]
            doc=state.load()
            assert len(doc["entities"])==6 and doc["revision"]==index+1 and state.content_hash(doc)==next_hash
            assert len({e["guid"] for e in doc["entities"]})==6
            row=api.call("world.query",dict(ids=["beacon.0"]))
            assert row["count"]==1 and row["items"][0]["cell_id"]==("0,-1" if index%2==0 else "-1,-1")
        runs.append(dict(phase=phase,old=old,new=new,completed=old+new))
    script.write_text("// external edit\n")
    expect("script_modified","world.patch",**crash_request(doc["revision"]))
    assert script.read_text()=="// external edit\n" and state.load()["revision"]==doc["revision"]
    return dict(runs=runs,interruptions=5*count,exit_code=93,retries_idempotent=True,
                external_edit_kept=True,revision=doc["revision"],guid_count=6)


def migration(base):
    old=base/"legacy"
    workspace.create(old,"Legacy Project","station")
    with workspace.use_project(old):
        before=state.load()
        hashes=[sha(workspace.MANIFEST),sha(workspace.SOURCE)]
        first=api.call("world.summary",{})
        assert not first["partitioned"] and not (old/"World").exists()
        for size in (64,128,256):
            target=base/f"new-{size}"
            result=api.call("world.migrate",dict(directory=str(target),cell_size_m=size))
            with workspace.use_project(target):
                data=state.load()
                assert [e["id"] for e in data["entities"]]==[e["id"] for e in before["entities"]]
                assert [e["appearance_seed"] for e in data["entities"]]==[e["pick_code"] for e in before["entities"]]
                assert result["content_sha256"]==state.content_hash(data)
                assert len({e["guid"] for e in data["entities"]})==len(before["entities"])
                h=world23.Store().current()
                sha256=h["cells"][next(iter(h["cells"]))]["sha256"]
                (target/"World/objects"/(sha256+".json")).write_bytes(b"{}")
                expect("world_corrupt","world.query",limit=1024)
        assert hashes==[sha(workspace.MANIFEST),sha(workspace.SOURCE)]
    return dict(legacy_entities=len(before["entities"]),sizes=[64,128,256],legacy_hashes=hashes,
                old_project_unchanged=True,appearance_seeds_preserved=True,corruption_rejected=True)


def main(output,repeat,skip_native=False):
    report=dict(world23_sha256=sha(ROOT/"engine/world23.py"),native_sha256=sha(frames.native_binary()))
    def add(key,value):
        print(key,value,flush=True)
        report[key]=value
        output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    with tempfile.TemporaryDirectory(prefix="venus-regression-") as tmp:
        temp=Path(tmp).resolve()
        os.environ.update(TMPDIR=str(temp),VENUS_SETTINGS_DIR=str(temp/"settings"),VENUS_WORKER_IDLE_S="30")
        add("migration",migration(temp))
        for key in ("collaboration","models_and_saves","terrain","recovery"):
            if key=="terrain" and skip_native: continue
            project=temp/key
            fixture(project)
            with workspace.use_project(project):
                if key=="collaboration":
                    add(key,collaborative(temp))
                elif key=="models_and_saves":
                    add(key,extra_cases(temp))
                elif key=="terrain":
                    try:
                        add(key,terrain_test())
                    finally:
                        from engine import worker
                        worker.stop_all()
                else:
                    add(key,recovery(repeat))


if __name__=="__main__":
    if len(sys.argv)==5 and sys.argv[1]=="--interrupt":
        interrupt(*sys.argv[2:])
    else:
        parser=argparse.ArgumentParser(description=__doc__)
        parser.add_argument("output",type=Path)
        parser.add_argument("--repeat",type=int,default=10)
        parser.add_argument("--skip-native",action="store_true")
        args=parser.parse_args()
        if args.output.exists() or args.repeat<1:
            parser.error("Use a new file and positive repeat count")
        main(**vars(args))
