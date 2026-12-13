"""Bounded deterministic layout search using playable graph distance as a cost."""
from .i18n import tr
import math
import random
from . import atlas_graph30, story_graph25
from .state import Fault

DEFAULT=[("Forest Station","meadow"),("Sunset Hill","amber"),("Moonset Isle","twilight"),
         ("Pine Pass","glacier"),("Stone Glen","meadow"),("Cloud Terrace","amber")]


def layout(zones,hub,scale,rng):
    sites=[];roads=[];links=[];steps=[]
    def pos(x,z):return [round(x*scale,1),round(z*scale,1)]
    def site(k,level,kind,name,x,z):
        sites.append(dict(id=k,layer=level,name=name,kind=kind,xz=pos(x,z)))
    def road(a,b,*via):roads.append(dict(a=a,b=b,via=[pos(x,z) for x,z in via]))
    def task(k,where,title,hint,need,deny=(),end=None):
        step=dict(id=k,site=where,title=title,hint=hint,requires=list(need),excludes=list(deny))
        if end:step["ending"]=end
        steps.append(step)
    site("port",0,"camp","Wind Camp",0,54)
    site("chart",0,"camp","Observatory",0,0)
    road("port","chart",(rng.uniform(-9,9),26))
    task("begin","chart","Take the astrolabe","Follow the gold rings. Gather sparks and return to light the beacon.",[])
    count=len(zones)
    # Separate the starting spoke from every gate and both return objectives.
    ring=[("out_"+str(i),"gate",zones[i]["name"][:21]+" Gate") for i in range(1,count if hub else 2)]
    ring.append(("beacon","tower","Distant Beacon"))
    if count>2:ring.append(("haven","shrine","Home Dock"))
    rng.shuffle(ring)
    for j,(k,kind,name) in enumerate(ring):
        t=math.pi*2*(j+1)/(len(ring)+1)+rng.uniform(-.055,.055)
        d=rng.uniform(48,64)
        site(k,0,kind,name,d*math.sin(t),d*math.cos(t))
        road("chart",k)
    for i in range(len(ring)-1):road(ring[i][0],ring[i+1][0])
    marks=[]
    for i in range(1,count):
        label=zones[i]["name"]
        entry="in_"+str(i);point="signal_"+str(i);mark="star_"+str(i)
        x=rng.uniform(-10,10);z=rng.uniform(32,46)
        site(entry,i,"gate","Return Gate",0,39)
        site(point,i,rng.choice(("tower","shrine")),label[:21]+" Star Terrace",x,-z)
        side=rng.choice((-1,1))
        road(entry,point,(side*rng.uniform(9,23),rng.uniform(-7,7)))
        required=["begin"] if hub or i==1 else [marks[-1]]
        links.append(dict(a="out_"+str(i),b=entry,requires=required))
        if not hub and i<count-1:
            gate="out_"+str(i+1)
            site(gate,i,"gate",zones[i+1]["name"][:21]+" Gate",-side*41,-5)
            road(point,gate);road(gate,entry)
        else:
            camp="rest_"+str(i)
            site(camp,i,"camp","Wayfarer Pavilion",-side*44,rng.uniform(-11,11))
            road(entry,camp);road(camp,point)
        task(mark,point,"Ignite "+label+" Star Terrace","Seek more sparks or take the Return Gate to the beacon.",required)
        marks.append(mark)
    if count>2:task("home","haven","Sail Home","Home Harbor",[marks[0]],[marks[-1]],"A faint light drifted downstream and led a lost boat home.")
    task("lights","beacon","Shared Light","The journey ends",marks,end="Starlight reached across the ridge. A lamp shone at every station.")
    return dict(regions=zones,sites=sites,roads=roads,links=links,story=dict(start="Follow the road to the observatory. Press E for the astrolabe.",steps=steps))


def compose(params):
    seed=params.get("seed",300)
    cfg=params["compose"]
    count=cfg["count"]
    names=cfg.get("regions",[dict(name=k,style=v) for k,v in DEFAULT[:count]])
    if len(names)!=count:raise Fault("atlas_count",tr("Region list and count differ"),count=count)
    zones=[dict(r,id=i) for i,r in enumerate(names)]
    target=cfg.get("target_m",count*210)
    rng=random.Random(seed)
    ranked=[]
    for i in range(10):
        scale=round(.67+.099*i,3)
        spec=layout(zones,cfg.get("structure","hub")=="hub",scale,rng)
        graph=atlas_graph30.plan(dict(seed=seed,atlas=spec))
        stats=story_graph25.analyze(graph)
        length=next(r["estimated_walk_m"] for r in stats["endings"] if r["id"]=="lights")
        ranked.append((abs(target-length),i,dict(candidate=i,distance_m=length,scale=scale,states=stats["states"]),graph))
    ranked.sort(key=lambda row:row[:2])
    return ranked[0][3],dict(target_m=target,selected=ranked[0][1],ranked=[r[2] for r in ranked])
