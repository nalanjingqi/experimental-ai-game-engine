"""Build an original playable open-world project in a new folder."""
from pathlib import Path
import argparse, json, sys, math, random, copy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine import workspace,state,model_sources,modules23,world23,library,logic,terrain

def make_kit(style):
    kit={}
    for name in ["tower","cypress","bridge","pavilion","boat","maple","ring"]:
        kit[name]=modules23.generate(dict(kind=name,style=style,lod=name in ("tower","bridge","cypress","maple")))
    return kit

def build(kit,style="lagoon"):
    for entry in kit.values():
        levels=[v["stats"]["bounds"] for k,v in entry.items() if k in ("lod0","lod1")]
        lo=[min(level[0][i] for level in levels) for i in range(3)]
        hi=[max(level[1][i] for level in levels) for i in range(3)]
        entry["module"].update(proxy_box_m=[b-a for a,b in zip(lo,hi)],proxy_center_m=[(a+b)/2 for a,b in zip(lo,hi)])
    doc=state.load()
    player=doc["entities"][1]
    doc.update(id="returning.wind",name="Homeward Valley",entities=[],cameras=[],seed=2391)
    doc["environment"].update(time_of_day_hours=15.8,far_fog_strength=.23,wind_direction_deg=90,
        saturation=1.19,exposure=.93,wind_speed_mps=1.5)
    grass="#88AC61" if style=="lagoon" else "#CCA260"
    teal="#297777";gold="#FFB644";ivory="#FFE0A2";mint="#86FFDB";slate="#47616A"
    doc["day_seconds"]=1560
    doc["weather_fronts"]=[dict(time_s=94,weather="rain",rain_intensity=.67,rain_transition_s=15),
        dict(time_s=184,weather="clear",rain_transition_s=21),dict(time_s=505,weather="rain",rain_intensity=.34,rain_transition_s=18),
        dict(time_s=587,weather="clear",rain_transition_s=16)]
    doc["soundscapes"]=[dict(xz=[x,z],radius=95,hz=hz) for x,z,hz in
                       [(-48,48,196),(-48,-48,294),(48,48,247),(48,-48,392)]]
    hills=[(-102,-110,55,46),(-51,-123,51,39),(-112,-44,51,22),(-160,100,105,26),
           (146,27,81,36),(112,-99,62,33),(53,-134,52,28),(149,150,91,38),
           (-7,-102,37,12),(93,131,32,17),(-22,-2,17,7),(11,-17,21,6),(-9,21,14,4)]
    rng=random.Random(1639)
    for i in range(40):
        t=rng.random()*math.tau
        hills.append((220*math.cos(t),220*math.sin(t),rng.randint(34,84),rng.randint(18,58)))
    for a in range(-2,2):
        for b in range(-2,2):
            u,v=(a+.5)*128,(b+.5)*128
            stamps=[dict(type="hill",center_xz=[x-u,z-v],radius_m=r,height_m=h) for x,z,r,h in hills
                    if abs(x-u)<r+65 and abs(z-v)<r+65]
            stamps.extend([dict(type="flatten",center_xz=[-48-u,137-v],radius_m=71,blend_m=12,target_y_m=-5),
                           dict(type="flatten_path",points_xz=[[20-u,31-v],[20-u,87-v]],width_m=6,blend_m=2,target_y_m=-2.5),
                           dict(type="flatten_path",points_xz=[[2-u,-33-v],[-27-u,-33-v]],width_m=13,blend_m=4,target_y_m=-3)])
            doc["entities"].append(dict(id=f"land.{a+2}.{b+2}",kind="blank_ground",name="Wind Valley · {0} / {1}".format(f"{a + 2}", f"{b + 2}"),
                at=[u,v],tags=["ground","terrain","walkable"],pick_code=len(doc["entities"])+1,
                material={"base_color":grass,"roughness":.92},terrain=dict(size_m=[128,128],resolution=80,base_y_m=0,water_level_m=-2.1,snow_line_m=45,stamps=stamps)))
    soil={**doc,"entities":list(doc["entities"])}
    player.update(at=[-48,48],at_y=.04,pick_code=17,rotation_deg=[0,-35,0])
    player["player"].update(use_mannequin=False)
    doc["entities"].append(player)
    def mod(key,kind,x,z,y=0,scale=1,yaw=0,landmark=False):
        entry=kit[kind]
        def binding(level):
            row=entry[level]
            return model_sources.placement(library.binding(row["asset"]),row)
        raw=dict(id=key,kind="library",asset=binding("lod0"),name=entry["lod0"]["name"],at=[x,z],
            at_y=y,pick_code=len(doc["entities"])+1,scale=[scale]*3,rotation_deg=[0,yaw,0],
            tags=["library","model","landmark" if landmark else "ecology"],
            module=entry["module"],material={"base_color":"#FFFFFF","roughness":.75},collision={"mode":"none"})
        if "lod1" in entry:raw.update(lod_asset=binding("lod1"),lod_m=52 if kind=="cypress" else 110)
        doc["entities"].append(raw)
        return raw
    def box(key,x,y,z,w,h,d,color,*,solid=False,visible=True,glow=0,rot=0,**kw):
        args=dict(op="add_primitive",shape="box",id=key,name=key,at_xyz=[x,y,z],size_m=[w,h,d],
            rotation_deg=[0,rot,0],collision="auto" if solid else "none",visible=visible,
            material=dict(base_color=color,roughness=.75,emission_energy=glow,emission_color=color),**kw)
        state.apply_changes(doc,[args])
        return doc["entities"][-1]
    def interact(t):return [dict(type="interactable",radius_m=3,prompt=t)]
    def road(name,points,width,color):
        state.apply_changes(doc,[dict(op="add_path",id=name,name=name,points_xz=points,width_m=width,elevation_offset_m=.05,material={"base_color":color})])
    road("ridge.path",[[-48,49],[-48,26],[-52,9],[-51,-10],[-48,-24]],3.4,"#C6B788")
    road("marsh.path",[[-48,48],[-26,48],[-5,45],[14,48]],3.1,"#D6BC83")
    road("beacon.path",[[26,48],[48,48],[47,26],[50,8],[48,-20],[48,-49]],3.2,"#B8AF7A")
    road("ridge.return",[[4,-33],[23,-33],[48,-48]],3.5,"#E0C989")
    def water(key,x,z,width,depth,top):
        e=box(key,x,top-.15,z,width,.15,depth,"#359AA0")
        e["components"]=[dict(type="water_volume",fluid="water",depth_m=3.4,flow_mps=[0,0,0])]
    water("harbor.sea",-48,137,132,140,-.42)
    water("sluice.water",20,59,8,56,-.23)
    water("ridge.water",-12,-33,35,14,-.48)
    mod("home","pavilion",-56,51,landmark=True)["tags"].append("protected")
    mod("home.jetty","bridge",-48,65,.04)
    boat=mod("sail","boat",-77,99,-.64,1,150,True)
    boat["components"]=[dict(type="mover",mode="triggered",active_offset_m=[29,0,-24],speed_mps=3.4)]
    mod("beacon","tower",48,-55,0,1.55,0,True)
    mod("rest","pavilion",56,43,0,.95,0,True)
    mod("lookout","pavilion",-53,-33,5,.65,0,True)
    box("ridge.wall",-49,-.1,-33,14,5.1,14,slate,solid=True)
    box("ridge.lip",-49,4.87,-33,14.3,.17,14.3,"#899B50")
    for side in (-1,1):
        for i in range(5):
            # Stepped basalt on the shoulders leaves the climbing surface clear.
            sideX=-49+side*(6.1+i*1.2)
            h=5-i*.84
            box(f"rock.{side}.{i}",sideX,-.3,-32+i*.52,2.4,h,13-i,["#5E706C","#627671","#697967"][i%3],rot=side*(i+1)*4)
            box(f"sod.{side}.{i}",sideX,h-.32,-32+i*.52,2.43,.13,13-i,"#7C9943",rot=side*(i+1)*4)
    for j in range(5):
        box(f"cliff.band.{j}",-49,.24+j*.97,-25.98,13.85,.12,.08,"#97A195")
    for i in range(4):
        box(f"ledge.hint.{i}",-48,1+i*.86,-25.88,.5,.22,.10,ivory,glow=.2)
    wind=box("ridge.wind",-45,5,-33,5,.02,5,mint,glow=.55)
    wind["components"]=[dict(type="wind_zone",mode="updraft",radius_m=5,speed_mps=6.4,height_m=18)]
    for i in range(3):
        x=-42+6*i
        box("chime."+str(i),x,3,-36,.14,5,.14,ivory)
        box("streamer."+str(i),x+1,7,-36,2,.8,.09,gold,glow=.4)
    mod("halo","ring",-34,-33,3.2,1.36,0,True)
    for i,x in enumerate([15.5,24.5]):
        for j,z in enumerate([45.2,50.8]):
            box("quay."+str(i)+str(j),x,-.39,z,.46,1.54,.46,slate)
            box("quay.light."+str(i)+str(j),x,1.15,z,.54,.34,.54,ivory,glow=.85)
    for j,z in enumerate([34,39,43,54,58,62]):
        for i,x in enumerate([15.1,24.9]):
            box(f"bank.{j}.{i}",x,-.52,z,.95,.75,3.93,slate)
    box("gate.rune",-34,4,-33,.35,4,.35,mint,glow=1.8)
    for j in range(5):
        box("step."+str(j),48,0,-24-j*1.2,4,.14*(1+min(j,4-j)),1.2,ivory,solid=True)
    box("lever",13,0,49,.6,1.6,.5,gold,glow=1)["components"]=interact("E  Release buoy · Press again to reset")
    box("float",20,.35,54,1.5,.9,1.5,ivory,solid=True,body="rigid",mass_kg=180,physics_material="wood")
    box("plate",20,-.16,51,3,.12,2,gold,glow=.55)
    mod("lift.bridge","bridge",20,48,.06,1.34,90,True)["visible"]=False
    box("lift.floor",20,-.2,48,11,.25,4,teal,solid=True,visible=False)
    box("lamp",48,0,-49,1,1.5,1,gold,glow=1.8)["components"]=interact("E  Ring the bell")
    box("flame",48,29,-55,2,4,2,mint,glow=4,visible=False,tags=["landmark"])
    box("shortcut",0,-.16,0,3.2,.28,136,ivory,solid=True,visible=False,glow=.55,rot=-45,tags=["persistent"])
    # A navigable causeway through the basin, unlocked by the same signal.
    for i in range(16):
        x,z=-45+i*6,45-i*6
        if abs(x)>4:box(f"causeway.{i}",x+1.45,0,z+1.45,.15,1.25,.15,mint,glow=1.35,visible=False)
    for j in range(32):
        x,z=rng.choice([(-52,rng.uniform(-21,43)),(rng.uniform(-43,11),52),(53,rng.uniform(-41,44))])
        box("grass."+str(j),x,0,z,.17,rng.uniform(.3,1),.13,"#D7AB41")
    for i in range(520):
        x,z=rng.uniform(-205,205),rng.uniform(-190,190)
        if (abs(x)<61 and abs(z)<61) or (z>50 and -129<x<32) or (abs(x+47)<9 and z<65):continue
        y=terrain.scene_ground_y(soil,x,z)
        if y<-.3:continue
        mod("fir."+str(i),"maple" if i%5==1 else "cypress",x,z,y-.28,rng.uniform(.75,2.1),rng.uniform(-180,180))
    for i,(x,z) in enumerate([(-56,38),(-58,42),(-35,45),(-43,25),(-38,22),(-27,41),(-2,34),
            (-57,15),(-55,-7),(-41,-19),(-35,-17),(55,8),(40,31),(54,-22),(22,-49),(24,-45),(36,-52),(37,-56),(61,-39)]):
        mod("copse."+str(i),"maple" if i%3!=1 else "cypress",x,z,0,rng.uniform(.85,1.8),0)
    for e in soil["entities"]:
        u,v=e["at"]
        if abs(u)>70 or abs(v)>70:continue
        rows=[]
        for _ in range(5500):
            x=round(u+rng.uniform(-64,64),2);z=round(v+rng.uniform(-64,64),2)
            if abs(x)>74 or abs(z)>76:continue
            if abs(z-48)<2.95 or abs(x-48)<3 or abs(x+49)<3 or (abs(x-20)<6 and z>29):continue
            if abs(z+33)<3 and x>-45:continue
            y=terrain.height_at(e["terrain"],x-u,z-v)
            if y<-.1 or y>2:continue
            rows.append([round(x-u,2),round(y-.02,2),round(z-v,2),round(rng.random()*6,2),round(rng.uniform(.85,1.55),2),rng.random()<.27])
        e["meadow"]=rows
    doc["sensors"]=[dict(id="ridge.wind",mode="climb",var="ascent",xz=[-48,-26],radius_m=6),
        dict(id="gate.rune",mode="glide",var="wind",xz=[-34,-33],min_y=2,radius_m=4,requires="ascent"),
        dict(id="plate",mode="float",body="float",reset="lever",var="tide",xz=[20,51],radius_m=1.45,
             spawn=[20,.19,54],launch=[0,0,-4.3],requires="cast")]
    def act(action,**kw):return dict(action=action,**kw)
    def show(key):return act("set_visible",entity=key,value=True)
    def setv(key):return act("set_var",var=key,value=1)
    def banner(text):return act("show_banner",text=text,duration_s=5)
    def task(text):return act("set_objective",text=text)
    def cond(k,n):return {"var":k,"value":n,"op":"=="}
    def rule(id,event,e,ops,once=True,conds=None):
        when=dict(event=event);when["var" if event=="on_var_changed" else "entity"]=e
        return dict(id=id,when=when,once=once,**{"do":ops,"if":conds or []})
    goal="The bell answered. Ring it at the tower to guide the boat home."
    doc["gameplay"]=dict(variables={k:0 for k in ("ascent","wind","cast","tide","signal","ready")},
        hud={"objective":"Wake the fog bell with wind or water to guide the lost boat.","counters":[]},scripts=[],
        rules=[
            rule("cast","on_interact","lever",[setv("cast"),banner("Buoy afloat. Watch the amber plate.")],False),
            rule("lift","on_var_changed","tide",[show("lift.bridge"),show("lift.floor"),setv("ready"),banner("Tide Bridge raised"),task(goal)]),
            rule("soar","on_var_changed","wind",[setv("ready"),banner("Chimes sound · Glide across"),task(goal)]),
            rule("silent","on_interact","lamp",[banner("Find the chime or sluice")],False,[cond("ready",0)]),
            rule("light","on_interact","lamp",[setv("signal"),show("flame"),show("shortcut"),
                 act("set_mover",entity="sail",state="active"),*[show(f"causeway.{i}") for i in range(16) if abs(-45+i*6)>4],
                 task("Follow the starlit walk to Lantern Bay · F5 save, F6 load"),banner("Sails turn toward home")],True,[cond("ready",1)])])
    start=[-48,48];end=[48,-48]
    def step(x,z,mode="walk",**opts):return dict(xz=[x,z],mode=mode,**opts)
    finish=step(48,-48,"interact",entity="lamp")
    doc["travel_links"]=[
        {"from":start,"to":end,"steps":[step(-48,-23),step(-48,-33,"climb",dry_only=True),step(-28,-33,"glide"),
                 step(7,-33),step(25,-33),finish]},
        {"from":start,"to":end,"steps":[step(12,48,"interact",entity="lever"),step(14,48),step(29,48),step(48,48),step(48,-31),finish]}]
    for i,(name,eye,focus) in enumerate([
        ("Lantern Bay",[-50,4,51],[-7,6,3]),("Wind Ridge",[-61,13,-17],[-36,5,-34]),
        ("Reed Channel",[6,6,57],[23,0,47]),("Fog Bell",[20,11,-15],[48,17,-55]),
        ("Route Overview",[39,134,108],[0,0,0]),("Harbor Skiff",[-37,8,53],[-61,1,89]),
        ("pine grove",[-71,11,34],[-41,4,24]),("Cliff",[-22,8,-20],[-48,7,-35]),
        ("Wind Pavilion",[41,4,57],[56,2,43]),("Updraft",[-49,7,-36],[-21,6,-31]),
        ("Tide Bridge",[33,4,41],[14,1,49]),("Summit View",[42,23,-53],[-28,0,45])]):
        doc["cameras"].append(dict(id="view."+str(i+1),name=name,position=eye,target=focus,fov=54))
    # Four optional wayfinding errands around the perimeter.
    doc["gameplay"]["variables"]["echoes"]=0
    doc["gameplay"]["hud"]["counters"]=[dict(var="echoes",label="Valley Echo",max=4)]
    for i,(x,z,title) in enumerate([(-152,-105,"Cloud Top"),(134,-167,"Old Forest"),(152,100,"Wellspring"),(-138,35,"Sunset")]):
        y=terrain.scene_ground_y(soil,x,z)
        mod(f"shrine.{i}","pavilion",x,z,y-.4,1.3,0,True)
        obj=box(f"echo.{i}",x,y+.7,z,.8,.8,.8,mint,glow=2.4,rot=45,tags=["landmark"])
        obj["components"]=[dict(type="collectible",var="echoes",delta=1,radius_m=2)]
        doc["gameplay"]["rules"].append(rule("echoes."+str(i),"on_collect",obj["id"],[banner(title+" Echo · Wind reaches the harbor")]))
    doc["gameplay"]["rules"].append(rule("echoes.all","on_var_changed","echoes",[banner("Four echoes sing across the valley")],True,[cond("echoes",4)]))
    state.validate_scene(doc)
    audit=logic.validate_scene_logic(doc)
    if audit.get("errors"):raise RuntimeError(audit["errors"])
    return doc

def generate(path,kit_path=None,style="lagoon",flat=False):
    workspace.create(path,"Homeward Valley","sandbox",True)
    if kit_path:
        from shutil import copytree
        copytree(kit_path.parent/"Models",workspace.ROOT/"Models")
        kit=json.loads(kit_path.read_bytes())
    else:kit=make_kit(style)
    doc=build(kit,style)
    metadata=json.dumps(kit,ensure_ascii=False,indent=2)
    for directory in [str(workspace.ROOT),str(kit_path.parent.resolve()) if kit_path else str(workspace.ROOT)]:
        metadata=metadata.replace('"'+directory+'/Models/','"Models/')
    (workspace.ROOT/"Kit.json").write_text(metadata)
    workspace.SOURCE.write_text(json.dumps(doc,ensure_ascii=False))
    if not flat:print(world23.enable(128))
    else:print(len(doc["entities"]))

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("directory",type=Path)
    ap.add_argument("--kit",type=Path)
    ap.add_argument("--style",choices=("lagoon","ember"),default="lagoon")
    ap.add_argument("--flat",action="store_true")
    args=ap.parse_args()
    generate(args.directory,args.kit,args.style,args.flat)
