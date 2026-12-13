"""Offline procedural authoring for Venus 2.3. No model is invoked here.

The planner builds playable, inspectable greyboxes. External inference uses the
same proposal format and checks without the procedural planner in the loop.
"""
from .i18n import tr, mentions
import math
import re

from . import terrain
from .state import Fault, digest


def definitions(api):
    obj, text, req, nat = api.obj, api.TEXT, api.REQUEST, api.NAT
    enum = lambda *values: {"type":"string", "enum":list(values)}
    items = lambda value, n: {"type":"array", "items":value, "maxItems":n}
    rid = {"type":"string", "minLength":26, "maxLength":26}
    var = enum("A","B","C")
    budget = obj({
        "max_calls":{"type":"integer","minimum":1,"maximum":5000},
        "max_seconds":{"type":"number","minimum":0.05,"maximum":86400},
        "max_cost_usd":{"type":"number","minimum":0,"maximum":10000},
        "max_tokens":{"type":"integer","minimum":1,"maximum":10000000},
    })
    proposal = api.TOOLS["scene.propose"][1]["properties"]
    group = obj({"id":req,"requires":items(req,32),"steps":proposal["steps"]},("id","steps"))
    plan = obj({"variant":var,"title":req,"summary":text,"groups":items(group,32),
                "routes":proposal["routes"],"views":proposal["views"],"checks":api.CHECKS},
               ("variant","title","groups","routes","views"))
    return {
        "creation.start":(tr("Create a sandbox and dependency graph. Use procedural for local drafts or external for restricted MCP decisions. The main scene stays intact."),
            api.proj_obj({"brief":{"type":"string","maxLength":5000,"minLength":1},
                "mode":enum("plan","draft","iterate"),"background":{"type":"boolean"},"backend":enum("procedural","external"),
                "request_id":req,"budget":budget,"model":req,"variants":{"type":"integer","minimum":2,"maximum":3},
                "protect_ids":items(text,4096),"allow_assets":items(text,4096),
                "checks":api.CHECKS,"routes":proposal["routes"],"seed":nat,
                "bounds_xz":{"type":"array","minItems":4,"maxItems":4,"items":{"type":"number"}},
                "goals":items(text,20),"constraints":items(text,20)}, ("brief",))),
        "creation.resume":(tr("Read status, run from checkpoints, rebase and retest, or cancel a candidate. Hosts can extend budgets."),
            api.proj_obj({"run_id":rid,"action":enum("status","run","pause","cancel","rebase","extend"),
                        "budget":budget,"variant":var,"mode":enum("plan","draft","iterate")},("run_id",))),
        "creation.list":(tr("List local creation sessions for this project."),api.proj_obj({"limit":{"type":"integer","minimum":1,"maximum":100}})),
        "creation.offer":(tr("Submit a candidate or repair with group dependencies, a route with assertions and two cameras. Save changes, images and traces."),
            api.proj_obj({"run_id":rid,"request_id":req,"plan":plan},("run_id","request_id","plan"))),
        "review.compare":(tr("Compare structure, evidence, cost, risks and baseline for two or three candidates."),api.proj_obj({"run_id":rid},("run_id",))),
        "review.submit":(tr("Retest a candidate or dependency closure for Studio review. Use scene.accept to commit."),
            api.proj_obj({"run_id":rid,"variant":var,"groups":items(req,32),"base_revision":nat,
                          "request_id":req,"expected_sha256":text},("run_id","variant"))),
    }


def closure(groups,selected=None):
    table={g["id"]:g for g in groups}
    if not groups or len(table)!=len(groups) or selected==[]:
        raise Fault("creation_group",tr("Select one or more unique groups"))
    done,active,ordered=set(),set(),[]
    def visit(name):
        if name in done:
            return
        if name not in table or name in active:
            raise Fault("creation_dependency",tr("Missing or cyclic dependency"),group=name)
        active.add(name)
        for dependency in table[name].get("requires",[]):
            visit(dependency)
        ordered.append(table[name])
        active.remove(name)
        done.add(name)
    for name in selected or table:
        visit(name)
    return ordered


def structure(steps):
    """Signature intentionally excludes IDs, palette, transforms of decor and RNG seeds."""
    signature=[]
    for step in steps:
        if step.get("op")=="scene.apply":
            for op in step["operations"]:
                kind=op["op"]
                if kind in ("add_path","update_path"):
                    signature.append(["path",[[round(x,1),round(z,1)] for x,z in op.get("points_xz",[])]])
                elif kind=="rule_set":
                    rule=op["rule"]
                    signature.append(["rule",rule["when"]["event"],[a["action"] for a in rule["do"]]])
                elif kind=="component_set":
                    signature.append(["component",op["component"]["type"]])
                elif kind=="terrain_sculpt":
                    signature.append(["terrain",[stamp["type"] for stamp in op.get("stamps",[])]])
                elif kind=="add_primitive" and op.get("collision")!="none":
                    signature.append(["solid",op["shape"],op.get("at_xz",op.get("at_xyz"))])
                elif kind in ("translate","remove_entity","replace_model"):
                    signature.append([kind,op.get("delta_m"),op.get("asset")])
        elif step.get("op")=="scene.compose":
            signature.append(["layout",step["action"],step.get("bounds_xz")])
        elif step.get("op")=="asset.place" and step.get("collision")!="none":
            signature.append(["instance",step.get("at_xz",step.get("at_xyz"))])
    return digest(sorted(signature,key=repr))


def interpret(brief):
    tokens=[line.strip() for line in re.split("[。！？；，,.!?;\\n]",brief) if line.strip()]
    protection=[line for line in tokens if any(mentions(line,x) for x in ("forbid","cannot","do not","keep","lock","must not","preserve","protect","never"))]
    return {"goals":[line for line in tokens if line not in protection][:12],
            "constraints":protection[:12],
            "experience":"Find the landmark, interact and return" if mentions(brief,"explore") or mentions(brief,"trail") else "Verify the route against the brief",
            "adjustable":["Landmark orientation","Route shape","Materials and light","Trail props"],
            "acceptance":["Comparison views","Player input and assertions","Protected objects and budgets"],
            "theme":next((x for x in ("lookout","wind tower","lighthouse","pine grove","forest","harbor","ruins","coast","valley","star","rain","snow","volcano","night") if mentions(brief,x)),"valley"),
            "palette":next((x for x in ("warm","gold","cool","teal","purple","red","blue") if mentions(brief,x)),"teal")}


def greybox(doc,row,variant,attempt=0):
    opts=row["request"]
    actor=next((e for e in doc["entities"] if e["kind"] in ("player","traveler")),None)
    x,z=(actor.get("at") if actor else None) or [0,4]
    offset=actor.get("offset_m",[0,0,0]) if actor else [0,0,0]
    x+=offset[0]; z+=offset[2]
    brief=row["intent"]
    hue={"gold":"#FFC063","warm":"#FFAC58","cool":"#66CBFF","teal":"#44E3DD","blue":"#60A3FF",
         "purple":"#B390FF","red":"#FF7957"}[brief["palette"]]
    theme=brief["theme"]
    signpost=any(mentions(opts["brief"],t) for t in ("sign","guidepost","noticeboard"))
    active=signpost or mentions(opts["brief"],"interact") or variant=="B"
    forest=theme in ("pine grove","forest")
    coast=theme in ("harbor","lighthouse","coast","wind tower")
    if not any(mentions(opts["brief"],k) for k in ("warm","gold","cool","teal","purple","red","blue")):
        hue={"forest":"#B6FF83","pine grove":"#A8FF89","volcano":"#FF7650","snow":"#93D7FF","ruins":"#FDAE54",
             "lookout":"#FFBD57","harbor":"#FCA963","night":"#C3A1FF"}.get(theme,hue)
    bounds=opts.get("bounds_xz",[x-38,z-38,x+38,z+38])
    tiles=[]
    for e in doc["entities"]:
        if e["kind"]=="blank_ground" and e.get("layer",0)==doc.get("surface_layer",0):
            a,b=e["at"]; o=e.get("offset_m",[0,0,0])
            w,d=e.get("terrain",{}).get("size_m",[80,80])
            tiles.append((a+o[0],b+o[2],w/2,d/2))
    def known(pt):
        return not tiles or any(abs(a-pt[0])<w and abs(b-pt[1])<d for a,b,w,d in tiles)
    candidates=[]
    solids=[e.get("at") for e in doc["entities"] if e.get("at") and
            e["kind"] in ("primitive","library","crate") and (e.get("collision",{}).get("mode")!="none" or e.get("module") or "protected" in e.get("tags",[]))]
    solids=solids[:2048]
    def clearance(pt):
        return min([math.dist(pt,q) for q in solids]+[12])
    reach=13 if any(mentions(opts["brief"],k) for k in ["long","far","adventure"]) else 9
    # Plan in the actor's local neighbourhood, with independent geometric options.
    for n in range(16):
        theta=(n+opts.get("seed",0))*math.pi/8
        fwd=(math.sin(theta),-math.cos(theta))
        side=(-fwd[1],fwd[0])
        def at(v,u):
            return [round(x+fwd[0]*v+side[0]*u,3),round(z+fwd[1]*v+side[1]*u,3)]
        for dist in (reach,6,4):
            if variant=="A":
                route=[at(0,0),at(dist*.52,0),at(dist,0)]
            elif variant=="B":
                route=[at(0,0),at(dist*.32,dist*.42),at(dist*.72,dist*.42),at(dist,0)]
            else:
                route=[at(0,0),at(dist*.33,-dist*.38),at(dist*.74,dist*.32),at(dist,0)]
            if any(not known(p) or not (bounds[0]+1.6<p[0]<bounds[2]-1.6 and bounds[1]+1.6<p[1]<bounds[3]-1.6) for p in route):
                continue
            rises=[abs(terrain.scene_ground_y(doc,*a)-terrain.scene_ground_y(doc,*b))/max(.01,math.dist(a,b))
                   for a,b in zip(route,route[1:])]
            score=dist+sum(min(clearance(pt),4) for pt in route[1:])/len(route)-max(rises)*18
            score+=.1*math.cos(theta-{"A":-.35,"B":.85,"C":1.85}[variant])
            candidates.append((score,route,fwd,side))
    if not candidates:
        raise Fault("creation_area","Not enough space near player. Adjust bounds.")
    candidates.sort(key=lambda v:v[0],reverse=True)
    _,route,fwd,side=candidates[min(attempt*2,len(candidates)-1)]
    start,end=route[0],route[-1]
    py=terrain.scene_ground_y(doc,*start)
    y=terrain.scene_ground_y(doc,*end)
    key="draft."+row["run_id"][2:10]
    target=key+".goal"
    action=key+".activate"
    reward="signal_"+row["run_id"][2:10]
    checkpoint=route[1]
    road=[dict(op="add_path",id=key+".route",name="Stone Trail",points_xz=route,width_m=2.2,
               elevation_offset_m=.035,material={"base_color":"#98AC73" if forest else "#E7D1A4" if coast else "#C7AE7F"})]
    if not actor:
        road.insert(0,dict(op="add_player",id="actor.player",at_xz=start,use_mannequin=True))
    core=[dict(op="add_primitive",id=target,name=brief["theme"]+" · Echo Crystal",shape="box",
               anchor="center",at_xyz=[end[0],y+1.45,end[1]],size_m=[.8,.8,.8],rotation_deg=[22,45,45],
               tags=["landmark","goal"],collision="none",
               material={"base_color":hue,"emission_color":hue,"emission_energy":1.9}),
          dict(op="gameplay_set",variables={reward:0},**({} if actor else {"hud":{"objective":"Light the crystal and return to camp"}})),
          dict(op="component_set",id=target,component={"type":"trigger_zone","radius_m":1.45,"once":True}),
          dict(op="add_light",id=key+".beacon",at_xyz=[end[0],y+2.4,end[1]],energy=.15,range_m=5,color=hue)]
    if signpost:
        yaw=math.degrees(math.atan2(fwd[0],fwd[1]))
        core[0].update(name=theme+" · Return Sign",size_m=[1.6,.5,.18],rotation_deg=[0,yaw,0])
        core.append(dict(op="add_primitive",id=key+".post",name="Signpost",shape="cylinder",
                         height_m=1.27,radius_m=.085,at_xyz=[end[0],y,end[1]],
                         material={"base_color":"#674532"},collision="none"))
    if theme=="lookout":
        core.append(dict(op="add_primitive",id=key+".deck",name="lookout",shape="cylinder",
                         height_m=.075,radius_m=2,at_xyz=[end[0],y,end[1]],
                         material={"base_color":"#AD7851"},collision="auto",tags=["landmark"]))
    if active:
        core[2]["component"]={"type":"interactable","radius_m":2.35,"prompt":"E  Light"+("sign" if signpost else "Crystal")}
    def rule(name,entity,do,condition=None):
        r=dict(id=name,when={"event":"on_interact" if active and entity==target else "on_enter","entity":entity},once=True,do=do)
        if condition:
            r["if"]=condition
        return dict(op="rule_set",rule=r)
    actions=[dict(type="move_to",navigation="ground",target_xz=p,tolerance_m=.32,timeout_s=12) for p in route[1:]]
    gates=[]
    effects=[dict(action="set_var",var=reward,value=1),
             dict(action="set_light",entity=key+".beacon",energy=6,color=hue)]
    if variant in ("B","C"):
        for idx,point in enumerate(route[1:-1] if variant=="C" else route[1:2]):
            cid=key+".relay"+str(idx)
            v=reward+"_relay"+str(idx)
            core[1]["variables"][v]=0
            core.extend([dict(op="add_primitive",id=cid,name="Resonator",shape="cylinder",at_xz=point,
                              radius_m=.72,height_m=.09,collision="none",material={"base_color":"#EDB859"}),
                         dict(op="component_set",id=cid,component={"type":"trigger_zone","radius_m":1.1,"once":True}),
                         rule(cid+".activate",cid,[dict(action="set_var",var=v,value=1)],gates[:] or None)])
            gates.append({"var":v,"op":"==","value":1})
    core.append(rule(action,target,effects,gates))
    actions.insert(-1,dict(type="capture",label="approach"))
    if active:
        actions.extend([dict(type="look_at",entity=target),dict(type="interact")])
    actions.append(dict(type="capture",label="activated"))
    actions.extend([dict(type="move_to",navigation="ground",target_xz=p,tolerance_m=.32,timeout_s=12)
                    for p in reversed(route[:-1])])
    actions.append(dict(type="wait",seconds=.2))
    assertions=[dict(type="rule_fired",rule_id=action),dict(type="var",var=reward,value=1),
                dict(type="player_near",target_xz=start,within_m=.55),dict(type="distance_min",meters=math.dist(start,end)*1.4)]
    details=[]
    for sign in (-1,1):
        px,pz=[end[k]+side[k]*1.58*sign for k in range(2)]
        h=terrain.scene_ground_y(doc,px,pz)
        details.extend([dict(op="add_primitive",shape="cylinder",id=key+".tower"+str(sign),
                             at_xyz=[px,h,pz],height_m=2.1,radius_m=.25,material={"base_color":"#3C6E73"}),
                        dict(op="add_primitive",shape="sphere",id=key+".cap"+str(sign),
                             at_xyz=[px,h+2.35,pz],anchor="center",radius_m=.31,collision="none",
                             material={"base_color":hue,"emission_color":hue,"emission_energy":.9})])
    if coast or forest or theme=="lookout":
        for idx,sign in enumerate((-1,1)):
            tower,cap=details[idx*2:idx*2+2]
            if forest:
                tower.update(name="Post",radius_m=.14)
                tower["material"]={"base_color":"#755039"}
                cap.update(name="Canopy",radius_m=1.05,material={"base_color":"#397C4E"})
            elif coast:
                tower.update(name="Signal Tower",height_m=3.2)
                cap["at_xyz"][1]+=1.1
                cap.update(name="Beacon",radius_m=.48)
            else:
                tower.update(name="Lookout Post",height_m=2.6,radius_m=.15)
                cap["at_xyz"][1]+=.55
        if theme=="lookout":
            details.append(dict(op="add_primitive",id=key+".beam",name="Lookout Beam",shape="box",
                at_xyz=[end[0],y+2.62,end[1]],size_m=[3.95,.18,.36],anchor="center",
                rotation_deg=[0,math.degrees(math.atan2(fwd[0],fwd[1])),0],
                collision="none",material={"base_color":"#426A61"}))
    focus=[end[0],y+1.45,end[1]]
    positions=[[x-fwd[0]*1.5,py+2.2,z-fwd[1]*1.5],
               [checkpoint[0]-side[0]*3,terrain.scene_ground_y(doc,*checkpoint)+4.1,checkpoint[1]-side[1]*3]]
    views=[{"view":{"position":p,"target":focus,"fov":55},"target":target,
            "min_visible_pixels":16,"width":480,"height":300,"label":["Spawn","Trail"][i]} for i,p in enumerate(positions)]
    views.append({"view":{"position":[(x+end[0])*.5,y+18,(z+end[1])*.5+.7],
                          "target":[(x+end[0])*.5,y,(z+end[1])*.5],"fov":55},
                  "target":target,"width":480,"height":300,"label":"Overhead"})
    def group(name,ops,depends):
        return dict(id=name,requires=depends,steps=[{"op":"scene.apply","operations":ops}])
    title,summary={"A":("Direct Path","Walk to the landmark, light it and return"),
                   "B":("Curved Path","Cross the side resonator to unlock the endpoint. Follow the curve back."),
                   "C":("Twin Platforms","Activate both resonators in sequence and return to the endpoint")}[variant]
    if active:
        summary=summary.replace("Destination","sign" if signpost else "Crystal")+". Press E at the landmark."
    return dict(variant=variant,title=brief["theme"]+" · "+title,summary=summary,
                groups=[group("path",road,[]),group("signal",core,["path"]),group("detail",details,["signal"])],
                views=views,routes=[dict(actions=actions,assertions=assertions,headless=False,width=480,height=300)])
