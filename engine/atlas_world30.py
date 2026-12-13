"""Compile a regional design into ordinary editable scene, terrain and model data."""
from .i18n import tr
import copy
import math
import random
from . import camera25, islands24, logic, state, story_world25, terrain
from .routes24 import distance, segment

# Ground, road, accent, hour, snow line, fraction of broadleaf forest.
STYLES={
    "meadow":("#82B665","#EDCF96","#FFD079",15.3,34,.19),
    "amber":("#C79044","#FADEAB","#FF873F",16.9,41,.83),
    "glacier":("#A1BEC2","#9CD7E5","#8BEFFF",10.2,-3,.03),
    "twilight":("#547D82","#AACEC6","#ACADFF",18.9,24,.3),
}


def paths(graph):
    nodes=graph["nodes"]
    for i,r in enumerate(graph["atlas"]["roads"]):
        a=nodes[r["a"]];b=nodes[r["b"]]
        yield "road."+str(i),a["layer"],[a["xz"],*r.get("via",[]),b["xz"]],a["name"]+" · "+b["name"]


def grading(graph,layer):
    stamps=[dict(type="flatten",center_xz=n["xz"],radius_m=8.3,blend_m=6,target_y_m=0)
            for n in graph["atlas"]["sites"] if n["layer"]==layer]
    stamps.extend(dict(type="flatten_path",points_xz=pts,width_m=8,blend_m=5,target_y_m=0)
                  for _,level,pts,_ in paths(graph) if level==layer)
    return stamps


def camera_ends(site):
    x,z=site["xz"]
    tall=site["kind"]=="tower"
    return [x+10,9 if tall else 5,z+(23 if tall else 13)],[x,7 if tall else 2,z-3]


def forest(graph,layer,ground):
    """Fixed per-tree random stream. Moving a road only relocates affected trees."""
    segments=[(a,b) for _,level,pts,_ in paths(graph) if level==layer for a,b in zip(pts,pts[1:])]
    sites=[s["xz"] for s in graph["atlas"]["sites"] if s["layer"]==layer]
    rays=[(a[::2],b[::2]) for s in graph["atlas"]["sites"] if s["layer"]==layer for a,b in [camera_ends(s)]]
    used=[]
    for i in range(185):
        rng=random.Random(f'{graph["seed"]}:{layer}:{i}')
        for _ in range(128):
            x,z=rng.uniform(-112,112),rng.uniform(-112,112)
            if i<65:x*=.58;z*=.58
            if any(segment((x,z),a,b)<4.6 for a,b in segments):continue
            if any(segment((x,z),a,b)<4.8 for a,b in rays):continue
            if any(distance((x,z),p)<8.5 for p in sites) or any(distance((x,z),p)<3.2 for p in used):continue
            y=terrain.scene_ground_y(ground,x,z,layer)
            if y>24:continue
            used.append((x,z))
            yield f"wood.{layer}.{i}",[x,z],y-.21
            break


def compile_world(graph,title):
    kit=islands24.load_kit()
    doc=state.load()
    player=next(r for r in doc["entities"] if r["kind"]=="player")
    doc.update(id=f'atlas.{graph["seed"]}.{graph["story_key"][:12]}',name=title,adventure=graph,
               passages=copy.deepcopy(graph["passages"]),surface_layer=0,entities=[],cameras=[],seed=graph["seed"],
               weather_fronts=[],soundscapes=[],layer_environment={},day_seconds=2400,
               gameplay=story_world25.gameplay(graph["story"]))
    doc["environment"].update(wind_direction_deg=74,saturation=1.13,exposure=.96,wind_speed_mps=2.4)
    add,model,block,cam=islands24.builders(doc,kit)
    regions={r["id"]:r for r in graph["atlas"]["regions"]}
    for layer,r in regions.items():
        grass,road,accent,hour,snow,ratio=STYLES[r["style"]]
        rng=random.Random(graph["seed"]+layer*13579)
        env=dict(time_of_day_hours=hour,far_fog_strength=.39 if snow<0 else .27,
                 wind_speed_mps=4.2 if snow<0 else 1.8,weather="clear",exposure=.92 if hour<17 else 1.16)
        if layer:doc["layer_environment"][str(layer)]=env
        else:doc["environment"].update(env)
        stamps=[]
        for i in range(48):
            t=math.tau*i/31
            d=rng.randint(109,132) if i<31 else rng.randint(51,91)
            h=rng.randint(21,57) if i<31 else rng.randint(4,18)
            stamps.append(dict(type="hill",center_xz=[round(math.cos(t)*d),round(math.sin(t)*d)],
                               height_m=h,radius_m=rng.randint(18,35)))
        stamps.extend(grading(graph,layer))
        tile=add(dict(id="land."+str(layer),kind="blank_ground",layer=layer,name=r["name"]+" · Ground",at=[0,0],
                      tags=["ground","terrain","walkable","regional_flora"],material=dict(base_color=grass,roughness=.89),
                      terrain=dict(size_m=[256,256],resolution=128,base_y_m=-.35,
                                   water_level_m=-16,snow_line_m=snow,stamps=stamps)))
        for k,xz,y in forest(graph,layer,dict(layout="blank",entities=[tile])):
            tree="maple" if rng.random()<ratio else "cypress"
            model(k,tree,xz[0],y,xz[1],rng.uniform(.5,1.33),rng.randrange(360),layer,paged=True)
        cam("sky."+str(layer),r["name"]+"· Overhead",[18,128,88],[0,0,0],63,layer)
    for k,level,points,name in paths(graph):
        state.apply_changes(doc,[dict(op="add_path",id=k,name=name,points_xz=points,width_m=3.1,
                            elevation_offset_m=.06,material=dict(base_color=STYLES[regions[level]["style"]][1]))])
        doc["entities"][-1]["layer"]=level
    gates={p["entity"]:p for p in graph["passages"]}
    for i,node in enumerate(graph["atlas"]["sites"]):
        k=node["id"];x,z=node["xz"];level=node["layer"];kind=node["kind"]
        accent=STYLES[regions[level]["style"]][2]
        start=len(doc["entities"])
        if k=="port":
            player.update(at=[x,z],at_y=.08,rotation_deg=[0,0,0],layer=0)
            player["player"].update(use_mannequin=False,avatar="courier24")
            add(player)
            model(k+".hall","pavilion",x-6,0,z+1,.89,30,level)
        elif kind=="gate":
            accent=STYLES[regions[gates[k]["to_layer"]]["style"]][2]
            model(k+".ring","ring",x,0,z-.8,1.53,90,level)
        elif kind=="tower":
            model(k+".watch","tower",x,0,z-6,1.05,0,level)
        elif kind=="camp":
            model(k+".hall","pavilion",x,0,z-4,.93,0,level)
        else:
            model(k+".halo","ring",x,0,z-1,.95,90,level)
            for j in range(-3,4):
                block(k+".pipe."+str(j+3),x+j*.98,0,z-4,[.28,2+j*j*.65,.28],accent,.7,0,level)
        for side in (-1,1):
            tag=f"{k}.post.{side+1}."
            u=x+side*3.85;v=z-3.5 if k=="port" else z-1.6
            for label,h,size,c,glow,shift in [
                ("foot",0,[.7,.5,.7],"#3D4146",0,0),("pole",.49,[.25,4.4,.25],"#88381F",0,0),
                ("top",4.81,[.46,.35,.46],accent,.35,0),("rail",4.3,[1.84,.17,.21],"#653528",0,.53),
                ("banner",2.01,[.96,2.3,.11],"#9F321A" if side==-1 else "#195457",0,.81),
                ("trim",2.12,[1,.11,.13],accent,.5,.81),("motif",3,[.4,.45,.14],accent,.55,.81),
                ("lamp",1.19,[.22,.77,.22],accent,1,.81)]:
                block(tag+label,u-side*shift,h,v,size,c,glow,0,level)
        if k=="port":
            for j,(y,w,c) in enumerate([(4.36,9,"#882E1C"),(5.08,10,"#303F46"),(5.37,9,"#DCA55D")]):
                block("port.beam."+str(j),x,y,z-3.5,[w,.28,.95],c,0,0,level)
        else:
            token=block(k,x,.58,z,[.83,1.05,.83],accent,1.38,45,level,lean=15)
            prompt="Travel to "+regions[gates[k]["to_layer"]]["name"] if k in gates else node["name"]
            token.update(name=node["name"],tags=["landmark","objective"],
                         components=[dict(type="interactable",radius_m=3.2,prompt=prompt)])
            block(k+".altar",x,0,z,[1.7,.38,1.7],"#394458",0,45,level)
            if k not in gates:
                block("light."+k,x,2,z,[.19,5,.19],accent,2.1,45,level,hidden=True)
                charm=block("charm."+k,x-5.7,.82,z+1.7,[.42,.85,.42],"#FFE697",1.7,45,level,lean=17)
                charm.update(name="Trail Sign",components=[dict(type="collectible",var="shells",delta=1,radius_m=1.9)])
        for row in doc["entities"][start:]:row["atlas_anchor"]=k
        doc["soundscapes"].append(dict(xz=node["xz"],layer=level,radius=22,hz=[196,294,247,392,330][i%5],anchor=k))
        eye,target=camera_ends(node)
        cam(k,node["name"],eye,target,55,level)
    cameras={c["id"]:c for c in doc["cameras"]}
    for op in camera25.scan(doc,doc["cameras"])["operations"]:
        cameras[op["id"]]["position"]=op["position"]
    state.validate_scene(doc)
    check=logic.validate_scene_logic(doc)
    if check.get("errors"):raise state.Fault("atlas_invalid",tr("Gameplay compilation failed"),errors=check["errors"])
    return doc
