"""Seeded exploration graph and shortest playable itinerary over quest state."""
from .i18n import tr, mentions
import hashlib
import heapq
import math
import random

from .state import Fault

TITLES=["Ember Isle","Mist Terrace","Dew Court","Sail Bay"]
COLOURS=["#FF944A","#67FDDD","#FFED93","#A9BDFF"]


def distance(a,b):
    return math.hypot(a[0]-b[0],a[1]-b[1])


def segment(p,a,b):
    dx,dz=b[0]-a[0],b[1]-a[1]
    f=min(1,max(0,((p[0]-a[0])*dx+(p[1]-a[1])*dz)/max(.001,dx*dx+dz*dz)))
    return distance(p,[a[0]+dx*f,a[1]+dz*f])


def plan(p):
    brief=p.get("brief","Follow the echoes and awaken the hidden bell court.").strip()
    if not brief:raise Fault("invalid_brief",tr("Provide an adventure theme"))
    seed=p.get("seed",int.from_bytes(hashlib.sha256(brief.encode()).digest()[:4],"big")%1000000)
    def has(*words):return any(mentions(brief, word) for word in words)
    style=p.get("style","autumn" if has("maple","autumn","fall") else "moon" if has("star","night","moon") else "tide")
    n=p.get("shrines",4 if has("four","expedition","long") else 2 if has("short","tutorial") else 3)
    need=p.get("required",max(2,n-1))
    if need>n:raise Fault("invalid_count",tr("Required seals exceed island count"),required=need,shrines=n)
    size=p.get("radius_m",88 if has("expedition","vast","long") else 42 if has("short","tutorial") else 64)
    sign=(-1 if seed%2 else 1)
    fixed={}
    for item in p.get("anchors",[]):
        k=item["id"]
        if k in fixed or k not in ["tower","port"]+["seal"+str(i+1) for i in range(n)] or max(map(abs,item["xz"]))>103:
            raise Fault("invalid_anchor",tr("Invalid, duplicate or out-of-bounds anchor"),node=k)
        fixed[k]=item["xz"]
    choices=[]
    # Prefer well-separated points and uncluttered approaches. Anchors supplied
    # by an author are hard constraints, never silently nudged.
    for attempt in range(12):
        rng=random.Random((seed<<4)+attempt)
        places=dict(port=[0,size],gate=[0,0],tower=[sign*rng.randint(3,14),-size])
        for i in range(n):
            a=math.pi/2+math.tau*(i+1)/(n+1)+rng.uniform(-.18,.18)
            if abs(math.sin(a)+1)<.08:a+=sign*.50
            r=size*rng.uniform(.76,1.04)
            places["seal"+str(i+1)]=[round(r*math.cos(a)),round(r*math.sin(a))]
        if attempt==11 and not choices:
            # A guaranteed lane on each side of the north/south axis at minimum radius.
            places["tower"]=[0,-size]
            angles={2:[180,0],3:[158,222,-17],4:[148,212,-32,32]}
            for i,deg in enumerate(angles[n]):
                t=math.radians(deg)
                places["seal"+str(i+1)]=[round(.95*size*math.cos(t)),round(.95*size*math.sin(t))]
        places.update(fixed)
        spread=min(distance(a,b) for x,a in places.items() for y,b in places.items() if x<y)
        ring=sorted((x for x in places if x!="gate"),key=lambda x:math.atan2(places[x][1],places[x][0]))
        edges=[["gate",x] for x in ring]+[[x,y] for x,y in zip(ring,ring[1:]+ring[:1])]
        clear=min(segment(a,places[x],places[y]) for key,a in places.items() for x,y in edges if key not in (x,y))
        if spread>=18 and clear>=6:
            choices.append((round(spread+clear*.7,3),attempt,places,edges))
    if not choices:
        raise Fault("anchor_conflict",tr("Separate overlapping landmarks or move anchors off the path."))
    score,variant,places,edges=max(choices)
    labels=dict(port="Tide Harbor",gate="Bell Gate",tower="Eternal Beacon",exit="Light Stairs",rune="Moon Chord",heart="Tideheart")
    places.update(exit=[0,18],rune=[sign*(12+seed%6),0],heart=[-sign*7,-18])
    for i in range(n):labels["seal"+str(i+1)]=TITLES[i]
    nodes={key:dict(xz=pos,layer=-1 if key in ("exit","rune","heart") else 0,name=labels[key])
           for key,pos in places.items()}
    edges.extend([["exit","rune"],["rune","heart"],["heart","exit"]])
    graph=dict(format="venus.adventure/1",seed=seed,style=style,brief=brief,required=need,
               nodes=nodes,edges=edges,variant=variant,valid_variants=len(choices),spacing_score=score,
               start="port",goal="tower",radius_m=size)
    graph["passages"]=[
        dict(entity="gate",from_layer=0,to_layer=-1,landing=[0,-15.94,10.5],requires=["ready"],
             locked="Bell Gate · Awaken {0} seals first".format(f"{need}"),label="Bell Court · Touch the chord, then take the Tideheart"),
        dict(entity="exit",from_layer=-1,to_layer=0,landing=[0,.06,3.6],requires=[],
             label="Follow the stone trail to the beacon")]
    return graph


def solve(graph,blocked=(),first=None,complete=False):
    nodes=graph["nodes"]
    seals=sorted(k for k in nodes if k.startswith("seal"))
    if not set(blocked)<=set(nodes) or first and first not in seals:
        raise Fault("invalid_route",tr("Unknown exclusion or first seal"),nodes=list(nodes))
    required=len(seals) if complete else graph["required"]
    bits={k:1<<i for i,k in enumerate(seals+["rune","heart"])}
    mask=(1<<len(seals))-1
    adjacency={k:[] for k in nodes}
    for x,y in graph["edges"]:
        cost=distance(nodes[x]["xz"],nodes[y]["xz"])
        adjacency[x].append((y,cost))
        adjacency[y].append((x,cost))
    start=graph["start"]
    queue=[(0.0,start,0,())]
    seen=set()
    while queue:
        length,at,flags,steps=heapq.heappop(queue)
        if at in blocked or (at,flags) in seen:continue
        seen.add((at,flags))
        def push(k,cost,f,kind):
            heapq.heappush(queue,(length+cost,k,f,steps+((kind,k if kind=="walk" else at),)))
        if at=="tower" and flags&bits["heart"] and bin(flags&mask).count("1")>=required:
            steps+=(("interact",at),)
            break
        if at in bits and not flags&bits[at]:
            if (at in seals and (not first or flags&mask or at==first)) or at=="rune" or (at=="heart" and flags&bits["rune"]):
                push(at,0,flags|bits[at],"interact")
        for k,cost in adjacency[at]:push(k,cost,flags,"walk")
        if at=="gate" and bin(flags&mask).count("1")>=graph["required"]:push("exit",1,flags,"passage")
        if at=="exit":push("gate",1,flags,"passage")
    else:
        raise Fault("route_unreachable",tr("Adventure impossible under these constraints"),blocked=list(blocked),expanded=len(seen),required=required)
    # Collapse arrival + use into a single controller action. A walk through
    # the hub must not activate a passage before the player has the seals.
    actions=[];order=[]
    for kind,k in steps:
        node=nodes[k]
        if kind!="walk" and actions and actions[-1].get("mode")=="walk" and actions[-1]["xz"]==node["xz"]:
            actions.pop()
        action=dict(type="traverse",mode="walk" if kind=="walk" else "interact",xz=node["xz"],tolerance_m=.80,max_ticks=4800)
        if kind!="walk":
            action["entity"]=k;order.append(k)
        actions.append(action)
        if kind=="passage" and k=="gate":actions.extend([dict(type="checkpoint"),dict(type="restore")])
    return dict(actions=actions,order=order,expanded=len(seen),estimated_walk_m=round(length-2,1),
                blocked=list(blocked),seals=[k for k in order if k in seals])
