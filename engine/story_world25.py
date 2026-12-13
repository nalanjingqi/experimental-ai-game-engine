"""Highland art direction and compilation of narrative steps to normal Venus rules."""
import copy
from . import camera25, routes24, story_graph25

LABELS=dict(port="Pine Pass Gate",gate="Mountain Gate",exit="Return Trail",rune="Gold Terrace",heart="Blue Terrace",tower="North Beacon",
            seal1="Deer Station",seal2="Wind Terrace",seal3="Pine Station",seal4="Chime Cliff")


def plan(params):
    name=params.get("preset","letters")
    cfg=dict(params)
    cfg.setdefault("brief","Deliver an unsigned letter along the old road at dusk.")
    cfg.setdefault("shrines",4 if name=="echoes" else 3)
    cfg["required"]=1
    graph=routes24.plan(cfg)
    graph.pop("required")
    graph.pop("goal")
    graph["biome"]="highlands"
    for k,n in graph["nodes"].items():n["name"]=LABELS[k]
    spec=copy.deepcopy(params["story"]) if "story" in params else story_graph25.preset(name)
    entrances=graph["passages"]
    entrances[0].update(label="Stone Room · Follow the lights to the gold ring",locked="Gate locked · Finish the surface quest")
    entrances[1].update(label="Back in the valley")
    configure(graph,spec)
    return graph


def configure(graph,story):
    story_graph25.validate(story,graph["nodes"])
    graph["story"]=story
    graph["story_key"]=story_graph25.key(story)
    for row in graph["passages"]:
        if row["entity"]=="gate":row["requires"]=["q_"+v for v in story["gate"]]


def gameplay(story):
    rules=[]
    variables=dict(letters=0,shells=0,finished=0)
    for s in story["steps"]:
        site=s["site"]
        name="q_"+s["id"]
        variables[name]=0
        conditions=[dict(var="finished",op="==",value=0),dict(var=name,op="==",value=0)]
        for field,v in (("requires",1),("excludes",0)):
            conditions.extend(dict(var="q_"+k,op="==",value=v) for k in s.get(field,[]))
        actions=[dict(action="set_var",var=name,value=1),dict(action="add_var",var="letters",delta=1),
                 dict(action="set_visible",entity="light."+site,value=True),
                 dict(action="set_objective",text=s["hint"])]
        if "ending" in s:
            actions.extend([dict(action="set_var",var="finished",value=1),dict(action="win_game",message=s["ending"])])
        else:
            actions.append(dict(action="show_banner",text=s["title"],duration_s=3))
        rules.append({"id":"story."+s["id"],"when":dict(event="on_interact",entity=site),
                      "once":True,"if":conditions,"do":actions})
    return dict(variables=variables,rules=rules,scripts=[],hud=dict(objective=story["start"],
                counters=[dict(var="letters",label="Journey"),dict(var="shells",label="Sign")]))


def decorate(doc,graph,block,model):
    doc["id"]="highlands."+str(graph["seed"])+"."+graph["story_key"][:12]
    doc["environment"].update(far_fog_strength=.34,wind_speed_mps=2.6)
    doc["weather_fronts"]=[]
    doc["gameplay"]=gameplay(graph["story"])
    for e in doc["entities"]:
        k=e["id"]
        if k in LABELS and e.get("components"):
            e["components"][0]["prompt"]={"gate":"Enter Mountain Gate","exit":"Return to Valley"}.get(k,LABELS[k])
        if k.startswith("shell."):e["name"]="Wooden Sign"
        if k.startswith("coast."):e["name"]="Valley Terrace "+k[6:]
        if k=="vault":e["name"]="Echo Chamber"
    for camera in doc["cameras"]:
        k=camera["id"].split(".")[-1]
        camera["name"]=dict(LABELS,overview="Panorama",vault="Echo Chamber").get(k,camera["name"])
    # A ridge can extend up through a pre-authored station camera. For the
    # affected shrines use the flattened approach, between the two banners.
    by_id={camera["id"]:camera for camera in doc["cameras"]}
    for op in camera25.scan(doc,doc["cameras"])["operations"]:
        camera=by_id[op["id"]]
        node=op["id"].split(".")[-1]
        if node.startswith("seal"):
            x,z=graph["nodes"][node]["xz"]
            camera["position"]=[x+1.25,4.35,z+8]
        else:
            camera["position"]=op["position"]
    # An open ridge pavilion, vermilion timber gates, hanging gold tassels
    # and wind banners. Each piece remains independently editable in Studio.
    for key,node in graph["nodes"].items():
        if node["layer"] or key=="tower":continue
        x,z=node["xz"]
        if key=="port":
            model("pine.west","cypress",x-5,0,z-6,1.12)
            model("maple.east","maple",x+6,0,z-4,1.03)
        for sign in (-1,1):
            prefix="post."+key+"."+str(sign+1)
            u=x+sign*3.35
            v=z+(-4 if key=="port" else 1.8)
            def part(suffix,dy,size,colour,glow=0,offset=0):
                block(prefix+"."+suffix,u+sign*offset,dy,v,size,colour,glow)
            part("base",0,[.62,.56,.62],"#4C4950")
            part("pole",.53,[.24,4.2,.24],"#873B25")
            part("cap",4.55,[.42,.25,.44],"#FFBA4B",.28)
            part("bar",4.12,[1.7,.14,.16],"#552C2B",offset=-.44)
            part("flag",2.0,[.86,2.08,.08],"#A3321D" if sign<0 else "#215860",offset=-.7)
            part("band",2.18,[.9,.09,.11],"#FFCC7A",.58,-.7)
            part("tassel",1.44,[.14,.56,.12],"#FFB646",.42,-.7)
            part("crest",3.12,[.34,.37,.11],"#FFD884",.76,-.7)
        if key=="port":
            for i,(y,sz,color) in enumerate([(4.07,[8.4,.32,.5],"#833D2A"),(4.76,[9.3,.32,.92],"#30343A"),
                                              (5.08,[8.45,.14,.63],"#C99554")]):
                block("pass.beam."+str(i),x,y,z-4,sz,color)
    # Two visually different shrines for the central choice.
    for site,color in (("rune","#FFC660"),("heart","#6DD6FF")):
        x,z=graph["nodes"][site]["xz"]
        for j in range(7):
            height=2.3+abs(3-j)*.8
            block("chime."+site+str(j),x+(j-3)*.82,-16,z-3.4,[.19,height,.19],color,1.35,0,-1)
