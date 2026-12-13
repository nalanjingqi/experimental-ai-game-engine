"""Multi-modal routes, deterministic biome painting, model sets and export checks."""
from .i18n import tr
import heapq
import json
import math
import random
import hashlib

from . import frames, state, modeling, model_sources, terrain, modules23, workspace
from .state import Fault

def definitions(api):
    enum=lambda *xs:dict(type="string",enum=list(xs))
    array=lambda item,n:dict(type="array",items=item,maxItems=n)
    pos=api.XZ
    mode=enum("walk","ground","climb","glide","swim","interact")
    point=api.obj(dict(xz=pos,mode=mode,entity=api.REQUEST,tolerance_m=dict(type="number",minimum=.2,maximum=2)),("xz",))
    route=dict(layer=dict(type="integer",minimum=-32,maximum=32),start_xz=pos,goal_xz=pos,via=array(point,128),avoid=array(mode,6),
               weather=enum("clear","rain"),max_seconds=dict(type="number",minimum=1,maximum=1200),
               require_variables=array(api.REQUEST,32),checkpoint_return=dict(type="boolean"))
    return {
        "world.route":(tr("Find region entrances and gameplay links. Return planned actions and abilities."),api.proj_obj(route,("goal_xz",))),
        "playtest.explore":(tr("Drive native movement, climbing, gliding and interactions from spawn. Record failures and saves."),api.proj_obj(route,("goal_xz",))),
        "model.module":(tr("Generate an original Blender module with sockets, bounds and detail levels."),
            api.proj_obj(dict(kind=enum("bridge","tower","cypress","boat","pavilion","maple","ring"),style=enum("lagoon","ember"),
                length_m=dict(type="number",minimum=2,maximum=24),lod=dict(type="boolean"),dry_run=dict(type="boolean")),("kind",))),
        "model.batch":(tr("Preview and reimport project sources. Validate hashes and update unlocked instances in one revision."),
            api.proj_obj({**api.COMMON,"source_ids":dict(type="array",minItems=1,maxItems=32,items=api.REQUEST),
                          "preview_sha256":api.TEXT},("source_ids",))),
        "world.biome":(tr("Scatter by slope, height, water, roads and protected areas. Preview first or remove prior brush instances."),
            api.proj_obj({**api.COMMON,"center_xz":pos,"radius_m":dict(type="number",minimum=.5,maximum=256),
                          "count":dict(type="integer",minimum=1,maximum=200),"seed":api.NAT,"brush":api.REQUEST,
                          "max_slope":dict(type="number",minimum=0,maximum=80),"min_height":dict(type="number"),
                          "max_height":dict(type="number"),"max_water_m":dict(type="number",minimum=0),
                          "asset":api.TEXT,"clear":dict(type="boolean"),"protect_ids":array(api.REQUEST,512),
                          "spacing_m":dict(type="number",minimum=.25,maximum=100)},("center_xz","radius_m","brush"))),
        "release.audit":(tr("Inspect dependencies and blockers for local builds and external distribution."),api.proj_obj({}))
    }

def _pos(e):
    x,z=e["at"];a,b,c=e.get("offset_m",[0,0,0]);return [a+x,c+z]

def plan(doc,p):
    player=next((e for e in doc["entities"] if e["kind"] in ("player","traveler")),None)
    if player is None: raise Fault("no_player",tr("No player in scene"))
    spawn=_pos(player);start=p.get("start_xz",spawn);end=p["goal_xz"]
    avoid=set(p.get("avoid",[]))
    weather=p.get("weather",doc.get("environment",{}).get("weather","clear"))
    def available(pt):
        return pt.get("mode","walk") not in avoid and not (pt.get("dry_only") and weather=="rain")
    alternatives=[]
    # A link describes a verified-by-design entrance pair, not a proof that
    # locomotion will succeed in this revision. Real evidence is collected below.
    links=doc.get("travel_links",[])
    if "via" in p:
        path=list(p["via"])
        if not all(map(available,path)):raise Fault("ability_unavailable",tr("Requested route requires a disabled ability"))
    elif links and any(math.dist(l["to"],end)<1 for l in links):
        queue=[(0,0,start,[])];best={};serial=0
        while queue:
            cost,_,at,steps=heapq.heappop(queue)
            key=tuple(at)
            if best.get(key,math.inf)<=cost:continue
            best[key]=cost
            if math.dist(at,end)<1:
                alternatives.append((cost,steps));break
            for link in links:
                if math.dist(at,link["from"])>1 or not all(map(available,link["steps"])):continue
                points=[at]+[v["xz"] for v in link["steps"]]
                if math.dist(points[-1],link["to"])>1:continue
                length=sum(math.dist(a,b) for a,b in zip(points,points[1:]))
                serial+=1
                heapq.heappush(queue,(cost+length+max(0,link.get("cost",0)),serial,link["to"],steps+link["steps"]))
        if not alternatives: raise Fault("conditional_route_unavailable",tr("No link meets weather and ability constraints"),weather=weather,avoid=sorted(avoid))
        path=alternatives[0][1]
    else:
        size=max(16,doc.get("cell_size_m",128))
        def cell(xz):return tuple(math.floor(v/size) for v in xz)
        # Split a long query at tile entrances. Each leg gets an independent
        # native A* budget. Do not guess a walkable surface in a missing tile.
        a,b=cell(start),cell(end)
        surface=set()
        for e in doc["entities"]:
            if e["kind"]!="blank_ground" or e.get("layer",0)!=p.get("layer",0):continue
            x,z=_pos(e);w,d=e.get("terrain",{}).get("size_m",[80,80])
            for i in range(math.floor((x-w/2)/size),math.ceil((x+w/2)/size)):
                for j in range(math.floor((z-d/2)/size),math.ceil((z+d/2)/size)):
                    surface.add((i,j))
        if doc.get("world_id") and (a not in surface or b not in surface):raise Fault("unknown_region",tr("Missing start or destination cell"))
        path=[]
        if a!=b and doc.get("world_id"):
            q=[(0,a,[])];seen=set()
            while q:
                _,c,parts=heapq.heappop(q)
                if c in seen:continue
                seen.add(c)
                if c==b:break
                for u,v in ((1,0),(-1,0),(0,1),(0,-1)):
                    n=(c[0]+u,c[1]+v)
                    if n in surface and n not in seen:
                        heapq.heappush(q,(len(parts)+1+abs(n[0]-b[0])+abs(n[1]-b[1]),n,parts+[n]))
            else:raise Fault("unknown_region",tr("Cell entrances disconnected"))
            for i,(left,right) in enumerate(zip([a]+parts,parts)):
                pt=[(l+r+1)*size/2 for l,r in zip(left,right)]
                path.append({"xz":pt,"mode":"ground"})
    if not path or math.dist(path[-1]["xz"],end)>.1:
        path.append({"xz":end,"mode":"ground"})
    if len(path)>128:raise Fault("route_budget",tr("Route exceeds 128 segments"))
    if not all(map(available,path)):raise Fault("ability_unavailable",tr("Disabled ability required"))
    return dict(start_xz=start,spawn_xz=spawn,goal_xz=end,legs=path,weather=weather,revision=doc["revision"],verified=False)

def explore(doc,p):
    route=plan(doc,p)
    if math.dist(route["spawn_xz"],route["start_xz"])>.2:
        raise Fault("start_mismatch",tr("Playtests must start at player spawn"),spawn=route["spawn_xz"])
    if "weather" in p and p["weather"]!=doc["environment"].get("weather","clear"):
        doc={**doc,"environment":{**doc["environment"],"weather":p["weather"]}}
    cap=int(p.get("max_seconds",300)*60)
    actions=[dict(type="traverse",**pt,max_ticks=60*150,deadline=cap) for pt in route["legs"]]
    if p.get("checkpoint_return"):
        actions.extend([{"type":"checkpoint"},{"type":"wait","seconds":.25},{"type":"restore"}])
    checks=[dict(type="var",var=k,op=">=",value=1) for k in p.get("require_variables",[])]
    try:
        result=frames._playtest_custom(doc,dict(actions=actions,headless=True,assertions=checks),strict_moves=True)
    except Fault as exc:
        report=exc.info.get("report")
        if exc.info["code"]!="playtest_failed" or not report:raise
        from pathlib import Path
        result=json.loads(Path(report).read_bytes())
        result.update(report=report,trajectory=str(Path(report).with_name("trajectory.json")))
    actual=result["action_results"]
    failure=next((a for a in actual if not a.get("ok")),None)
    route["verified"]=bool(result["ok"] and len(actual)==len(actions) and not failure and not any("skipped" in a for a in actual))
    return dict(**route,report=result["report"],trajectory=result["trajectory"],ticks=result["ticks"],
                gameplay=result["gameplay"],transitions=result["region_transitions"],results=actual,
                failure=failure or (None if route["verified"] else result["reason"]))

def _commit(doc,p,ops):
    if not ops:return {"unchanged":True}
    if "base_revision" not in p or not p.get("request_id"):raise Fault("confirmation_missing",tr("Provide base_revision and request_id to write"))
    return state.mutate("scene.apply",dict(request_id=p["request_id"],base_revision=p["base_revision"],operations=ops),
                        base_hash=state.content_hash(doc))

def batch(doc,p):
    """Preview actual divergent instances. Only the scene publication is undoable."""
    from . import world23
    preview=p.get("dry_run",True)
    ids=list(dict.fromkeys(p["source_ids"]))
    request=p.get("request_id")
    if not preview:
        if not request or "preview_sha256" not in p or "base_revision" not in p:
            raise Fault("source_preview_required",tr("Preview the current model and project revision"))
        # Retries use the committed receipt, even if someone has since moved
        # or deleted a source. Never start another Blender job on replay.
        for entry in doc["history"]:
            if entry["request_id"]!=request: continue
            receipt=entry["receipt"]
            prior=receipt.get("model_batch")
            if (not prior or prior["preview_sha256"]!=p["preview_sha256"] or
                prior["revision"]!=p["base_revision"] or ids!=[r["source_id"] for r in prior["sources"]]):
                raise Fault("request_id_conflict",tr("Request ID already used"))
            return dict(**prior,receipt=dict(receipt,replayed=True,current_revision=doc["revision"]))
    size=doc.get("cell_size_m",128)
    rows=[]
    for sid in ids:
        check=model_sources.invoke("model.reimport",dict(source_id=sid,dry_run=True))
        items=[e for e in doc["entities"] if e.get("asset",{}).get("source_id")==sid]
        update=[e for e in items if not e["asset"].get("locked") and
                (check["changed"] or e["asset"]["id"]!=check["asset"] or e["asset"].get("version")!=check["version"])]
        rows.append(dict(source_id=sid,sha256=check["current_sha256"],name=check["name"],
                         version=check["version"],asset=check["asset"],changed=check["changed"],
                         update=[e["id"] for e in update],locked=[e["id"] for e in items if e["asset"].get("locked")],
                         cells=sorted({world23._owner(e,size) for e in update})))
    base=state.content_hash(doc)
    token=state.digest([base,doc["revision"],rows])
    ret=dict(preview_sha256=token,revision=doc["revision"],sources=rows,dry_run=preview)
    if preview:return ret
    if p["preview_sha256"]!=token or p["base_revision"]!=doc["revision"]:
        raise Fault("source_preview_required",tr("Preview the current model and project revision"))
    operations=[]
    for row in rows:
        if not row["update"]:continue
        item=model_sources.invoke("model.reimport",dict(source_id=row["source_id"],expected_sha256=row["sha256"]))
        if item["version"]!=row["version"]+int(row["changed"]):
            raise Fault("model_source_changed",tr("Source version changed. Preview again."),source_id=row["source_id"])
        operations.append(dict(op="replace_model",id=row["update"][0],source_id=row["source_id"],
                               asset=item["asset"],version=item["version"],scope="unlocked"))
    if not operations:
        return dict(**ret,receipt=dict(unchanged=True,revision=doc["revision"],changes=[]))
    # Check every source again after the last conversion, including sources
    # converted earlier in this group. Publishing a stale scene is forbidden.
    for op in operations:
        sid=op["source_id"]
        check=model_sources.invoke("model.reimport",dict(source_id=sid,dry_run=True))
        if check["changed"] or (check["version"],check["asset"])!=(op["version"],op["asset"]):
            raise Fault("model_source_changed",tr("Model changed during reimport"),source_id=sid)
    receipt=state.mutate("scene.apply",dict(request_id=request,base_revision=p["base_revision"],
                         operations=operations,_model_batch=ret),base_hash=base)
    return dict(**ret,receipt=receipt)

def biome(doc,p):
    signature=state.digest({k:v for k,v in p.items() if k!="project"})
    if not p.get("dry_run",True):
        if "base_revision" not in p or not p.get("request_id"):raise Fault("confirmation_missing",tr("Brush commit requires base_revision and request_id"))
        for record in doc["history"]:
            if record["request_id"]!=p["request_id"]:continue
            receipt=record["receipt"]
            previous=receipt.get("biome",{})
            if previous.get("signature")!=signature:raise Fault("request_id_conflict",tr("Request ID already used"))
            return dict(**previous["result"],receipt=dict(receipt,replayed=True,current_revision=doc["revision"]))
        if p["base_revision"]!=doc["revision"]:raise Fault("revision_conflict",tr("Brush revision is stale"),current_revision=doc["revision"])
    label="brush."+state.digest(p["brush"])[:10]
    rand=random.Random(state.digest([p.get("seed",doc["seed"]),p["brush"]]))
    center=p["center_xz"];r=p["radius_m"];spacing=p.get("spacing_m",2)
    guard=set(p.get("protect_ids",[]));existing={e["id"] for e in doc["entities"]}
    keep=[];steps=[];roads=[];water=[];zones=[];points=[]
    for e in doc["entities"]:
        tags=e.get("tags",[])
        at=_pos(e)
        if e["kind"]=="path":
            road=e["path"];roads.append((road["points_xz"],road["width_m"]*.5+spacing));continue
        if e["kind"]=="blank_ground":continue
        if any(c["type"]=="water_volume" for c in e.get("components",[])):
            w,h,d=e.get("primitive",{}).get("size_m",[2,0,2]);water.append((at,w/2,d/2))
        protected=e["id"] in guard or set(tags).intersection({"protected","manual","landmark"}) or e.get("asset",{}).get("locked")
        if protected:zones.append((at,max(spacing,4)))
        if math.dist(at,center)>r+spacing:continue
        if p.get("clear") and label in tags and math.dist(at,center)<=r and not protected and not e.get("offset_m") and not e.get("parent"):
            steps.append(dict(op="scene.apply",operations=[dict(op="remove_entity",id=e["id"])]))
        else:keep.append(at)
    if not p.get("clear"):
        soil={"entities":[e for e in doc["entities"] if e["kind"]=="blank_ground"],"layout":doc.get("layout")}
        for i in range(p.get("count",24)*18):
            a=rand.uniform(0,math.tau);d=r*math.sqrt(rand.random())
            x,z=at=[round(center[0]+d*math.cos(a),3),round(center[1]+d*math.sin(a),3)]
            if any(math.dist(q,at)<distance for q,distance in zones) or any(math.dist(q,at)<spacing for q in keep):continue
            if any(terrain._closest_on_polyline(x,z,line)[0]<width for line,width in roads):continue
            wet=min([math.hypot(max(0,abs(x-u)-w),max(0,abs(z-v)-b)) for (u,v),w,b in water] or [math.inf])
            if wet<=0 or wet>p.get("max_water_m",math.inf):continue
            if doc.get("world_id") and not any(all(abs(v-c)<=s/2 for v,c,s in zip(at,_pos(e),e.get("terrain",{}).get("size_m",[80,80]))) for e in soil["entities"]):continue
            y=terrain.scene_ground_y(soil,x,z)
            if not p.get("min_height",-1e6)<=y<=p.get("max_height",1e6):continue
            if terrain.scene_ground_normal(soil,x,z)[1]>p.get("max_slope",37):continue
            eid=label+"."+state.digest(at)[:10]
            if eid in existing:continue
            props=dict(id=eid,at_xz=at,tags=[label,"ecology"],collision="none",rotation_deg=[0,rand.uniform(-180,180),0])
            if "asset" in p:
                scale=round(rand.uniform(.6,1.4),2)
                steps.append(dict(op="asset.place",asset=p["asset"],scale=[scale]*3,**props))
            else:
                op=dict(op="add_primitive",shape="sphere",radius_m=rand.uniform(.35,.95),scale=[1,.72,1],
                        material=dict(base_color=rand.choice(["#517948","#648B49","#A2B659"])),**props)
                steps.append(dict(op="scene.apply",operations=[op]))
            points.append([x,y,z]);keep.append(at)
            if len(steps)>=p.get("count",24):break
    out=dict(revision=doc["revision"],brush_tag=label,points=points,affected=len(steps),dry_run=p.get("dry_run",True))
    if steps and not out["dry_run"]:
        if all(step["op"]=="scene.apply" for step in steps):
            steps=[dict(op="scene.apply",operations=[s["operations"][0] for s in steps])]
        out["receipt"]=state.mutate("scene.transaction",dict(base_revision=p["base_revision"],request_id=p["request_id"],steps=steps,
            _biome=dict(signature=signature,result=dict(out))),base_hash=state.content_hash(doc))
    return out

def readiness(doc):
    from .distribution import resolve_assets
    deps=resolve_assets(doc);sources=model_sources.manifest(doc)
    blockers=[];manifest=[]
    for key,path in sorted(deps.items()):
        manifest.append(dict(file=key,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),size=path.stat().st_size))
        if not key.startswith("Models/"):blockers.append(dict(file=key,reason="library_license_unverified"))
    for row in sources["items"]:
        if row.get("rights") not in ("owned","licensed") or not row.get("license") or not row.get("origin"):
            blockers.append(dict(asset=row.get("asset"),reason="model_provenance_missing"))
    return dict(format="venus.preflight/1",local_ready=True,scene_sha256=state.content_hash(doc),dependencies=manifest,
                assets_cleared=not blockers,external_ready=False,blockers=blockers+[dict(reason="developer_id_and_notarization_required")])

def dispatch(name,params):
    if name=="model.module":return modules23.generate(params)
    doc=state.load()
    if name=="release.audit":return readiness(doc)
    if "layer" in params:
        layer=params["layer"]
        doc={**doc,"surface_layer":layer,"entities":[e for e in doc["entities"] if e.get("layer",0)==layer or e["kind"] in ("player","traveler")]}
        if not any(e["kind"]=="blank_ground" for e in doc["entities"]):raise Fault("unknown_region",tr("No ground on this floor"))
    return {"world.route":plan,"playtest.explore":explore,"model.batch":batch,"world.biome":biome}[name](doc,params)
