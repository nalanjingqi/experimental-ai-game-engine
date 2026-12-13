"""Compile an authored expedition into ordinary, editable Venus entities."""
from .i18n import tr
import copy
import json
import math
from pathlib import Path
import random
import shutil

from . import library, logic, model_sources, state, terrain, workspace
from .routes24 import COLOURS, distance, segment


def score(graph):
    """The same unlock variables drive the gate, visible rewards and the HUD."""
    n=graph["required"]
    seals=[key for key in graph["nodes"] if key.startswith("seal")]
    rules=[]
    def action(action,**kw):return dict(action=action,**kw)
    def light(key):return action("set_visible",entity="light."+key,value=True)
    def setv(key):return action("set_var",var=key,value=1)
    def task(text):return action("set_objective",text=text)
    def say(text):return action("show_banner",text=text,duration_s=4)
    def rule(key,name,ops,once=True,event="on_interact",**needs):
        when={"event":event,"entity" if event=="on_interact" else "var":key}
        rules.append({"id":"play."+name,"when":when,"once":once,
                      "if":[dict(var=k,op="==",value=v) for k,v in needs.items()],"do":ops})
    for key in seals:
        title=graph["nodes"][key]["name"]
        rule(key,key,[setv(key),light(key),say(title+" · A clear note"),
                      action("add_var",var="tones",delta=1)])
    rule("tones","open",[setv("ready"),light("gate"),say("A bell rings offshore. The gate opens."),
                         task("Enter the teal ring at the center of the islands")],event="on_var_changed",tones=n)
    rule("gate","descent",[task("Touch the golden chord before taking the blue Tideheart")],False,ready=1,heart=0)
    rule("rune","rune",[setv("rune"),light("rune"),task("Follow the glowing path to the blue Tideheart"),say("The chord resonates. The Tideheart appears.")])
    rule("heart","silent",[say("Touch the golden chord to wake the court")],False,rune=0)
    rule("heart","heart",[setv("heart"),light("heart"),task("Follow the light to the surface stairs"),say("You hold the heartbeat of the sea")],rune=1)
    rule("exit","rise",[task("Return the Tideheart to the highest beacon")],False,heart=1)
    rule("exit","back",[task("Reenter the central gate for the chord and Tideheart")],False,heart=0)
    rule("tower","hush",[say("The light went out. Look below the gate.")],False,heart=0)
    rule("tower","tower",[setv("dawn"),light("tower"),task("Route reopened"),
                          action("win_game",message="The beacon shines again. The tide sings.")],heart=1)
    return dict(variables={k:0 for k in seals+["ready","rune","heart","dawn","tones","shells"]},scripts=[],rules=rules,
                hud=dict(objective="Follow the pale path. Awaken any {0} seals with E".format(f"{n}"),
                         counters=[dict(var="tones",label="Seal",max=len(seals)),dict(var="shells",label="Shell",max=len(seals))]))


def sculpt(graph,rows,grass):
    nodes=graph["nodes"];rng=random.Random(graph["seed"])
    # All tiles evaluate the same world-space distance fields at shared vertices.
    # The shallow shelves make continuous routes even across negative cell keys.
    highland=graph.get("biome")=="highlands"
    stamps=[]
    for i in range(29):
        a=i*math.tau/29
        stamps.append(dict(type="hill",center_xz=[round(123*math.cos(a)),round(123*math.sin(a))],
                           height_m=rng.randint(22,50) if highland else rng.randint(11,38),radius_m=rng.randint(19,36)))
    for i in range(15):
        a=i*math.tau/15
        r=72+rng.uniform(-15,24)
        stamps.append(dict(type="hill",center_xz=[round(r*math.cos(a)),round(r*math.sin(a))],
                           height_m=rng.randint(10,25) if highland else rng.randint(7,19),radius_m=rng.randint(10,26)))
    for key,node in nodes.items():
        if node["layer"]:continue
        x,z=node["xz"]
        stamps.append(dict(type="plateau",center_xz=[x,z],flat_top_ratio=.4,height_m=5,radius_m=rng.randint(20,28)))
    for key,node in nodes.items():
        if node["layer"]:continue
        stamps.append(dict(type="flatten",center_xz=node["xz"],radius_m=11,blend_m=6,target_y_m=0))
    for a,b in graph["edges"]:
        if nodes[a]["layer"]:continue
        stamps.append(dict(type="flatten_path",points_xz=[nodes[a]["xz"],nodes[b]["xz"]],width_m=6.8,blend_m=4,target_y_m=0))
    for a in range(-2,2):
        for b in range(-2,2):
            u,v=(a+.5)*64,(b+.5)*64
            fields=[]
            for stamp in stamps:
                s=stamp.copy()
                if "center_xz" in s:
                    x,z=s["center_xz"]
                    if max(abs(x-u),abs(z-v))>34+s["radius_m"]+s.get("blend_m",0):continue
                    s["center_xz"]=[x-u,z-v]
                else:
                    if segment((u,v),*s["points_xz"])>55:continue
                    s["points_xz"]=[[x-u,z-v] for x,z in s["points_xz"]]
                fields.append(s)
            rows.append(dict(id=f"coast.{a+2}.{b+2}",kind="blank_ground",name="Tidal Terrace {0}·{1}".format(f"{a + 2}", f"{b + 2}"),
                at=[u,v],tags=["ground","terrain","walkable"],pick_code=len(rows)+1,
                material={"base_color":grass,"roughness":.91},
                terrain=dict(size_m=[64,64],resolution=64,base_y_m=-.5 if highland else -5,water_level_m=-18 if highland else -.74,snow_line_m=24,stamps=fields)))
    rows.append(dict(id="vault",kind="blank_ground",name="Bell Court · Bedrock",at=[0,0],layer=-1,tags=["ground","walkable"],
         pick_code=len(rows)+1,material={"base_color":"#304754","roughness":.8},
         terrain=dict(size_m=[96,96],resolution=64,base_y_m=-16,water_level_m=-21,snow_line_m=50,stamps=[])))


def load_kit():
    kitdir=Path(__file__).with_name("kit24")
    shutil.copytree(kitdir/"Models",workspace.ROOT/"Models")
    shutil.copyfile(kitdir/"Kit.json",workspace.ROOT/"Kit.json")
    kit=json.loads((kitdir/"Kit.json").read_bytes())
    for entry in kit.values():
        for key in ("lod0","lod1"):
            if key in entry:
                row=entry[key]
                row["binding"]=model_sources.placement(library.binding(row["asset"]),row)
    return kit


def compile_world(graph,title):
    kit=load_kit()
    doc=state.load()
    player=doc["entities"][1]
    rows=[];seed=graph["seed"];rng=random.Random(seed)
    nodes=graph["nodes"];style=graph["style"]
    grass,road,clock={"tide":("#85B665","#E1C897",15.8),"autumn":("#CE9852","#F5DC9E",17.1),
                      "moon":("#508B85","#B8CAB6",19.1)}[style]
    doc.update(id=f"expedition.{seed}",name=title,adventure=graph,passages=copy.deepcopy(graph["passages"]),
               surface_layer=0,entities=rows,cameras=[],seed=seed,day_seconds=1800,
               layer_environment={"-1":dict(time_of_day_hours=19.6,wind_speed_mps=.1,far_fog_strength=.36,
                                      saturation=1.08,exposure=1.16,weather="clear")})
    doc["environment"].update(time_of_day_hours=clock,far_fog_strength=.22,wind_direction_deg=67,
        saturation=1.17,exposure=.94,wind_speed_mps=1.9)
    doc["weather_fronts"]=[dict(time_s=132,weather="rain",rain_intensity=.42,rain_transition_s=14),
                           dict(time_s=196,weather="clear",rain_transition_s=20)]
    doc["soundscapes"]=[dict(xz=node["xz"],layer=node["layer"],radius=24,hz=[196,294,247,392,330][i%5])
                        for i,node in enumerate(nodes.values())]
    sculpt(graph,rows,grass)
    ground=dict(layout='blank',entities=rows.copy())
    add,model,block,cam=builders(doc,kit)
    px,pz=nodes["port"]["xz"]
    tx,tz=nodes["tower"]["xz"]
    player.update(at=[px,pz],at_y=.08,rotation_deg=[0,0,0])
    player["player"].update(use_mannequin=False,avatar="courier24")
    add(player)
    cam("port","Tide Harbor · Departure",[px+12,7,pz+15],[px,2,pz-10])
    cam("overview","Island Route",[26,119,94],[0,0,0],57)
    cam("tower","Eternal Beacon",[tx+21,12,tz+34],[tx,11,tz-7])
    cam("gate","Bell Gate",[14,5,17],[0,3,0])
    cam("vault","Bell Court",[3,-10.8,12],[0,-13,-3],63,-1)
    for i,(a,b) in enumerate(graph["edges"]):
        level=nodes[a]["layer"]
        pts=[nodes[a]["xz"],nodes[b]["xz"]]
        state.apply_changes(doc,[dict(op="add_path",id=f"trail.{i}",name=nodes[a]["name"]+" · "+nodes[b]["name"],
            points_xz=pts,width_m=2.2 if level else 2.9,elevation_offset_m=.05,material=dict(base_color="#608593" if level else road))])
        rows[-1]["layer"]=level
        (ax,az),(bx,bz)=pts
        length=distance(*pts)
        for j in range(6,int(length)-4,7 if not level else 3):
            x,z=ax+j*(bx-ax)/length,az+j*(bz-az)/length
            side=-1 if j%2 else 1
            x+=side*1.85*(bz-az)/length;z-=side*1.85*(bx-ax)/length
            block(f"way.{i}.{j}",x,level*16,z,[.34,.55,.34],"#48596A",level=level,paged=True)
            block(f"way.glow.{i}.{j}",x,level*16+.55,z,[.30,.26,.30],"#83FAEF" if level else "#FFCF7E",1.75,level=level,paged=True)
    highland=graph.get("biome")=="highlands"
    if not highland:
        sea=block("ocean",0,-1.04,0,[286,.3,286],"#318D9D")
        sea["components"]=[dict(type="water_volume",fluid="water",depth_m=5.1,flow_mps=[.09,0,0])]
    model("port.house","pavilion",px-7,0,pz+3,1.1,30)
    if not highland:
        model("port.pier","bridge",px,.02,pz+13,.77)
        model("port.skiff","boat",px+6,-.8,pz+18,1.2,135)
    model("tower.body","tower",tx,0,tz-6,1.1)
    model("gate.ring","ring",0,0,-.8,1.5,90)
    model("exit.ring","ring",0,-16,19,1.15,90,-1)
    for i in (-1,1):
        model(f"gate.house.{i+1}","pavilion",i*7,0,-3,.7,i*35)
    for key,node in nodes.items():
        if key=="port":continue
        x,z=node["xz"];level=node["layer"];y=level*16
        colour={"gate":"#61F7E7","exit":"#61F7E7","heart":"#55CFFF","rune":"#FFBF55","tower":"#F9C975"}.get(key)
        if key.startswith("seal"):
            i=int(key[-1])-1
            colour=COLOURS[i]
            model(key+".pergola","pavilion",x,0,z-5,1.0,45*i)
            model(key+".ring","ring",x,0,z-1,.76,90)
            shell=block("shell."+key,x+4,.6,z-4,[.65,.82,.65],"#FFF4BD",1.8,45)
            shell["components"]=[dict(type="collectible",var="shells",delta=1,radius_m=1.9)]
            cam(key,node["name"],[x-10,5,z+11],[x,2,z-2])
        if level and key!="exit":
            model(key+".ring","ring",x,y,z-1,.9,90,-1)
            cam(key,node["name"],[x-7,y+3,z+9],[x,y+2,z],54,-1)
        token=block(key,x,y+.55,z,[.8,1,.8],colour,1.4,45,level,lean=12)
        token.update(name=node["name"],tags=["landmark","objective"],components=[
            dict(type="interactable",radius_m=3,prompt={"gate":"Enter Bell Court","exit":"Return to Surface","tower":"Return Tideheart"}.get(key,"Touch "+node["name"]))])
        block("base."+key,x,y,z,[1.5,.38,1.5],"#375061",.05,45,level)
        if key!="exit":
            block("light."+key,x,y+1.8,z,[.24,4.5,.24],colour,2.2,45,level,hidden=True)
    for i in range(24):
        angle=i*math.tau/24
        x,z=10*math.cos(angle),10*math.sin(angle)
        block(f"crown.{i}",x,-6.5,z,[.24,3.5,.24],"#5FC0DC",.45,0,-1)
        block(f"crown.star.{i}",x,-7,z,[.55,.6,.55],"#F2C571",1.4,i*15,-1,lean=22)
    for i in range(36):
        t=i*math.tau/36
        block(f"ceiling.{i}",18*math.cos(t),-6,18*math.sin(t),[3.8,3.1,10],"#384869",0,90-math.degrees(t),-1)
    # The vaulted gallery has a real roof, perimeter columns and faceted mineral veins.
    block("vault.roof",0,-3,0,[66,1,66],"#233245",level=-1,solid=True)
    for i in range(48):
        t=i*math.tau/48
        r=27+rng.uniform(-1.4,1.4)
        x,z=r*math.cos(t),r*math.sin(t)
        block(f"pillar.{i}",x,-16,z,[5,13.5,5],rng.choice(["#33495B","#263D53","#38566A"]),0,-math.degrees(t),-1,solid=True)
        for n in range(3):
            s=rng.uniform(.25,1.1)
            block(f"vein.{i}.{n}",x*.86,-16,z*.86,[s,s*5,s],rng.choice(["#4DA4B9","#76DAD2","#B9A2EF"]),
                  .36 if n else 1.3,rng.randint(-180,180),-1,paged=True,lean=rng.randint(-30,30))
    paths=[(nodes[a]["xz"],nodes[b]["xz"]) for a,b in graph["edges"] if not nodes[a]["layer"]]
    trees=[]
    for _ in range(3100):
        if len(trees)>=240:break
        x,z=rng.uniform(-122,122),rng.uniform(-122,122)
        if min(segment((x,z),a,b) for a,b in paths)<4:continue
        if min(distance((x,z),v["xz"]) for v in nodes.values())<7:continue
        h=terrain.scene_ground_y(ground,x,z)
        if h<-.3 or h>20 or any(distance((x,z),t)<3.4 for t in trees):continue
        kind="maple" if rng.random()<(.68 if style=="autumn" else .24) else "cypress"
        model(f"tree.{len(trees)}",kind,x,h-.15,z,rng.uniform(.47,1.18),rng.randrange(360),paged=True)
        trees.append((x,z))
    if highland:
        from .story_world25 import decorate
        decorate(doc,graph,block,model)
    else:
        doc["gameplay"]=score(graph)
    state.validate_scene(doc)
    check=logic.validate_scene_logic(doc)
    if check.get("errors"):raise state.Fault("adventure_invalid",tr("Gameplay compilation failed"),errors=check["errors"])
    return doc


def builders(doc,kit):
    rows=doc["entities"]
    def add(row):
        row["pick_code"]=len(rows)+1
        rows.append(row)
        return row
    def model(key,kind,x,y,z,s=1,yaw=0,level=0,paged=False):
        item=kit[kind]
        e=dict(id=key,name=item["lod0"]["name"],kind="library",asset=item["lod0"]["binding"],
               module=item["module"],at=[x,z],at_y=y,scale=[s]*3,rotation_deg=[0,yaw,0],layer=level,
               tags=["library","model","paged" if paged else "landmark"],material=dict(base_color="#FFFFFF",roughness=.78),
               collision={"mode":"none"})
        if "lod1" in item:e.update(lod_asset=item["lod1"]["binding"],lod_m=54 if paged else 98)
        return add(e)
    def block(key,x,y,z,size,color,glow=0,yaw=0,level=0,*,hidden=False,paged=False,solid=False,lean=0):
        return add(dict(id=key,name=key,kind="primitive",at=[x,z],at_y=y,rotation_deg=[lean,yaw,0],layer=level,
                visible=not hidden,primitive=dict(shape="box",anchor="bottom",size_m=size),
                tags=["primitive","paged" if paged else "scenery"],collision={"mode":"auto" if solid else "none"},
                material=dict(base_color=color,roughness=.69,emission_color=color,emission_energy=glow)))
    def cam(key,name,eye,target,fov=53,level=0):
        doc["cameras"].append(dict(id="view."+key,name=name,position=eye,target=target,fov=fov,layer=level))
    return add,model,block,cam
