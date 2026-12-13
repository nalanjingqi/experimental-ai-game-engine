"""Finite-state quest analysis and weighted traversal over authored world roads."""
from .i18n import tr
import heapq
import re
from collections import defaultdict, deque

from . import routes24
from .state import Fault, digest


def preset(name):
    rows=[]
    def step(key,site,title,hint,needs=(),blocks=(),ending=None):
        r=dict(id=key,site=site,title=title,hint=hint,requires=list(needs),excludes=list(blocks))
        if ending:r["ending"]=ending
        rows.append(r)
    step("letter","seal1","Take the unsigned letter","Find the road key at Wind Terrace")
    step("key","seal2","Take the brass key","Enter the central stone gate. Choose a reply below.",["letter"])
    many=name=="echoes"
    paths=[
        ("dawn","rune","Gold Chord · Send news","Return to the surface and deliver the letter to the north beacon","Mountain Mail","Morning bells crossed the ridge. The keeper knew everyone was safe."),
        ("rain","heart","Blue Stone · Ask for rain","Return to Pine Station and find the ranger","Rain in the Pines","Rain swept through the pines. The old well filled again.")]
    if many:
        paths.append(("wind","seal4","Wind Chime · Find the missing","Follow the old road north and ring the chime at the beacon","Where the Wind Goes","A third chime sounded in the distance. The caravan was coming home."))
    for key,site,title,hint,_,_ in paths:
        step(key,site,title,hint,["key"],[p[0] for p in paths if p[0]!=key])
    for key,_,_,_,title,msg in paths:
        step("end_"+key,"seal3" if key=="rain" else "tower",title,"Delivered",[key],ending=msg)
    for row in rows:
        if row["id"]=="rain":row["weather"]="rain"
        elif row["id"]=="dawn":row["weather"]="clear"
    if many:rows[1]["hint"]="Choose the mountain chime or the chord or stone below"
    return dict(start="Visit Deer Station. Press E to collect a letter.",gate=["key"],steps=rows)


def validate(story,nodes):
    steps=story["steps"]
    ids={r["id"] for r in steps}
    if len(ids)!=len(steps) or not all(re.fullmatch(r"[a-z][a-z0-9_]{0,30}",key) for key in ids):
        raise Fault("story_id",tr("Use unique quest IDs up to 31 characters starting with a lowercase letter. Use letters, digits and underscores."))
    sites=set(nodes)-{"port","gate","exit"}
    def refs(values,label):
        if len(values)!=len(set(values)) or not set(values)<=ids:
            raise Fault("story_reference",tr("Duplicate or missing dependency"),step=label,references=values,available=sorted(ids))
    refs(story["gate"],"gate")
    if not story["start"].strip():raise Fault("story_text",tr("Starting quest required"))
    ends=[]
    for row in steps:
        k=row["id"]
        if row["site"] not in sites:
            raise Fault("story_site",tr("Quest site missing or occupied by gate"),step=k,sites=sorted(sites))
        for field in ("title","hint","ending"):
            if field in row and not row[field].strip():
                raise Fault("story_text",tr("Quest text required"),step=k,field=field)
        if "ending" in row:ends.append(k)
        required=row.get("requires",[])
        excludes=row.get("excludes",[])
        refs(required+excludes,k)
        if k in required+excludes:raise Fault("story_cycle",tr("Quest cannot reference itself"),step=k)
    if not 1<=len(ends)<=4:raise Fault("story_endings",tr("Set one to four endings"),count=len(ends))
    remaining={r["id"]:set(r.get("requires",())) for r in steps}
    while remaining:
        free={k for k,req in remaining.items() if not req}
        if not free:raise Fault("story_cycle",tr("Cyclic quest dependencies"),steps=sorted(remaining))
        remaining={k:req-free for k,req in remaining.items() if k not in free}


def key(story):
    # Copy edits don't change save compatibility. Branch predicates and sites do.
    return digest([sorted(story["gate"]),sorted((r["id"],r["site"],sorted(r.get("requires",[])),
                  sorted(r.get("excludes",[])),"ending" in r,r.get("weather")) for r in story["steps"])])


def analyze(graph,blocked=()):
    """Dijkstra on (location, completed mask), then reverse reachability from wins.

    Each action at a site must be unambiguous, including after setting a flag
    during a single native on_interact event. No assumption that all tasks lead
    to the same ending. Blocked runs intentionally allow lost branches.
    """
    story=graph["story"]
    nodes=graph["nodes"]
    validate(story,nodes)
    bans=set(blocked)
    if bans-set(nodes) or "port" in bans:
        raise Fault("invalid_route",tr("Invalid site exclusion"),blocked=sorted(bans),nodes=sorted(nodes))
    rows=story["steps"]
    flags={row["id"]:1<<i for i,row in enumerate(rows)}
    def mask(keys):return sum(flags[k] for k in keys)
    gate=mask(story["gate"])
    locations=defaultdict(list)
    for r in rows:
        locations[r["site"]].append((r,mask(r.get("requires",())),flags[r["id"]]|mask(r.get("excludes",()))))
    adjacency={k:[] for k in nodes}
    for a,b in graph["edges"]:
        d=routes24.distance(nodes[a]["xz"],nodes[b]["xz"])
        adjacency[a].append((b,d));adjacency[b].append((a,d))
    doors={p["entity"]:p for p in graph["passages"]}
    transit={k:(d["peer"],mask([v[2:] for v in d["requires"]])) for k,d in doors.items()} if graph.get("atlas") else {
        "gate":("exit",gate),"exit":("gate",0)}
    traversed=set()
    origin=("port",0)
    todo=[(0.,origin)]
    dist={origin:0.}
    reverse=defaultdict(set)
    parent={}
    wins={}
    fired=set()
    arcs=0
    while todo:
        cost,current=heapq.heappop(todo)
        if dist[current]<cost:continue
        site,owned=current
        def add(dest,bits,weight,action):
            nonlocal arcs
            if dest in bans:return
            new=(dest,bits)
            arcs+=1
            reverse[new].add(current)
            candidate=cost+weight
            if candidate<dist.get(new,float("inf")):
                dist[new]=candidate
                heapq.heappush(todo,(candidate,new))
                parent[new]=(current,action)
        for dest,d in adjacency[site]:
            add(dest,owned,d,("walk",dest))
        if len(dist)>120000:
            raise Fault("story_budget",tr("Too many states. Tighten branch conditions."),states=len(dist))
        if site in transit and owned&transit[site][1]==transit[site][1]:
            dest=transit[site][0]
            traversed.add(site)
            x,_,z=doors[site]["landing"]
            add(dest,owned,routes24.distance([x,z],nodes[dest]["xz"]),("passage",site))
        candidates=locations[site]
        enabled=[i for i,(_,req,deny) in enumerate(candidates) if owned&req==req and not owned&deny]
        if not enabled:continue
        pos=enabled[0]
        r=candidates[pos][0]
        bits=owned|flags[r["id"]]
        if len(enabled)>1 or any(bits&req==req and not bits&deny for _,req,deny in candidates):
            raise Fault("story_ambiguous",tr("Multiple quests can trigger together. Add exclusions."),
                        site=site,completed=[k for k,v in flags.items() if owned&v])
        fired.add(r["id"])
        if "ending" in r:
            wins.setdefault(r["id"],[]).append(current)
            arcs+=1
        else:
            add(site,bits,0.,("step",r["id"]))
    if not bans:
        missing=sorted(set(flags)-fired)
        if missing:raise Fault("story_unreachable",tr("Unreachable quest. Check floors, gates and exclusions."),steps=missing)
        if graph.get("atlas"):
            missing=sorted((set(nodes)-{k for k,_ in dist}) | (set(doors)-traversed))
            if missing:raise Fault("atlas_unreachable",tr("Unreachable site or permanently closed gate"),sites=missing)
        safe={point for points in wins.values() for point in points}
        queue=deque(safe)
        while queue:
            for prev in reverse[queue.popleft()]:
                if prev not in safe:safe.add(prev);queue.append(prev)
        if len(safe)!=len(dist):
            site,bits=min(set(dist)-safe,key=lambda s:(dist[s],s))
            raise Fault("story_dead_end",tr("A choice prevents every ending"),site=site,
                        completed=[k for k,v in flags.items() if bits&v],stranded_states=len(dist)-len(safe))
    if not wins:raise Fault("route_unreachable",tr("Site exclusions block all endings"),blocked=sorted(bans))
    routes=[]
    for row in rows:
        ending=row["id"]
        if ending not in wins:continue
        final=wins[ending][0]
        here=final;path=[("step",ending)]
        while here!=origin:
            here,action=parent[here];path.append(action)
        path.reverse()
        routes.append(itinerary(graph,path,ending,dist[final]))
    return dict(states=len(dist),transitions=arcs,reachable_tasks=len(fired),endings=routes,blocked=sorted(bans))


def itinerary(graph,path,ending,length):
    rows={r["id"]:r for r in graph["story"]["steps"]}
    actions=[];order=[];steps=[]
    def go(site,use=False):
        point=graph["nodes"][site]["xz"]
        if use and actions and actions[-1].get("mode")=="walk" and actions[-1]["xz"]==point:
            actions.pop()
        act=dict(type="traverse",mode="interact" if use else "walk",xz=point,tolerance_m=.8,max_ticks=4800)
        if use:act["entity"]=site;order.append(site)
        actions.append(act)
    saved=False
    for kind,k in path:
        if kind=="walk":go(k)
        elif kind=="step":
            steps.append(k);go(rows[k]["site"],True)
            # Restore within the chosen branch, not just before the decision.
            if rows[k].get("excludes") and "ending" not in rows[k]:
                actions.extend([dict(type="checkpoint"),dict(type="restore")]);saved=True
        else:
            go(k,True)
            if k=="gate" or (graph.get("atlas") and not saved):
                actions.extend([dict(type="checkpoint"),dict(type="restore")]);saved=True
            if graph.get("atlas"):
                go(next(p["peer"] for p in graph["passages"] if p["entity"]==k))
            else:go("exit" if k=="gate" else "gate")
    if not saved:actions[0:0]=[dict(type="checkpoint"),dict(type="restore")]
    return dict(id=ending,title=rows[ending]["title"],message=rows[ending]["ending"],actions=actions,
                estimated_walk_m=round(length,1),order=order,steps=steps,titles=[rows[k]["title"] for k in steps])
