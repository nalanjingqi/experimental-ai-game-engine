"""Data-only regional atlas. All paths and gates feed both the game and solver."""
from .i18n import tr
import copy
import random
import re
from . import story_graph25
from .routes24 import distance
from .state import digest, Fault


def example(seed):
    rng=random.Random(seed)
    zones=[dict(id=i,name=n,style=s) for i,(n,s) in enumerate([
        ("River Plain","meadow"),("Maple Ford","amber"),("Snow Ridge","glacier")])]
    places=[]
    def site(layer,k,name,x,z,kind):
        if k!="port":
            x+=rng.randint(-3,3);z+=rng.randint(-3,3)
        places.append(dict(id=k,name=name,xz=[x,z],layer=layer,kind=kind))
    site(0,"port","Cloud Pass",0,46,"camp")
    site(0,"chart","Trail Pavilion",0,13,"camp")
    site(0,"west","Maple Gate",-38,5,"gate")
    site(0,"east","Snow Gate",38,5,"gate")
    site(0,"bell","Dusk Tower",-24,-28,"tower")
    site(0,"well","Spring Terrace",25,-28,"shrine")
    site(0,"spire","Confluence Hall",0,-54,"tower")
    site(1,"ferry","River Crossing",1,38,"gate")
    site(1,"inn","Maple Station",-27,0,"camp")
    site(1,"ember","Sunset Terrace",10,-35,"shrine")
    site(2,"pass","Cloud Gate",0,40,"gate")
    site(2,"pines","Pine Terrace",31,-3,"shrine")
    site(2,"frost","Snow Tower",-11,-41,"tower")
    roads=[]
    def road(a,b,*via):
        roads.append(dict(a=a,b=b,via=list(via)))
    road("port","chart")
    road("chart","west",[-19,16]);road("chart","east",[18,18])
    road("west","bell");road("east","well")
    road("bell","spire");road("well","spire");road("chart","spire",[0,-20])
    road("ferry","inn",[-21,24]);road("inn","ember",[-17,-22])
    road("ferry","ember",[25,14],[28,-11])
    road("pass","pines",[25,21]);road("pines","frost",[20,-29])
    road("pass","frost",[-24,15],[-28,-14])
    steps=[]
    def task(k,site,title,hint,needs=(),blocks=(),end=None,weather=None):
        row=dict(id=k,site=site,title=title,hint=hint,requires=list(needs),excludes=list(blocks))
        if end:row["ending"]=end
        if weather:row["weather"]=weather
        steps.append(row)
    task("map","chart","Unfold the map","Go west to Maple Ford or east to Snow Ridge. Visit both to open Confluence Hall.")
    task("sun","ember","Capture dusk","Return to River Plain to sound the drum, or visit Snow Ridge and meet at Confluence Hall.",["map"],weather="clear")
    task("moon","frost","Gather snow","Return to River Plain to release the spring, or visit Maple Ford and meet at Confluence Hall.",["map"],weather="rain")
    task("dusk","bell","Dusk Drums","Ferry reopened",["sun"],["moon"],"Drums sounded across Maple Ford. Night boats could find their way home.")
    task("spring","well","First Thaw","Spring restored",["moon"],["sun"],"Meltwater reached River Plain. The moon appeared in the old well.")
    task("confluence","spire","Confluence","Map complete",["sun","moon"],end="Sunset met snow at Confluence Hall. Two dry rivers shared a name again.",weather="clear")
    return dict(regions=zones,sites=places,roads=roads,links=[
        dict(a="west",b="ferry",requires=["map"]),dict(a="east",b="pass",requires=["map"])],
        story=dict(start="Follow the stone path to Trail Pavilion. Press E to unfold the map.",steps=steps))


def plan(params):
    seed=params.get("seed",300)
    atlas=copy.deepcopy(params["atlas"]) if "atlas" in params else example(seed)
    regions={r["id"]:r for r in atlas["regions"]}
    if 0 not in regions or len(regions)!=len(atlas["regions"]) or any(not r["name"].strip() for r in regions.values()):
        raise Fault("atlas_regions",tr("Use unique region IDs and valid names. Include region 0."))
    def point(xz):
        if any(abs(a)>105 for a in xz):raise Fault("atlas_bounds",tr("Sites and roads must lie within ±105 m"),xz=xz)
    nodes={}
    for site in atlas["sites"]:
        k=site["id"];layer=site["layer"]
        if k in nodes or k in ("gate","exit") or not re.fullmatch("[a-z][a-z0-9_]{0,23}",k):
            raise Fault("atlas_id",tr("Use unique IDs starting with a lowercase letter. Gate and exit are reserved."),site=k)
        if not site["name"].strip() or layer not in regions:raise Fault("atlas_site",tr("Invalid site name or region"),site=k)
        point(site["xz"])
        for other,n in nodes.items():
            if n["layer"]==layer and distance(n["xz"],site["xz"])<14:
                raise Fault("atlas_spacing",tr("Keep sites 14 m apart within a region"),sites=[k,other])
        nodes[k]={a:b for a,b in site.items() if a!="id"}
    if nodes.get("port",{}).get("layer")!=0 or nodes["port"]["kind"]!="camp":
        raise Fault("atlas_spawn",tr("Place a spawn camp named port in region 0"))
    if set(regions)!={n["layer"] for n in nodes.values()}:raise Fault("atlas_empty",tr("Empty region"))
    story=dict(atlas["story"],gate=[])
    sites={k for k,n in nodes.items() if n["kind"]!="gate"}
    story_graph25.validate(story,sites)
    tasks={s["id"]:s["title"] for s in story["steps"]}
    authored=set(nodes)
    pairs=set();edges=[];doors={}
    def endpoints(row,cross):
        a,b=row["a"],row["b"]
        pair=frozenset((a,b))
        if a==b or pair in pairs or not pair<=authored or (nodes[a]["layer"]!=nodes[b]["layer"])!=cross:
            raise Fault("atlas_link",tr("Check endpoints. Use unique roads locally and gates between regions."),a=a,b=b)
        pairs.add(pair)
        return a,b
    for link in atlas["links"]:
        a,b=endpoints(link,True)
        for u,v,field in [(a,b,"requires"),(b,a,"return_requires")]:
            refs=link.get(field,[])
            if u in doors or u in sites or len(refs)!=len(set(refs)) or not set(refs)<=tasks.keys():
                raise Fault("atlas_gate",tr("Pair each gate once across regions. Use valid unique quest conditions."),site=u)
            x,z=nodes[v]["xz"];dst=nodes[v]["layer"]
            doors[u]=dict(entity=u,peer=v,from_layer=nodes[u]["layer"],to_layer=dst,
                landing=[x,.1,z+2.8],heading=0,requires=["q_"+t for t in refs],
                label=regions[dst]["name"]+" · "+nodes[v]["name"],locked="Still required "+", ".join(tasks[t] for t in refs))
    if nodes.keys()-sites!=doors.keys():raise Fault("atlas_gate",tr("Unpaired gate"),sites=sorted(nodes.keys()-sites-doors.keys()))
    for i,road in enumerate(atlas["roads"]):
        a,b=endpoints(road,False)
        last=a
        for j,xz in enumerate(road.get("via",[])):
            point(xz)
            k=f"bend.{i}.{j}"
            nodes[k]=dict(layer=nodes[a]["layer"],xz=xz,kind="bend",name="")
            edges.append([last,k]);last=k
        edges.append([last,b])
    for u,v in edges:
        if distance(nodes[u]["xz"],nodes[v]["xz"])<2:raise Fault("atlas_road",tr("Road segments must be at least 2 m"),a=u,b=v)
    key=digest([story_graph25.key(story),[(k,n["layer"],n["xz"],n["kind"]) for k,n in sorted(nodes.items())],
                edges,[(k,d["peer"],d["requires"]) for k,d in sorted(doors.items())]])
    return dict(format="venus.atlas/1",style="atlas",seed=seed,atlas=atlas,story=story,story_key=key,
                nodes=nodes,edges=edges,passages=list(doors.values()))
