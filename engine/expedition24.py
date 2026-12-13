"""2.4 workbench, CLI and MCP entry points. No network or model credentials."""
from .i18n import tr
import copy
import json
import math
from pathlib import Path
import os
import tempfile

from . import frames, islands24, pages24, routes24, state, terrain, workspace, world23
from .state import Fault


def definitions(api):
    def number(lo,hi):return dict(type="integer",minimum=lo,maximum=hi)
    cfg=dict(brief=dict(type="string",minLength=1,maxLength=1600),seed=number(0,2147483647),
        style=dict(type="string",enum=["tide","autumn","moon"]),shrines=number(2,4),required=number(1,4),
        radius_m=number(36,92),anchors=dict(type="array",maxItems=6,items=api.obj(
            dict(id=api.TEXT,xz=api.XZ),("id","xz"))))
    route=dict(first=api.TEXT,blocked=dict(type="array",items=api.TEXT,maxItems=12),complete=dict(type="boolean"))
    return {
        "adventure.plan":(tr("Plan islands, quests and routes from a brief, seed and anchors for port, tower and seal1 to seal4."),api.proj_obj(cfg)),
        "adventure.create":(tr("Create a two-level world with editable Blender assets and nonlinear quests. Verify completion and saves before writing to an unused path."),
            api.proj_obj(dict(cfg,directory=api.TEXT,name=dict(type="string",minLength=1,maxLength=80)),("directory",))),
        "adventure.route":(tr("Plan native movement and interactions using quest dependencies and exclusions."),api.proj_obj(route)),
        "adventure.verify":(tr("Play the route. Verify floor transitions, saves, variables, triggers and outcome. Return trace and failed actions."),api.proj_obj(dict(route,output=api.TEXT))),
        "world.layers":(tr("Inspect floors, entrances, return routes and on-demand export size."),api.proj_obj({})),
        "model.snap":(tr("Align sockets on two static models on the same floor. Preview offset and scene.apply operations by default."),
            api.proj_obj(dict(moving=api.TEXT,target=api.TEXT,moving_socket=number(0,255),target_socket=number(0,255)),
                         ("moving","target","moving_socket","target_socket"))),
    }


def validate_passages(doc):
    passages=doc.get("passages",[])
    if not passages:return
    rows={e["id"]:e for e in doc["entities"]}
    levels={e.get("layer",0) for e in rows.values() if e["kind"]=="blank_ground"}
    variables=doc.get("gameplay",{}).get("variables",{})
    used=set()
    start=doc.get("surface_layer",0)
    if start not in levels or not any(e["kind"]=="player" for e in rows.values()):
        raise Fault("invalid_passage",tr("Multi-floor worlds need a player and starting terrain"))
    links=[]
    for gate in passages:
        name=gate["entity"]
        row=rows.get(name)
        src,dest=gate["from_layer"],gate["to_layer"]
        if not row or name in used or row.get("layer",0)!=src or dest==src or not {src,dest}<=levels:
            raise Fault("invalid_passage",tr("Entrance missing, duplicated or on wrong floor"),entity=name)
        if not any(c.get("type")=="interactable" and not c.get("once") for c in row.get("components",[])):
            raise Fault("invalid_passage",tr("Use a repeatable interaction for entrances"),entity=name)
        if set(gate["requires"])-variables.keys():
            raise Fault("invalid_passage",tr("Unknown gate variable"),entity=name)
        x,y,z=gate["landing"]
        def covers(e):
            dx,_,dz=e.get("offset_m",[0,0,0])
            w,d=e.get("terrain",{}).get("size_m",[80,80])
            return abs(x-e["at"][0]-dx)<w/2+.001 and abs(z-e["at"][1]-dz)<d/2+.001
        if not any(covers(e) for e in rows.values() if e["kind"]=="blank_ground" and e.get("layer",0)==dest):
            raise Fault("unsafe_landing",tr("Landing outside terrain"),entity=name)
        ground=terrain.scene_ground_y(doc,x,z,dest)
        if not -.02<=y-ground<=1.5:raise Fault("unsafe_landing",tr("Landing does not match target ground"),entity=name,ground_m=ground)
        links.append((src,dest));used.add(name)
    for pairs in (links,[(b,a) for a,b in links]):
        reachable={start}
        for _ in levels:
            reachable.update(b for a,b in pairs if a in reachable)
        if any(a not in reachable or b not in reachable for a,b in pairs):
            raise Fault("passage_stranded",tr("Add return paths for isolated or one-way passages"))
    for e in rows.values():
        parent=rows.get(e.get("parent"))
        if parent and parent.get("layer",0)!=e.get("layer",0):
            raise Fault("cross_layer_parent",tr("Parent and child must share a floor"),entity=e["id"])


def layers(doc):
    validate_passages(doc)
    table={}
    for e in doc["entities"]:
        level=e.get("layer",0)
        row=table.setdefault(level,dict(layer=level,entities=0,terrain=0,landmarks=0))
        row["entities"]+=1
        row["terrain"]+=int(e["kind"]=="blank_ground")
        row["landmarks"]+=int("landmark" in e["tags"])
    return dict(levels=[table[k] for k in sorted(table,reverse=True)],surface_layer=doc.get("surface_layer",0),
                passages=doc.get("passages",[]),streaming=pages24.split(doc)[1])


def snap(doc,p):
    rows={e["id"]:e for e in doc["entities"]}
    def socket(role):
        item=rows.get(p[role]);index=p[role+"_socket"]
        if not item or item["kind"]!="library" or item.get("parent") or item.get("physics",{}).get("body","static")!="static":
            raise Fault("invalid_socket",tr("Choose independent static modules"),id=p[role])
        points=item.get("module",{}).get("sockets_m",[])
        if index>=len(points) or not state.valid_vec3(points[index]):
            raise Fault("invalid_socket",tr("Socket missing"),id=item["id"],sockets=len(points))
        offset=item.get("offset_m",[0,0,0])
        at=item["at"];level=item.get("layer",0)
        ground=item["at_y"] if "at_y" in item else terrain.scene_ground_y(doc,*at,level)
        pos=[at[0],ground,at[1]]
        rotation=item.get("rotation_deg",[0,item.get("yaw",0),0])
        if rotation[0] or rotation[2]:raise Fault("invalid_socket",tr("Rotate modules around the vertical axis"))
        yaw=math.radians(rotation[1])
        x,y,z=[a*b for a,b in zip(points[index],item.get("scale",[1]*3))]
        delta=[x*math.cos(yaw)+z*math.sin(yaw),y,z*math.cos(yaw)-x*math.sin(yaw)]
        return [a+b+c for a,b,c in zip(pos,offset,delta)],level
    src,a=socket("moving");dst,b=socket("target")
    if a!=b or p["moving"]==p["target"]:raise Fault("invalid_socket",tr("Choose distinct modules on the same floor"))
    delta=[round(x-y,7) for x,y in zip(dst,src)]
    ops=[] if not any(delta) else [dict(op="translate",space="world",id=p["moving"],delta_m=delta)]
    if ops:state.apply_changes(copy.deepcopy(doc),ops)
    return dict(base_revision=doc["revision"],operations=ops,delta_m=delta,from_xyz=src,to_xyz=dst,layer=a)


def route(doc,p):
    g=copy.deepcopy(doc.get("adventure"))
    if not g or g.get("format")!="venus.adventure/1":
        raise Fault("adventure_missing",tr("Create an expedition first"))
    validate_passages(doc)
    rows={e["id"]:e for e in doc["entities"]}
    for key,n in g["nodes"].items():
        e=rows.get("actor.player" if key=="port" else key)
        if not e or e.get("layer",0)!=n["layer"]:raise Fault("stale_node",tr("Quest landmark missing or on wrong floor"),node=key)
        dx,_,dz=e.get("offset_m",[0,0,0])
        n["xz"]=[e["at"][0]+dx,e["at"][1]+dz]
    if {r["entity"] for r in doc.get("passages",[])}!={"gate","exit"}:
        raise Fault("stale_passages",tr("Adventure entrances or exits changed"))
    return routes24.solve(g,p.get("blocked",()),p.get("first"),p.get("complete",False))


def verify(doc,p):
    walk=route(doc,p)
    assertions=[dict(type="var",var=k,value=1) for k in walk["seals"]+["ready","rune","heart","dawn"]]
    assertions.extend(dict(type="entity",entity="light."+k,visible=True) for k in walk["seals"]+["gate","tower"])
    assertions.extend([dict(type="var",var="tones",value=len(walk["seals"])),dict(type="game_status",value="won")])
    opts=dict(actions=walk["actions"],assertions=assertions,headless=True)
    if "output" in p:opts["output"]=p["output"]
    r=frames._playtest_custom(doc,opts,strict_moves=True)
    results=r["action_results"]
    if (len(results)!=len(walk["actions"]) or any(not a.get("ok") or a.get("skipped") for a in results)
        or [(e["from"],e["to"]) for e in r.get("passages",[])]!=[(0,-1),(-1,0)] or r.get("surface_layer")!=0
        or [a.get("interaction") for a in results if a.get("mode")=="interact"]!=walk["order"]
        or r["distance_m"]<walk["estimated_walk_m"]*.8):
        raise Fault("incomplete_evidence",tr("Actions, floor or distance differ from plan"),report=r["report"])
    return dict(verified=True,order=walk["order"],actions=len(results),assertions=len(assertions),
                **{k:r[k] for k in ("passages","report","trajectory","distance_m","duration_s","ticks","content_sha256","runtime_sha256")})


def create(p):
    target=Path(p["directory"]).expanduser().absolute()
    if target.exists() or target.is_symlink():raise Fault("project_exists",tr("Target exists. Project unchanged."),path=str(target))
    graph=routes24.plan(p)
    title=p.get("name",target.name).strip()
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent,prefix=".adventure-") as tmp:
        stage=Path(tmp)/"project"
        workspace.create(stage,title,"sandbox")
        with workspace.use_project(stage):
            doc=islands24.compile_world(graph,title)
            validate_passages(doc)
            workspace.SOURCE.write_text(json.dumps(doc,ensure_ascii=False,allow_nan=False))
            meta=world23.enable(64)
            doc=state.load()
            data=layers(doc)
            try:
                proof=verify(doc,dict(output=str(stage/"Proof")))
            except Fault as ex:
                detail={k:v for k,v in ex.info.items() if k in ("failed_assertions","failed_actions","reason","code")}
                raise Fault("creation_failed",tr("World retest failed. Creation canceled."),diagnosis=detail) from ex
            for key in ("report","trajectory"):proof[key]=str(target/"Proof"/Path(proof[key]).name)
            (stage/"Proof"/"adventure.json").write_text(json.dumps(dict(plan=graph,route=route(doc,{})),
                                                         ensure_ascii=False,indent=2))
        if target.exists() or target.is_symlink():raise Fault("project_exists",tr("Destination taken during creation"))
        os.rename(stage,target)
    return dict(project=str(target/"Venus.venus"),seed=graph["seed"],style=graph["style"],proof=proof,
                world_id=meta["world_id"],entities=meta["entity_count"],cells=meta["cells"],**data)


def dispatch(name,params):
    if name=="adventure.plan":
        g=routes24.plan(params)
        return dict(plan=g,route=routes24.solve(g))
    if name=="adventure.create":return create(params)
    doc=state.load()
    if name=="world.layers":return layers(doc)
    if doc.get("adventure",{}).get("story") and name in ("adventure.route","adventure.verify"):
        from . import story25
        if params.get("first") or params.get("complete"):
            raise Fault("story_options",tr("Specify an ending using story.route"))
        return (story25.route if name=="adventure.route" else story25.verify)(doc,params)
    return {"adventure.route":route,"adventure.verify":verify,"model.snap":snap}[name](doc,params)
