"""Interruptible, inspectable creation runs. Host controls and broker calls are separate."""
from .i18n import tr
from copy import deepcopy
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import uuid

from . import creation_plan23 as plans, creation_review23 as review, creation_store23 as store
from . import state, workspace
from .state import Fault, digest

definitions=plans.definitions
DEFAULT_BUDGET=dict(max_calls=120,max_seconds=1200)
ROLES=("A","B","C")


def elapsed(row):
    return round(row["usage"]["elapsed_s"]+(max(0,time.time()-row["active"]) if row.get("active") else 0),3)


def stop(row,status):
    row["usage"]["elapsed_s"]=elapsed(row)
    row["active"]=None
    row["status"]=status


def exhaust(row,*,before=False):
    for key,current in (("max_seconds",elapsed(row)),("max_calls",row["usage"]["calls"]+int(before)),
                        ("max_cost_usd",row["usage"]["cost_usd"]),("max_tokens",row["usage"]["tokens"])):
        if key in row["budget"] and current is not None and current>row["budget"][key]:
            stop(row,"budget_exhausted")
            row["blocked_by"]=key
            return True
    return False


def charge(path,row,name,params):
    if exhaust(row,before=True):
        store.save(path,row)
        return False
    row["usage"]["calls"]+=1
    row["audit"].append(dict(seq=row["usage"]["calls"],tool=name,request_sha256=digest(params),
                             time_s=elapsed(row),status="reserved"))
    return True


def _finish_call(row,seq,status,reply):
    row["audit"][seq-1].update(status=status,result_sha256=digest(reply),finished_s=elapsed(row))


def _result_path(path,job):
    return store.clean(path/("result-"+job["ticket"]+".json"),path)


def _spawn(path,role,variant):
    # Never forward model credentials, PYTHONPATH or arbitrary profile variables.
    keys={"HOME","PATH","LANG","TMPDIR","LC_CTYPE","VENUS_SETTINGS_DIR","VENUS_NATIVE_BIN",
          "VENUS_ENGINE_HOME","VENUS_CREATION_COMPAT_22","VENUS_APP_PATH","VENUS_BLENDER","VENUS_PROJECT","VENUS_LIBRARY","VENUS_SCENE"}
    env={k:v for k,v in workspace.runtime_env().items() if k in keys}
    env["VENUS_NO_WORKER"]="1"
    return subprocess.Popen([sys.executable,"-B","-s","-m","engine.creation_worker23",role,path.name,variant],
            cwd=Path(__file__).resolve().parents[1],env=env,start_new_session=True,
            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)


def _terminate(proc):
    if proc.poll() is None:
        try:
            os.killpg(proc.pid,signal.SIGTERM)
            proc.wait(timeout=2)
        except ProcessLookupError:
            pass
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid,signal.SIGKILL)
            proc.wait()


def _new_job(row,plan,request_id):
    v=plan["variant"]
    return dict(ticket=uuid.uuid4().hex,plan=plan,request_id=request_id,seq=row["usage"]["calls"],
                attempt=len(row["attempts"].get(v,[])))


def _record(row,v,result):
    job=row["pending"].pop(v)
    if result["status"]!="passed" and "score" not in result:
        result.update(score=-1000,views=[],playtests=[],metrics={},affected_ids=[],content_sha256=None)
        result["diagnostics"]=review.diagnostics(result)
    result.update(attempt=job["attempt"],plan=job["plan"])
    if job.get("repair_note"):
        result["repair_note"]=job["repair_note"]
    _finish_call(row,job["seq"],result["status"],result)
    row["attempts"].setdefault(v,[]).append(result)
    row["requests"][job["request_id"]]=digest(job["plan"])


def _batch(path,row):
    # A process per variant keeps the workspace, native snapshots and model caches isolated.
    workers={}
    store.save(path,row)
    try:
        for v,job in row["pending"].items():
            if not _result_path(path,job).exists():
                workers[v]=_spawn(path,"evaluate",v)
        while row["pending"]:
            if (path/"pause").exists() or (path/"cancel").exists():
                stop(row,"cancelled" if (path/"cancel").exists() else "paused")
                break
            if exhaust(row):
                break
            for v,job in list(row["pending"].items()):
                if (path/("cancel-"+v)).exists():
                    if v in workers:
                        _terminate(workers.pop(v))
                    row["cancelled"].append(v)
                    _finish_call(row,job["seq"],"cancelled",{})
                    del row["pending"][v]
                    store.save(path,row)
                    continue
                if v in workers and workers[v].poll() is None:
                    continue
                output=_result_path(path,job)
                if output.is_file():
                    result=json.loads(output.read_bytes())
                else:
                    result=dict(status="failed",issues=[{"code":"creation_worker_failed"}])
                _record(row,v,result)
                store.save(path,row)
                output.unlink(missing_ok=True)
            if row["pending"]:
                time.sleep(min(.05,max(.001,row["budget"]["max_seconds"]-elapsed(row))))
    finally:
        for proc in workers.values():
            _terminate(proc)
        store.save(path,row)


def _eligible(row):
    attempts=3 if row["mode"]=="iterate" else 1
    for v in row["variants"]:
        prior=row["attempts"].get(v,[])
        if v not in row["cancelled"] and len(prior)<attempts and not any(t["status"]=="passed" for t in prior):
            yield v


def _procedural(path,row):
    if row["mode"]=="plan":
        stop(row,"planned")
        store.save(path,row)
        return
    while True:
        if not row["pending"]:
            available=list(_eligible(row))
            if not available:
                break
            with store.isolated(path,row):
                doc=state.load()
            for v in available:
                if (path/("cancel-"+v)).exists():
                    row["cancelled"].append(v)
                    continue
                prior=row["attempts"].get(v,[])
                plan=row["plans"][v] if not prior else plans.greybox(doc,row,v,len(prior))
                reason=tr("Reroute over reachable terrain while preserving triggers, return and checks")
                if prior and all(d["category"]=="budget" for d in prior[-1].get("diagnostics",[])):
                    plan=deepcopy(prior[-1]["plan"])
                    plan["groups"]=[g for g in plan["groups"] if g["id"]!="detail"]
                    reason=tr("Remove decoration and keep triggers and return route")
                    if plan==prior[-1]["plan"]:
                        # The essential path itself exceeds the host's budget.
                        reason=tr("Shorten the route and simplify lighting to fit the budget")
                        group=next(g for g in plan["groups"] if g["id"]=="signal")
                        ops=group["steps"][0]["operations"]
                        ops[:]=[op for op in ops if op["op"]!="add_light"]
                        for op in ops:
                            if op["op"]=="rule_set":
                                rule=op["rule"]
                                rule["do"]=[a for a in rule["do"] if a["action"]!="set_light"]
                if row["pending"] and row["usage"]["calls"]>=row["budget"]["max_calls"]:
                    break
                if not charge(path,row,"scene.propose",plan):
                    return
                job=_new_job(row,plan,"local."+digest([plan,len(prior)]))
                if prior:
                    job["repair_note"]=reason
                row["pending"][v]=job
        _batch(path,row)
        if row["status"]!="running":
            return
    accepted=[c for c in review.candidates(row) if c["status"]=="passed"]
    stop(row,"ready" if len(accepted)>=2 else "partial" if accepted else "blocked")
    store.save(path,row)


def _public(row,verify=False):
    path=store.folder(row["run_id"])
    items=review.candidates(row)
    if verify:
        with store.isolated(path,row):
            for v,attempts in row["attempts"].items():
                if v not in row["cancelled"]:
                    review.verify(review.best(attempts))
    names={i["variant"] for i in items}
    for v,plan in row.get("plans",{}).items():
        if v not in names:
            items.append(dict(variant=v,status="cancelled" if v in row["cancelled"] else
                "running" if v in row["pending"] else "planned",title=plan["title"],summary=plan["summary"],
                score=0,issues=[],metrics={},repairs=[],views=[],playtests=[],affected_ids=[],content_sha256=None,
                groups=[{"id":g["id"],"requires":g.get("requires",[])} for g in plan["groups"]]))
    items.sort(key=lambda item:item["variant"])
    for item in items:
        attempts=row["attempts"].get(item["variant"],[])
        item["usage"]={"calls":len(attempts),"elapsed_s":round(sum(a.get("elapsed_s",0) for a in attempts),3)}
        if verify:
            item["plan"]=review.best(attempts)["plan"] if attempts else row["plans"][item["variant"]]
    chosen=max((i for i in items if i["status"]=="passed"),key=lambda i:i["score"],default={})
    out={k:row[k] for k in ("run_id","status","base_revision","base_sha256","mode","backend","budget",
         "intent","source","protected","variants","generation","blocked_by","model","engine_version","updated") if k in row}
    out.update(brief=row["request"]["brief"],stale=store.stale(row),candidates=items,recommended=chosen.get("variant"),
               usage=dict(row["usage"],elapsed_s=elapsed(row)),pending=list(row["pending"]),
               tests={"checks":row["request"].get("checks",{}),"mandatory_routes":len(row["request"].get("routes",[]))},
               trace_sha256=digest(row["audit"]),resume_token=row["run_id"])
    if verify:
        out.update(audit=row["audit"],generated=row["generated"],models=row.get("model_usage",[]))
    nodes=[dict(id="brief",title=tr("Goals and constraints"),status="done",requires=[]),
           dict(id="read",title=tr("World baseline and protected objects"),status="done",requires=["brief"])]
    for v in row["variants"]:
        item=next((c for c in items if c["variant"]==v),{})
        nodes.append(dict(id=v,title=item.get("title",tr("Option ")+v),status=item.get("status","waiting"),requires=["read"]))
    nodes.append(dict(id="review",title=tr("Compare and review"),status="stale" if out["stale"] else
        "submitted" if row.get("submission") else "ready" if chosen else "waiting",requires=row["variants"]))
    out.update(nodes=nodes,submission=row.get("submission"))
    out["limits"]=[tr("Local generator built a playable draft near spawn. Some brief requirements remain unverified.")] if row["backend"]=="procedural" else []
    if row["backend"]=="external" and row["usage"]["tokens"] is None:
        out["limits"].append(tr("No meter connected. Cost and usage unknown."))
    return out


def _base(path,row):
    row.pop("tool_job",None)
    row.update(generation=row.get("generation",0)+1,plans={},pending={},submission=None,model_cache={})
    doc=state.load()
    store.snapshot(path,row,doc)
    if row["backend"]=="procedural":
        row["plans"]={v:plans.greybox(doc,row,v) for v in row["variants"]}


def _start(p):
    if not p["brief"].strip():
        raise Fault("invalid_params",tr("Provide a creative brief"))
    if "bounds_xz" in p and not all(p["bounds_xz"][i]<p["bounds_xz"][i+2] for i in (0,1)):
        raise Fault("invalid_params",tr("Invalid region bounds"))
    run="c_"+digest([store.project_key(),p.get("request_id",uuid.uuid4().hex)])[:24]
    path=store.folder(run)
    with store.locked(path,True):
        if (path/"checkpoint.json").exists():
            row=store.read(path)
            if row["request"]!=p:
                raise Fault("request_id_conflict",tr("Request ID already used for another brief"))
            return _public(row)
        intent=plans.interpret(p["brief"])
        for key in ("goals","constraints"):
            intent[key]=list(dict.fromkeys(intent[key]+p.get(key,[])))
        backend=p.get("backend","procedural")
        row=dict(run_id=run,project_key=store.project_key(),request=p,engine_version="2.2.0+broker" if os.environ.get("VENUS_CREATION_COMPAT_22")=="1" else "3.0.0",
            status="running",mode=p.get("mode","draft"),backend=backend,active=time.time(),
            model=p.get("model","external/unspecified") if backend=="external" else "procedural-2.4",
            budget={**DEFAULT_BUDGET,**p.get("budget",{})},variants=list(ROLES[:p.get("variants",2)]),
            usage=dict(calls=0,elapsed_s=0,cost_usd=0 if backend=="procedural" else None,
                       tokens=0 if backend=="procedural" else None),intent=intent,audit=[])
        _base(path,row)
        store.save(path,row)
        if backend=="external":
            row["status"]="waiting"
            store.save(path,row)
        elif p.get("background") and row["mode"]!="plan":
            _spawn(path,"run","all")
        else:
            _procedural(path,row)
        return _public(row)


def _resume(path,row,p):
    action=p.get("action","status")
    if action=="status":
        return _public(row)
    if action=="pause":
        if row["status"]!="cancelled":
            stop(row,"paused")
    elif action=="cancel":
        v=p.get("variant")
        if v:
            if v not in row["variants"]:
                raise Fault("creation_variant",tr("Candidate missing"))
            if v not in row["cancelled"]:
                row["cancelled"].append(v)
            if v in row["pending"]:
                _finish_call(row,row["pending"].pop(v)["seq"],"cancelled",{})
        else:
            stop(row,"cancelled")
    else:
        if row["status"]=="cancelled":
            raise Fault("creation_closed",tr("Canceled sessions cannot resume"))
        if action=="extend":
            for key,value in p.get("budget",{}).items():
                row["budget"][key]=max(value,row["budget"].get(key,0))
        if action=="rebase":
            _base(path,row)
            for v in ROLES:
                (path/("cancel-"+v)).unlink(missing_ok=True)
        elif store.stale(row):
            raise Fault("revision_conflict",tr("Project changed. Regenerate with rebase."))
        (path/"pause").unlink(missing_ok=True)
        row.pop("blocked_by",None)
        row["mode"]=p.get("mode","draft" if row["mode"]=="plan" else row["mode"])
        row["active"]=row.get("active") or time.time()
        row["status"]="running"
        if row["backend"]=="procedural":
            _procedural(path,row)
        else:
            if row["pending"]:
                _batch(path,row)
            if row["status"]=="running":
                row["status"]="waiting"
    store.save(path,row)
    return _public(row)


def _submit(path,row,p):
    from . import api
    if store.stale(row) or p.get("base_revision",row["base_revision"])!=row["base_revision"]:
        raise Fault("revision_conflict",tr("Scene changed. Create a fresh baseline."))
    v=p["variant"]
    if row.get("tool_job") or row["status"] in ("paused","cancelled","budget_exhausted") or v in row["cancelled"] or not row["attempts"].get(v):
        raise Fault("creation_not_ready",tr("Task unavailable or canceled"))
    structures={a["signature"] for attempts in row["attempts"].values() for a in attempts if a.get("signature")}
    if len(row["attempts"])<2 or len(structures)<2:
        raise Fault("creation_coverage",tr("Generate at least two candidates before comparing and submitting"))
    item=review.best(row["attempts"][v])
    if item["status"]!="passed":
        raise Fault("creation_not_ready",tr("Cannot submit a failed candidate"))
    if p.get("expected_sha256",item["content_sha256"])!=item["content_sha256"]:
        raise Fault("creation_changed",tr("Candidate changed"))
    with store.isolated(path,row):
        review.verify(item)
        body=review.prepare(row,item["plan"],p.get("groups"))
        expected=state.content_hash(review.safety(row,body))
        if not p.get("groups") and expected!=item["content_sha256"]:
            raise Fault("creation_changed",tr("Replay changed"))
    body["request_id"]=p.get("request_id","submit."+digest(body))
    files=store.publish_models(path,row,body["steps"])
    result=api.call("scene.propose",body)
    if result["base_sha256"]!=row["base_sha256"] or result["content_sha256"]!=expected:
        raise Fault("creation_changed",tr("Base or candidate hash differs at submission"))
    if result["status"]=="failed":
        raise Fault("creation_not_ready",tr("Dependency closure failed retest"),issues=result["issues"])
    groups=[g["id"] for g in plans.closure(item["plan"]["groups"],p.get("groups"))]
    row["submission"]=dict(variant=v,proposal_id=result["proposal_id"],groups=groups,
                           content_sha256=expected,published_files=files)
    store.save(path,row)
    return dict(result,creation=row["submission"])


def dispatch(name,p):
    store.guard(p)
    if name=="creation.start":
        return _start(p)
    if name=="creation.list":
        rows=[]
        invalid=[]
        for path in store.root().glob("c_*"):
            if not store.RUN.fullmatch(path.name):
                continue
            try:
                row=store.read(store.clean(path))
                rows.append(dict(run_id=row["run_id"],brief=row["request"]["brief"],status=row["status"],
                                 updated=row["updated"],backend=row["backend"],mode=row["mode"]))
            except Fault:
                invalid.append(path.name)
        rows.sort(key=lambda r:r["updated"],reverse=True)
        return dict(items=rows[:p.get("limit",40)],total=len(rows),invalid=invalid)
    path=store.folder(p["run_id"])
    if name=="creation.offer":
        return _broker(p["run_id"],name,{k:v for k,v in p.items() if k!="run_id"})
    if name=="creation.resume":
        action=p.get("action","status")
        if action=="status":
            return _public(store.read(path))
        if action in ("cancel","pause"):
            row=store.read(path)
            if p.get("variant") and p["variant"] not in row["variants"]:
                raise Fault("creation_variant",tr("Candidate missing"))
            flag="cancel-"+p["variant"] if action=="cancel" and "variant" in p else action
            store.save_file(store.clean(path/flag),True)
    with store.locked(path):
        row=store.read(path)
        if name=="review.compare":
            return _public(row,verify=True)
        if name=="review.submit":
            return _submit(path,row,p)
        return _resume(path,row,p)



# The caller of this protocol is untrusted. The host alone selects the
# project, budget, run, model and the output/evidence directories.
READ_TOOLS=("world.summary","world.query","world.route","scene.query","scene.spatial",
            "asset.search","model.sources","frame.capture","playtest.run","playtest.explore",
            "logic.validate","project.audit")
MODEL_TOOLS=("model.generate","model.module")
BLOCKED_FIELDS={"project","path","output","run_id","origin","license","rights","contact_sheet",
                "include_unused","include_thumbnail","include_diagnostic_images"}


def broker_definitions():
    from . import api
    result=[dict(name="creation.context",description=tr("Read the brief, region, constraints, cost and prior drafts."),
                 inputSchema=api.obj({}))]
    for name in (*READ_TOOLS,*MODEL_TOOLS,"creation.offer"):
        if name not in api.TOOLS:
            continue
        desc,schema=api.TOOLS[name]
        if name=="playtest.run":
            schema=api.ROUTE_PREVIEW
            desc=tr("Verify the loaded scene with inputs and assertions.")
        if name=="creation.offer":
            desc=tr("Submit distinct layouts or mechanics in isolated copies. Up to two repairs per candidate.")
        props={k:v for k,v in schema["properties"].items() if k not in BLOCKED_FIELDS}
        if name in READ_TOOLS and name not in ("asset.search","model.sources"):
            props["candidate"]={"type":"string","enum":list(ROLES),
                                "description":tr("Inspect a candidate scene or the baseline by default.")}
        spec=api.obj(props,[k for k in schema["required"] if k in props])
        if name=="creation.offer":
            spec=deepcopy(spec)
            ops=spec["properties"]["plan"]["properties"]["groups"]["items"]["properties"]
            apply=next(step for step in ops["steps"]["items"]["oneOf"]
                       if step["properties"]["op"]["enum"]==["scene.apply"])
            allowed=apply["properties"]["operations"]["items"]["oneOf"]
            allowed[:]=[o for o in allowed if o["properties"]["op"]["enum"][0] not in ("script_set","script_remove","model_lock")]
        result.append(dict(name=name,description=desc,inputSchema=spec))
    return result


def _safe_params(value):
    if isinstance(value,list):
        for v in value:
            _safe_params(v)
    if isinstance(value,dict):
        if value.get("type")=="capture":
            label=value.get("label","shot")
            if not isinstance(label,str) or any(c in label for c in ("/","\\","\x00")):
                raise Fault("creation_denied",tr("Paths forbidden in screenshot labels"))
        if set(value) & BLOCKED_FIELDS:
            raise Fault("creation_denied",tr("Unauthorized path, permission or project field"))
        for v in value.values():
            _safe_params(v)


def _read_tool(path,row,name,params):
    from . import api
    p=deepcopy(params)
    v=p.pop("candidate",None)
    if name=="playtest.run":
        p["route"]="custom"
    bounds=row["request"].get("bounds_xz")
    if bounds and name in ("world.summary","world.query"):
        b=p.setdefault("bounds_xz",bounds)
        if any(b[i]<bounds[i] or b[i+2]>bounds[i+2] for i in (0,1)):
            raise Fault("creation_bounds",tr("Query exceeds brief scope"))
    with store.isolated(path,row) as temp:
        if name in MODEL_TOOLS:
            if not p.get("dry_run") and not any(x["status"]=="passed" for x in review.candidates(row)):
                raise Fault("creation_order",tr("Complete a tested draft first"))
            result=api.call(name,p)
            if not p.get("dry_run"):
                for model in ([result] if name=="model.generate" else [v for k,v in result.items() if k.startswith("lod")]):
                    store.register(row,model)
            return result
        if v:
            if not row["attempts"].get(v) or v in row["cancelled"]:
                raise Fault("creation_variant",tr("Candidate missing or canceled"))
            item=review.best(row["attempts"][v])
            review.verify(item)
            scene=review.safety(row,review.prepare(row,item["plan"]))
            if state.content_hash(scene)!=item.get("content_sha256"):
                raise Fault("creation_evidence",tr("Candidate differs from saved evidence"))
            override=temp/"Scenes"/("candidate-"+v+".json")
            store.save_file(override,scene)
            workspace.SOURCE=override
        result=api.call(name,p)
        if "allow_assets" in row["request"] and name=="asset.search":
            allowed=set(row["request"]["allow_assets"])|{m["asset"] for m in row["generated"].values()}
            result["items"]=[x for x in result["items"] if x["id"] in allowed]
            result["total"]=len(result["items"])
        return result


def _offer(path,row,p):
    plan=p["plan"]
    v=plan["variant"]
    if v not in row["variants"] or v in row["cancelled"]:
        raise Fault("creation_variant",tr("Unauthorized or canceled candidate"))
    attempts=row["attempts"].get(v,[])
    if len(attempts)>=3:
        raise Fault("creation_repairs",tr("One submission and two repairs allowed"))
    if attempts:
        routes=attempts[0]["plan"]["routes"]
        for i,route in enumerate(routes):
            assertions=plan["routes"][i].get("assertions",[]) if i<len(plan["routes"]) else []
            if not all(a in assertions for a in route.get("assertions",[])):
                raise Fault("creation_coverage",tr("Preserve original acceptance assertions during repairs"))
    review.prepare(row,plan)
    row["pending"][v]=_new_job(row,plan,p["request_id"])
    row["status"]="running"
    _batch(path,row)
    if row["status"]=="running":
        passed=sum(c["status"]=="passed" for c in review.candidates(row))
        row["status"]="ready" if passed>=2 else "waiting"
    store.save(path,row)
    return _public(row)


def _model_cached(path,row,key):
    cached=row.get("model_cache",{}).get(key)
    if not cached:
        return
    root=store.stage(path,row)
    for sid,asset in row["generated"].items():
        for rel,expected in asset["files"].items():
            if store.sha(store.clean(root/rel,root/"Models"))!=expected:
                raise Fault("creation_model_changed",tr("Generated models changed"))
    return cached


def _slow_tool(path,row,name,p,seq):
    job=row.setdefault("tool_job",dict(name=name,params=p,ticket=uuid.uuid4().hex,seq=seq))
    store.save(path,row)
    output=_result_path(path,job)
    if not output.is_file():
        proc=_spawn(path,"tool","_")
        try:
            while proc.poll() is None:
                if (path/"cancel").exists() or (path/"pause").exists() or exhaust(row):
                    if row["status"]!="budget_exhausted":
                        stop(row,"cancelled" if (path/"cancel").exists() else "paused")
                    raise Fault("creation_paused",tr("Tool interrupted. Resume and retry the same request."))
                time.sleep(min(.05,max(.001,row["budget"]["max_seconds"]-elapsed(row))))
        finally:
            _terminate(proc)
    del row["tool_job"]
    if not output.is_file():
        raise Fault("creation_worker_failed",tr("Helper incomplete"))
    reply=json.loads(output.read_bytes())
    if "error" in reply:
        raise Fault(**reply["error"])
    row["generated"]=reply["generated"]
    if name in MODEL_TOOLS and not p.get("dry_run"):
        row.setdefault("model_cache",{})[digest([name,p])]=reply["result"]
    store.save(path,row)
    output.unlink(missing_ok=True)
    return reply["result"]


def _broker(run,name,p):
    from . import api
    path=store.folder(run)
    with store.locked(path):
        row=store.read(path)
        if row["backend"]!="external":
            raise Fault("creation_denied",tr("Only external sessions can connect"))
        if row["status"] in ("cancelled","paused","budget_exhausted"):
            raise Fault("creation_paused",tr("Session paused, canceled or out of budget"))
        if ({"max_tokens","max_cost_usd"} & row["budget"].keys()) and row["usage"]["tokens"] is None:
            raise Fault("creation_meter",tr("Use a metered adapter for token or cost limits"))
        if row["pending"]:
            raise Fault("creation_resume",tr("Host must resume unfinished steps"))
        if store.stale(row):
            raise Fault("revision_conflict",tr("Scene changed. Host must reset the baseline."))
        store.guard(name)
        store.guard(p)
        if name=="creation.offer" and isinstance(p,dict) and isinstance(p.get("request_id"),str):
            key=p["request_id"]
            if key in row["requests"]:
                if set(p)!={"plan","request_id"} or row["requests"][key]!=digest(p["plan"]):
                    raise Fault("request_id_conflict",tr("Submission ID already used"))
                return _public(row)
        if name in MODEL_TOOLS:
            cached=_model_cached(path,row,digest([name,p]))
            if cached:
                return cached
        if row.get("tool_job"):
            task=row["tool_job"]
            if task["name"]!=name or task["params"]!=p:
                raise Fault("creation_resume",tr("Resume the interrupted helper first"))
            seq=task["seq"]
        else:
            if not charge(path,row,name,p):
                raise Fault("creation_budget",tr("Creation budget exceeded"))
            seq=row["usage"]["calls"]
        store.save(path,row)
        try:
            spec=next((t["inputSchema"] for t in broker_definitions() if t["name"]==name),None)
            if spec is None:
                raise Fault("creation_denied",tr("Tool outside session permissions"))
            _safe_params(p)
            api.validate(p,spec)
            if name=="creation.offer":
                return _offer(path,row,p)
            if name=="creation.context":
                result=_public(row)
            elif name in (*MODEL_TOOLS,"frame.capture","playtest.run","playtest.explore","scene.spatial"):
                result=_slow_tool(path,row,name,p,seq)
            else:
                result=_read_tool(path,row,name,p)
            _finish_call(row,seq,"ok",result)
            if exhaust(row):
                raise Fault("creation_budget",tr("Creation budget exceeded"))
            return result
        except Fault as err:
            _finish_call(row,seq,err.info["code"],err.info)
            raise
        finally:
            store.save(path,row)


def redact(value):
    """Do not send host filenames or raw script content to a model."""
    if isinstance(value,dict):
        return {k:redact(v) for k,v in value.items() if k not in ("scripts","source_path","project","library","traceback")}
    if isinstance(value,list):
        return [redact(v) for v in value]
    if isinstance(value,str):
        if store.SECRET.search(value):
            return "[redacted]"
        if value.startswith("/") or str(Path.home()) in value:
            return "evidence://"+digest(value)[:20]
    return value


def broker_invoke(run,name,p):
    try:
        return {"ok":True,"result":_broker(run,name,p)}
    except Fault as err:
        return {"ok":False,"error":redact(err.info)}
    except (OSError,ValueError,KeyError,IndexError,TypeError,OverflowError,RecursionError,subprocess.SubprocessError) as err:
        return {"ok":False,"error":dict(code="creation_failed",message=type(err).__name__)}
