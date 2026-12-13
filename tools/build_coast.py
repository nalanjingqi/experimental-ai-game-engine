#!/usr/bin/env python3
"""Build the reversible Sea Gate extension in an independent copy of the 2.1 observatory."""
import argparse
import copy
import json
import math
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from engine import api, state, workspace

GATE = [10.7,13.5]
VISTA = [18,13.5]
ROAD = [[0,11.3],[2,11.5],[4,12.3],[6,13.2],[8,13.5],GATE,[14,13.5],VISTA]
CAMERAS = [
    ("camera.fork","Fork · Tide Gate",[2.4,4.45,12.48],[11.6,4.44,13.6],48),
    ("camera.tide","Coast · Look Back",[23.5,7.65,17.45],[9.5,3.37,12.5],49),
    ("camera.island","East Cape · Panorama",[20,16,26],[7,2.9,7],47),
]


def paint(color, glow=0, metal=0):
    return dict(base_color=color,roughness=.48,metallic=metal,emission_color=color,emission_energy=glow)


CHALK=paint("#EEE4C3")
SHADE=paint("#C0B190")
DARK=paint("#285264")
TEAL=paint("#197976")
GOLD=paint("#E0AB48",.1,.32)
STAR=paint("#80F5ED",2.5)
IVORY=paint("#FFF0AB",1.7)


def gate_recipe():
    parts=[]
    def add(name,shape,at,mat,**opts):
        parts.append(dict(id=name,shape=shape,at_xyz=at,material=mat,**opts))
    for sign,label in [(-1,"left"),(1,"right")]:
        x=1.72*sign
        add(label+".foot","box",[x,.18,0],DARK,size_m=[1.0,.36,1.09],bevel_m=.05)
        add(label+".plinth","box",[x,.415,0],GOLD,size_m=[.89,.11,.96],bevel_m=.025)
        add(label+".stone","lathe",[x,0,0],CHALK,profile_m=[
            [.44,.47],[.44,.6],[.34,.75],[.3,1.0],[.27,1.93],[.37,2.12],[.37,2.22]],
            segments=12,bevel_m=.012)
        for j,(y,r,h,color) in enumerate([(.76,.372,.12,TEAL),(.85,.36,.05,GOLD),
                (2.05,.365,.105,TEAL),(2.145,.4,.06,GOLD),(2.255,.435,.145,DARK)]):
            add(f"{label}.collar{j}","cylinder",[x,y,0],color,radius_m=r,height_m=h,segments=12,bevel_m=.01)
        add(label+".cap","box",[x,2.395,0],CHALK,size_m=[.96,.16,1],bevel_m=.03)
        add(label+".line","box",[x,2.51,0],GOLD,size_m=[1.03,.07,1.06],bevel_m=.014)
        for side in (-1,1):
            add(f"{label}.lozenge{side}","box",[x,1.43,.32*side],TEAL,size_m=[.3,.3,.08],
                rotation_deg=[0,0,45],bevel_m=.015)
            add(f"{label}.pearl{side}","box",[x,1.43,.37*side],STAR,size_m=[.155,.155,.045],rotation_deg=[0,0,45])
        add(label+".fin","cone",[sign*2.115,2.835,0],TEAL,radius_m=.185,segments=8,height_m=.69)
        add(label+".tip","sphere",[sign*2.115,3.18,0],IVORY,radius_m=.065,segments=8)
    for j,(inside,outside,depth,material) in enumerate([
            (1.33,2.10,.68,CHALK),(1.26,1.385,.8,DARK),(1.23,1.27,.84,GOLD),
            (1.45,1.48,.72,GOLD),(1.85,1.975,.74,TEAL),(1.97,2.04,.8,GOLD),
            (2.035,2.15,.92,DARK),(2.145,2.19,.99,GOLD)]):
        add(f"arch{j}","arch",[0,2.535,0],material,segments=44,inner_radius_m=inside,radius_m=outside,depth_m=depth)
    for j in range(1,16):
        a=math.pi*j/16
        x,y=1.66*math.cos(a),2.535+1.66*math.sin(a)
        if j==8:
            continue
        add(f"joint{j}","box",[x,y,0],SHADE,size_m=[.36,.028,.715],rotation_deg=[0,0,j*11.25])
    for j in range(8):
        a=math.pi*(j+.5)/8
        x,y=1.66*math.cos(a),2.535+1.66*math.sin(a)
        for side in (-1,1):
            add(f"gem{j}.{side}","box",[x,y,.37*side],GOLD if j%3 else TEAL,
                size_m=[.13,.13,.082],rotation_deg=[0,0,j*22.5+56.25])
    add("key","box",[0,4.125,0],TEAL,size_m=[.52,.52,.94],rotation_deg=[0,0,45],bevel_m=.03)
    for side in (-1,1):
        add(f"key.gem{side}","box",[0,4.125,.49*side],STAR,size_m=[.257,.257,.066],rotation_deg=[0,0,45])
    add("rope","cylinder",[0,3.626,0],GOLD,radius_m=.02,height_m=.345,segments=8)
    add("bell","lathe",[0,0,0],GOLD,profile_m=[[.18,3.255],[.19,3.29],[.115,3.35],[.102,3.46],[.02,3.53]],segments=16)
    add("heart","sphere",[0,3.21,0],IVORY,radius_m=.082,segments=12)
    add("ring","torus",[0,5.12,0],GOLD,radius_m=.46,tube_m=.049,segments=32,rotation_deg=[90,0,0])
    add("ring.inner","torus",[0,5.12,0],DARK,radius_m=.37,tube_m=.027,segments=24,rotation_deg=[90,0,0])
    for i in range(4):
        a=math.pi*i/2
        add(f"ray{i}","cone",[.35*math.cos(a),5.12+.35*math.sin(a),0],GOLD,
            rotation_deg=[0,0,-90+90*i],height_m=.65,radius_m=.11,segments=4)
    add("lodestar","box",[0,5.12,0],STAR,size_m=[.235,.235,.235],rotation_deg=[20,26,45])
    return dict(name="Tide Arch",parts=parts,origin="Venus 3.0 · Coastal Road / tools/build_coast.py")


def compass_recipe():
    parts=[dict(id="disk",shape="cylinder",radius_m=2.3,height_m=.12,segments=56,at_xyz=[0,.06,0],material=CHALK,bevel_m=.018)]
    for i,(r,mat) in enumerate([(2.15,GOLD),(2.02,DARK),(1.26,GOLD),(.48,TEAL)]):
        parts.append(dict(id=f"ring{i}",shape="torus",at_xyz=[0,.118,0],radius_m=r,tube_m=.033,
                          segments=36,material=mat))
    for i in range(16):
        a=i*math.pi/8
        parts.append(dict(id=f"mark{i}",shape="box",at_xyz=[1.83*math.cos(a),.125,1.83*math.sin(a)],
                          size_m=[.23,.02,.057],rotation_deg=[0,-22.5*i,0],material=GOLD if i%2 else TEAL))
    for i in range(8):
        a=i*math.pi/4
        parts.append(dict(id=f"wind{i}",shape="cone",radius_m=.19,segments=4,height_m=1.12 if i%2==0 else .78,
                          at_xyz=[.81*math.cos(a),.135,.81*math.sin(a)],material=TEAL if i%2 else GOLD,
                          rotation_deg=[0,-45*i,-90],smooth=False))
    parts.append(dict(id="jewel",shape="cylinder",radius_m=.265,height_m=.055,at_xyz=[0,.14,0],
                      material=STAR,segments=8))
    return dict(name="Tidal Compass",parts=parts,origin="Venus 3.0 · Cape Lookout")


def source_params(rec):
    return {key:rec[key] for key in ("source_id","asset","version")}


def build_steps(gate,disk,lamp,flowers):
    ops=[dict(op="translate",id="grove.1_08",space="world",delta_m=[-3.7,0,-2.6]),
        dict(op="terrain_sculpt",id="ground",stamps=[
        dict(type="flatten_path",points_xz=ROAD,width_m=4.5,blend_m=3.5,target_y_m=2),
        dict(type="flatten",center_xz=VISTA,radius_m=2.85,blend_m=3.6,target_y_m=2)]),
        dict(op="add_path",id="coast.walk",name="Cape Path",points_xz=ROAD,width_m=2.18,
             elevation_offset_m=.034,material=paint("#DABF90")),
        dict(op="gameplay_set",variables={"cape":0},
             hud={"objective":"Collect three stars or head east through the arch to the compass"})]
    for cid,name,pos,tgt,fov in CAMERAS:
        ops.append(dict(op="camera_set",id=cid,name=name,position=pos,target=tgt,fov=fov))
    for i,x in enumerate([2.3,3.3,4.4,5.55,6.7,7.9,9.1,10.3,11.5,12.7,13.9,15.1]):
        z=next(a[1]+(b[1]-a[1])*(x-a[0])/(b[0]-a[0]) for a,b in zip(ROAD,ROAD[1:]) if a[0]<=x<b[0])
        angle=-22 if x<5 else -10 if x<7 else 0
        ops.append(dict(op="add_primitive",shape="box",id=f"coast.tile{i}",name="Cape Stone",
            at_xyz=[x,2.038,z],size_m=[.92,.028,1.88],rotation_deg=[0,angle+(i%3-1)*1.5,0],
            material=paint(["#EACF9D","#CBB793","#DBC39F"][i%3]),collision="none"))
    steps=[{"op":"scene.apply","operations":ops},
        dict(op="asset.place",id="coast.gate",name="Tide Arch",**source_params(gate),at_xyz=[10.7,2,13.5],
             rotation_deg=[0,-90,0],collision="trimesh",tags=["no_climb","landmark"]),
        dict(op="asset.place",id="coast.vista",name="Cape Compass",**source_params(disk),at_xyz=[18,2,13.5],collision="none")]
    effects=[]
    for i,(x,z) in enumerate([(7.9,11.98),(7.9,15.02)]):
        steps.append(dict(op="asset.place",id=f"coast.lamp{i}",**source_params(lamp),at_xyz=[x,2,z]))
        effects.append(dict(op="add_light",id=f"coast.glow{i}",at_xyz=[x,3.14,z],range_m=3.5,energy=.68,color="#FFE899"))
    for i,(x,z) in enumerate([(5.6,11.35),(6.3,11.55),(6.9,11.63),(8.6,12),(9.2,11.7),
                               (6.7,14.98),(7.3,15.35),(8.65,15.3),(9.3,15.4),(12.3,15.3),(13.2,15)]):
        steps.append(dict(op="asset.place",id=f"coast.bloom{i}",**source_params(flowers),at_xz=[x,z],
                          rotation_deg=[0,i*28,0],scale=[1.12]*3))
    effects.extend([
        dict(op="add_light",id="coast.beacon",at_xyz=[18,3.05,13.5],range_m=5,energy=0,color="#65FFFF"),
        dict(op="component_set",id="coast.vista",component=dict(type="trigger_zone",radius_m=1.35,once=True)),
        dict(op="rule_set",rule={"id":"cape.arrive","once":True,"when":{"event":"on_enter","entity":"coast.vista"},
            "do":[{"action":"set_var","var":"cape","value":1},
                  {"action":"set_light","entity":"coast.beacon","energy":5.6,"color":"#89FFEA"}]})])
    steps.append(dict(op="scene.apply",operations=effects))
    return steps


def coast_route():
    return dict(route="custom",headless=True,actions=[
        dict(type="move_to",navigation="ground",target_xz=pt,tolerance_m=.36,timeout_s=12)
        for pt in [[6,13.2],GATE,VISTA,GATE,[6,13.2],[0,11.3]]],
        assertions=[{"type":"rule_fired","rule_id":"cape.arrive"},{"type":"var","var":"cape","value":1},
                    {"type":"player_near","target_xz":[0,11.3],"within_m":.55},{"type":"distance_min","meters":34}])


def write(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n",encoding="utf8")


def verify_walk(trajectory):
    pts=[s["position_m"] for s in json.loads(Path(trajectory).read_bytes())["samples"]]
    crossed=[a for a,b in zip(pts,pts[1:]) if min(a[0],b[0])<=GATE[0]<max(a[0],b[0])]
    if len(crossed)<2 or any(abs(p[2]-GATE[1])>1.0 for p in crossed) or any(math.dist(a,b)>.6 for a,b in zip(pts,pts[1:])):
        raise RuntimeError("Coastal route did not cross the arch twice on foot")
    return crossed


def build(source,path,review_only=False,*,policy=None):
    started=time.monotonic()
    if path.exists() or source in path.parents:
        raise ValueError("Choose a fresh folder outside the project")
    shutil.copytree(source,path,ignore=shutil.ignore_patterns(".venus",".venus.lock","*.app","*.zip",".DS_Store"))
    spec=json.loads((path/"Venus.venus").read_bytes())
    write(path/"Venus.venus",dict(spec,name="Tidal Observatory · Star Cape"))
    with workspace.use_project(path):
        base=state.load()
        instances={}
        for e in base["entities"]:
            a=e.get("asset",{})
            if a.get("category")=="model":
                instances.setdefault(a["id"],e["id"])
        def call(tool,body):
            nonlocal calls
            calls+=1
            return api.call(tool,body)
        calls=0
        sources={}
        changes=[]
        for asset,eid in instances.items():
            rec=call("model.adopt",{"asset":asset})
            sources[rec["name"]]=rec
            changes.append(dict(op="replace_model",id=eid,scope="unlocked",**source_params(rec)))
        baseline=call("scene.apply",dict(base_revision=base["revision"],request_id="bind-source-2.2",operations=changes))
        gate=call("model.generate",gate_recipe())
        disk=call("model.generate",compass_recipe())
        steps=build_steps(gate,disk,sources["Star Lamp"],sources["Wildflowers"])
        walk=coast_route()
        write(path/"coast.json",walk)
        old=json.loads((path/"route.json").read_bytes())
        views=[dict(camera="camera.trail",target="observatory",label="Spawn",min_visible_pixels=400),
               dict(camera="camera.fork",target="coast.gate",label="Fork",min_visible_pixels=7000),
               dict(camera="camera.tide",target="coast.gate",label="Coast",min_visible_pixels=100)]
        plan=dict(request_id="coast-design-v1",base_revision=baseline["revision"],title="Star Cape · Coastal Road",
                  steps=steps,checks={"require_player":True,"max_entities":180,"max_model_triangles":140000,
                  "max_floating":0,"height_exceptions":[dict(id=f"star.{i}",min_m=.68,max_m=.74,
                         reason="Floating collectible") for i in (1,2,3)],
                  "required_ids":["coast.gate","coast.lamp0","coast.lamp1","coast.vista","star.1","star.2","star.3","observatory"]},
                  views=views,routes=[old,walk],auto_repair=True)
        if policy:
            for key in ("max_entities","max_model_triangles"):
                plan["checks"][key]=policy[key]
            for camera,view in zip(policy["views"],plan["views"]):
                view["camera"]=camera
            for operation in steps[-1]["operations"]:
                if operation.get("op")=="add_light" and operation["id"].startswith("coast.glow"):
                    operation["color"]=policy["lamp_color"]
        write(path/"coast-proposal.json",plan)
        row=call("scene.propose",plan)
        if row["status"]!="pending":
            print(json.dumps(dict(status=row["status"],issues=row["issues"],routes=row["playtests"]),ensure_ascii=False),flush=True)
            raise RuntimeError("Candidate failed validation")
        hits=verify_walk(row["playtests"][1]["trajectory"])
        if not review_only:
            saved=call("scene.accept",{"proposal_id":row["proposal_id"]})
            assert saved["content_sha256"]==row["content_sha256"]
            original={e["id"]:e for e in base["entities"]}
            for e in state.load()["entities"]:
                if e["id"] in ("star.1","star.2","star.3","actor.player","promenade"):
                    assert e==original[e["id"]]
        return dict(ok=True,project=str(path),task="A10",proposal_id=row["proposal_id"],
                    content_sha256=row["content_sha256"],restore_revision=baseline["revision"],baseline_sha256=baseline["content_sha256"],
                    tool_calls=calls,repairs=len(row["repairs"]),metrics=row["checks"]["metrics"],
                    gate_crossings=hits,seconds=round(time.monotonic()-started,2),review_only=review_only)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("destination",type=Path)
    parser.add_argument("--review-only",action="store_true")
    opts=parser.parse_args()
    try:
        print(json.dumps(build(opts.source.resolve(),opts.destination.resolve(),opts.review_only),ensure_ascii=False))
    except state.Fault as exc:
        print(json.dumps(exc.info,ensure_ascii=False),file=sys.stderr)
        sys.exit(1)
