"""Branching story tools shared by the editor, CLI and MCP."""
from .i18n import tr
import copy
import json
import os
from pathlib import Path
import tempfile
import uuid

from . import expedition24, frames, islands24, state, story_graph25, story_world25, workspace, world23
from .state import Fault


def definitions(api):
    def text(n):return dict(type="string",minLength=1,maxLength=n)
    ids=dict(type="array",items=text(31),maxItems=12)
    step=api.obj(dict(id=text(31),site=text(30),title=text(64),hint=text(160),ending=text(220),weather=dict(type="string",enum=["rain","clear"]),requires=ids,excludes=ids),
                 ("id","site","title","hint"))
    story=api.obj(dict(start=text(160),gate=ids,steps=dict(type="array",minItems=1,maxItems=12,items=step)),
                  ("start","gate","steps"))
    cfg=dict(expedition24.definitions(api)["adventure.plan"][1]["properties"])
    for key in ("required","project"):cfg.pop(key)
    cfg.update(story=story,preset=dict(type="string",enum=["letters","echoes"]))
    route=dict(ending=text(31),blocked=ids)
    change=dict(api.COMMON,story=story,expected_sha256=api.TEXT,client_id=api.REQUEST)
    change["dry_run"]=dict(type="boolean",default=True)
    return {
        "story.plan":(tr("Plan valley quests. Check dependencies, exclusions, dead ends and shortest routes. Customize with story."),
                      api.proj_obj(cfg)),
        "story.create":(tr("Create an editable story project in a new folder after native ending and save tests."),
                        api.proj_obj(dict(cfg,directory=api.TEXT,name=text(80)),("directory",))),
        "story.inspect":(tr("Inspect current quests, landmarks, rule consistency, reachable states and endings."),api.proj_obj({})),
        "story.route":(tr("Plan controller actions by ending ID and sites to avoid."),api.proj_obj(route)),
        "story.verify":(tr("Test all endings or one ending. Verify variables, exclusions, passages, save recovery and text."),
                        api.proj_obj(dict(route,output=api.TEXT))),
        "story.revise":(tr("Revise the story in place. Test all endings. Commit with dry_run=false and preview hash."),
                        api.proj_obj(change,("request_id","base_revision","story"))),
    }


def live(doc):
    graph=copy.deepcopy(doc.get("adventure",{}))
    if not graph.get("story"):raise Fault("story_missing",tr("Create or open a branching story"))
    if graph.get("atlas"):
        from .atlas30 import live as current
        return current(doc)
    expedition24.validate_passages(doc)
    spec=graph["story"]
    gates={r["entity"]:r for r in doc.get("passages",[])}
    if (set(gates)!={"gate","exit"} or gates["gate"]["requires"]!=["q_"+k for k in spec["gate"]]
        or gates["exit"]["requires"] or gates["gate"]["to_layer"]!=-1 or gates["exit"]["to_layer"]!=0):
        raise Fault("story_passages",tr("Restore gate conditions to match quests"))
    if graph.get("story_key")!=story_graph25.key(spec) or state.digest(doc.get("gameplay"))!=state.digest(story_world25.gameplay(spec)):
        raise Fault("story_modified",tr("Review or revert separately edited rules before applying the old quest graph."))
    graph["passages"]=copy.deepcopy(doc["passages"])
    rows={e["id"]:e for e in doc["entities"]}
    for k,n in graph["nodes"].items():
        e=rows.get(k if k!="port" else "actor.player")
        if not e or e.get("layer",0)!=n["layer"] or e.get("parent"):
            raise Fault("stale_node",tr("Landmark missing, moved floors or parented"),node=k)
        if k!="port" and (not e.get("visible",True) or
                           not any(c["type"]=="interactable" and not c.get("once") for c in e.get("components",[]))):
            raise Fault("story_interaction",tr("Landmark needs repeatable interaction"),node=k)
        dx,_,dz=e.get("offset_m",[0,0,0])
        n["xz"]=[e["at"][0]+dx,e["at"][1]+dz]
    return graph


def analyze(doc,params):
    graph=live(doc)
    info=story_graph25.analyze(graph,params.get("blocked",()))
    if "ending" in params:
        selected=[r for r in info["endings"] if r["id"]==params["ending"]]
        if not selected:
            raise Fault("story_ending_unavailable",tr("No matching ending"),ending=params["ending"],
                        available=[r["id"] for r in info["endings"]])
        info["endings"]=selected
    return dict(info,story=graph["story"],nodes=graph["nodes"],base_revision=doc["revision"])


def route(doc,params):
    return min(analyze(doc,params)["endings"],key=lambda row:row["estimated_walk_m"])


def assertions(graph,walk):
    flags=set(walk["steps"])
    return ([dict(type="var",var="q_"+s["id"],value=int(s["id"] in flags)) for s in graph["story"]["steps"]]
            +[dict(type="var",var="letters",value=len(flags)),dict(type="var",var="finished",value=1),
              dict(type="game_status",value="won")])


def check_result(graph,walk,result):
    path=result["action_results"]
    moves=[row.get("interaction") for row in path if row.get("mode")=="interact"]
    doors=[k for k in walk["order"] if k in {p["entity"] for p in graph["passages"]}]
    actual=[row["entity"] for row in result.get("passages",[])]
    game=result["gameplay"]
    rules=game.get("fired_rules",{})
    final=graph["nodes"][walk["order"][-1]]
    if (not result["ok"] or len(path)!=len(walk["actions"]) or not all(r.get("ok") and not r.get("skipped") for r in path)
        or moves!=walk["order"] or actual!=doors or result["surface_layer"]!=final["layer"]
        or game["status_message"]!=walk["message"] or game["game_status"]!="won"
        or [e["id"] for e in result["story_trace"]]!=walk["steps"]
        or rules!={"story."+key:1 for key in walk["steps"]}
        or result["distance_m"]<.80*walk["estimated_walk_m"]):
        raise Fault("story_evidence",tr("Playtest differs from quest graph"),ending=walk["id"],interactions=moves,passages=actual,
                    rules=rules,message_seen=game["status_message"],distance_m=result["distance_m"])


def verify(doc,params):
    info=analyze(doc,params)
    graph=doc["adventure"]
    folder=Path(params.get("output",workspace.ROOT/".venus"/"stories"/uuid.uuid4().hex)).expanduser().absolute()
    if folder.exists() or folder.is_symlink():raise Fault("frame_exists",tr("Use a new folder for playtest logs"),output=str(folder))
    proofs=[]
    for walk in info["endings"]:
        end=walk["id"]
        opts=dict(actions=walk["actions"],assertions=assertions(graph,walk),headless=True,output=str(folder/end))
        try:
            r=frames._playtest_custom(doc,opts,strict_moves=True)
            check_result(graph,walk,r)
        except Fault as ex:
            raise Fault("story_failed",tr("Ending failed. Changes withheld."),ending=end,reason=ex.info["code"],
                        diagnosis={k:v for k,v in ex.info.items() if k not in ("gameplay","report","code")}) from ex
        proofs.append(dict(ending=end,title=walk["title"],actions=len(r["action_results"]),assertions=len(opts["assertions"]),
                           steps=walk["steps"],order=walk["order"],restores=sum(a["type"]=="restore" for a in walk["actions"]),
                           **{k:r[k] for k in ("report","trajectory","distance_m","duration_s","ticks","content_sha256",
                                               "runtime_sha256","passages","weather","story_trace")}))
    return dict(verified=True,states=info["states"],transitions=info["transitions"],proofs=proofs,
                base_revision=doc["revision"],content_sha256=state.content_hash(doc))


def create(params,planner=story_world25.plan,compiler=islands24.compile_world):
    target=Path(params["directory"]).expanduser().absolute()
    def check_free():
        if target.exists() or target.is_symlink():raise Fault("project_exists",tr("Destination exists. Project unchanged."),path=str(target))
    check_free()
    graph=planner(params)
    info=story_graph25.analyze(graph)
    title=params.get("name",target.name).strip()
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent,prefix=".story-") as tmp:
        stage=Path(tmp)/"project"
        workspace.create(stage,title,"sandbox")
        with workspace.use_project(stage):
            doc=compiler(graph,title)
            expedition24.validate_passages(doc)
            workspace.SOURCE.write_text(json.dumps(doc,ensure_ascii=False,allow_nan=False))
            meta=world23.enable(64)
            doc=state.load()
            result=verify(doc,dict(output=str(stage/"Proof")))
            for proof in result["proofs"]:
                for k in ("report","trajectory"):proof[k]=str(target/Path(proof[k]).relative_to(stage.resolve()))
            (stage/"Proof"/"story.json").write_text(json.dumps(dict(plan=graph,analysis=info),ensure_ascii=False,indent=2))
            (stage/"Proof"/"verification.json").write_text(json.dumps(result,ensure_ascii=False,indent=2))
        check_free()
        os.rename(stage,target)
    return dict(result,project=str(target/"Venus.venus"),seed=graph["seed"],style=graph["style"],
                world_id=meta["world_id"],entities=meta["entity_count"],cells=meta["cells"])


def rewrite(doc,story):
    if doc.get("adventure",{}).get("atlas"):raise Fault("atlas_story",tr("Use atlas.revise for multi-region stories"))
    live(doc)  # Reject an attempt to overwrite an unrelated gameplay edit.
    graph=copy.deepcopy(doc["adventure"])
    graph["passages"]=copy.deepcopy(doc["passages"])
    story_world25.configure(graph,story)
    story_graph25.analyze(graph)
    changes=[]
    for field,value in (("adventure",graph),("gameplay",story_world25.gameplay(story)),("passages",graph["passages"])):
        if value!=doc[field]:changes.extend(state.asset_change(doc,"$"+field,"$"+field,value))
    if not changes:raise Fault("no_change",tr("Quests unchanged"))
    return changes


def revise(params,method="story.revise",apply=None):
    # Rehearse outside the write lock. At commit the world writer checks the
    # base revision, access rights and the exact hash of this tested snapshot.
    if not world23.enabled():raise Fault("story_missing",tr("Open a partitioned story"))
    p=dict(params,dry_run=params.get("dry_run",True))
    if not p["dry_run"] and "expected_sha256" not in p:
        raise Fault("preview_required",tr("Preview first and submit content_sha256"))
    doc=state.load()
    if doc["revision"]!=p["base_revision"] or any(x["request_id"]==p["request_id"] for x in doc["history"]):
        return world23._patch(method,p)  # only a matching historical receipt can replay
    if apply is None:rewrite(doc,p["story"])
    else:apply(doc,p)
    with tempfile.TemporaryDirectory(prefix="venus-story-test-") as tmp:
        checked=verify(doc,dict(output=str(Path(tmp)/"decision")))
    for row in checked["proofs"]:
        for k in ("report","trajectory"):row.pop(k)
    return world23._patch(method,p,story_proof=checked)


def dispatch(name,params):
    if name=="story.plan":
        graph=story_world25.plan(params)
        return dict(plan=graph,analysis=story_graph25.analyze(graph))
    if name=="story.create":return create(params)
    if name=="story.revise":return revise(params)
    return {"story.verify":verify,"story.route":route,"story.inspect":analyze}[name](state.load(),params)
