"""Public development checks. Never aggregate these as unseen inference trials."""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/"tools"))
sys.dont_write_bytecode=True
from engine import api,creation23 as broker,creation_store23 as store,creation_plan23 as planlib
from engine import state,workspace,world23

BRIEF="Design a trail from spawn to a lookout. Keep existing buildings and the player. Add an interactive sign at the end."


def need(condition,*evidence):
    if not condition:
        raise AssertionError(evidence)


def save(path,data):
    store.save_file(path,data)
    print(path.name,flush=True)


def hash_tree(path):
    return {str(p.relative_to(path)):store.sha(p) for p in path.rglob("*") if p.is_file()}


def evidence(out,view):
    out.mkdir(exist_ok=True)
    rows=[]
    for c in view["candidates"]:
        root=out/c["variant"]
        root.mkdir(exist_ok=True)
        disk={}
        def keep(path,name):
            shutil.copyfile(path,root/name)
            disk[name]=store.sha(root/name)
        for i,pair in enumerate(c["views"]):
            for side in ("before","after"):
                name=f"{i}-{side}.png"
                keep(pair[side],name)
                need(disk[name]==pair[side+"_sha256"])
        for i,r in enumerate(c["playtests"]):
            keep(r["trajectory"],f"{i}-trajectory.json")
            keep(r["report"],f"{i}-playtest.json")
            for j,frame in enumerate(r["images"]):
                keep(frame["path"],f"{i}-{j}-dynamic.png")
        save(root/"plan.json",c["plan"])
        rows.append(dict(files=disk,status=c["status"],variant=c["variant"],metrics=c["metrics"],
                         usage=c["usage"],score=c["score"],groups=c["groups"],sha256=c["content_sha256"],
                         structural_sha256=c["signature"],affected=c["affected_ids"],
                         min_pixels=[p.get("after_visibility",{}).get("visible_pixels") for p in c["views"]],
                         distances_m=[r["distance_m"] for r in c["playtests"]]))
    save(out/"summary.json",dict(candidates=rows,brief=view["brief"],protected=view["protected"],usage=view["usage"],
        base_sha256=view["base_sha256"],source=view["source"],audit=view["audit"],type="procedural_development"))


def valley(tmp,out,kit):
    from build_valley23 import generate
    generate(tmp/"valley",kit)
    before=hash_tree(workspace.ROOT)
    result=api.call("creation.start",dict(brief=BRIEF,variants=3,mode="draft",background=True,request_id="valley"))
    rid=result["run_id"]
    for _ in range(600):
        status=api.call("creation.resume",dict(run_id=rid))
        if status["status"]!="running":break
        time.sleep(.5)
    view=api.call("review.compare",dict(run_id=rid))
    need(before==hash_tree(workspace.ROOT),"formal writes")
    need(set(view["protected"])>={"home","actor.player"})
    need(len({c["signature"] for c in view["candidates"] if c["status"]=="passed"})==3)
    for v in view["candidates"]:
        trial=v["playtests"][0]
        need(trial["ok"] and len(trial["images"])==2)
        need(any(a["type"]=="interact" for a in trial["action_results"]))
    evidence(out/"Wind Valley",view)
    review=api.call("review.submit",dict(run_id=rid,variant="B",groups=["signal"]))
    need(review["creation"]["groups"]==["path","signal"] and state.load()["revision"]==0)
    accept=api.call("scene.accept",dict(proposal_id=review["proposal_id"]))
    again=api.call("scene.accept",dict(proposal_id=review["proposal_id"]))
    need(accept["revision"]==again["revision"]==1)
    revert=api.call("world.revert",dict(base_revision=1,request_id="undo",to_revision=0))
    need(state.content_hash(state.load())==view["base_sha256"])
    save(out/"Wind Valley"/"accept.json",dict(proposal=review["creation"],revision=accept["revision"],
        retry=again["revision"],revert=revert["revision"],restored_hash=state.content_hash(state.load())))


def check_adapter(tmp,out,plans):
    assets=tmp/"fixtures"
    assets.mkdir()
    save(assets/"plans.json",plans)
    save(tmp/"request.json",dict(brief=BRIEF,request_id="adapter.replay",mode="draft"))
    for version,flag in (("2.2",["--legacy-22"]),("2.3",[])):
        path=tmp/("project"+version)
        workspace.create(path,"Public replay","sandbox",True)
        initial=hash_tree(path)
        report=out/("Protocol replay"+version+".json")
        cmd=[sys.executable,"-B",str(ROOT/"tools/autonomy23.py"),"run","--project",str(path),
             "--adapter",str(ROOT/"tools/replay_adapter23.py"),"--assets",str(assets),
             "--model","replay/1","--request",str(tmp/"request.json"),"--out",str(report),*flag]
        proc=subprocess.run(cmd,text=True,capture_output=True,timeout=120)
        need(proc.returncode==0,proc.stderr[-500:],proc.stdout[-300:])
        record=json.loads(report.read_bytes())
        verify=subprocess.run([sys.executable,"-B",str(ROOT/"tools/autonomy23.py"),"verify","--project",str(path),
                "--report",str(report),*flag],text=True,capture_output=True,timeout=25)
        need(verify.returncode==0,verify.stderr)
        save(out/("Audit check"+version+".json"),json.loads(verify.stdout))
        need(record["receipts"] and hash_tree(path)==initial,version)
        print("protocol",version,record["usage"],flush=True)
    # Read outside the model allow-list and create a file are both forbidden.
    import autonomy23
    hidden=tmp/"private-evaluator"
    hidden.write_text("private")
    probe=tmp/"probe.py"
    probe.write_text("import json,socket\nblocked=[]\nfor op in (lambda:open("+repr(str(hidden))+
        "),lambda:open('file','w'),lambda:socket.socket().bind((\'127.0.0.1\',0))):\n try: op();blocked.append(False)\n except OSError: blocked.append(True)\nprint(json.dumps(blocked))\n")
    folder=tmp/"sandbox-test"
    folder.mkdir()
    proc=autonomy23.launch(probe,None,folder)
    result=json.loads(proc.communicate(timeout=8)[0])
    need(result==[True]*3,result)
    save(out/"adapter-isolation.json",dict(hidden_file_blocked=result[0],write_blocked=result[1],socket_bind_blocked=result[2]))


def local(tmp,out):
    workspace.create(tmp/"sandbox","Local regression","sandbox",True)
    data=dict(brief=BRIEF,variants=2,request_id="local",mode="plan",budget={"max_calls":1})
    initial=hash_tree(workspace.ROOT)
    rid=api.call("creation.start",data)["run_id"]
    def resume(action="status",**kw):
        return api.call("creation.resume",dict(run_id=rid,action=action,**kw))
    need(api.call("creation.start",data)["run_id"]==rid)
    for _ in range(5):
        need(resume("pause")["status"]=="paused")
        need(resume("run",mode="plan")["usage"]["calls"]==0)
    first=resume("run",mode="draft")
    need(first["status"]=="budget_exhausted",first["status"])
    next_=resume("extend",budget={"max_calls":3})
    need(next_["status"]=="ready" and next_["usage"]["calls"]==2)
    need(next_["candidates"][0]["content_sha256"]==first["candidates"][0]["content_sha256"])
    plan=api.call("review.compare",dict(run_id=rid))
    plans=[c["plan"] for c in plan["candidates"]]
    candidate=plan["candidates"][0]
    denied=[]
    for file in (candidate["views"][0]["after"],candidate["playtests"][0]["report"],
                 candidate["playtests"][0]["trajectory"],candidate["playtests"][0]["images"][0]["path"]):
        path=Path(file)
        content=path.read_bytes()
        for _ in range(2):
            if path.exists():path.unlink()
            else:path.write_bytes(content+b"tampered")
            reply=api.invoke("review.submit",dict(run_id=rid,variant="A"))
            need(not reply["ok"],file)
            denied.append(reply["error"]["code"])
        path.write_bytes(content)
    for _ in range(5):
        need(resume("pause")["status"]=="paused")
        need(not api.invoke("review.submit",dict(run_id=rid,variant="A"))["ok"])
        need(resume("run")["usage"]["calls"]==2)
    need(hash_tree(workspace.ROOT)==initial)
    bad=api.invoke("creation.start",dict(brief="sk-"+"x"*42))
    need(not bad["ok"] and bad["error"]["code"]=="creation_secret")
    exp=api.call("creation.start",dict(brief="Rainy lighthouse",budget={"max_seconds":.05}))
    need(exp["status"]=="budget_exhausted")
    ext=api.call("creation.start",dict(brief="Snow field",backend="external"))
    run=ext["run_id"]
    blocked=[]
    for tool,args in (("project.open",dict(project=str(tmp))),("scene.apply",{}),("world.patch",{}),
                     ("scene.query",{"project":"../private"}),("build.export",dict(output="outside")),
                     ("script.run",{}),("hidden.tests",{}),("frame.capture",dict(output="/tmp/unsafe")),
                     ("playtest.run",dict(actions=[dict(type="capture",label="../escape")])),
                     ("model.generate",dict(name="tower",parts=[dict(shape="box",size_m=[1,1,1])]))):
        reply=broker.broker_invoke(run,tool,args)
        need(not reply["ok"],tool)
        blocked.append([tool,reply["error"]["code"]])
    request=dict(jsonrpc="2.0",method="tools/list",id=1)
    bad_call=dict(jsonrpc="2.0",method="tools/call",id=2,params=dict(name="scene.accept",arguments={}))
    cmd=[sys.executable,str(ROOT/"venus"),"--project",str(workspace.ROOT),"mcp"]
    mcp=subprocess.run(cmd,input=json.dumps(request)+"\n"+json.dumps(bad_call)+"\n",capture_output=True,text=True,
        env=dict(os.environ,VENUS_CREATION_RUN=run),timeout=10)
    tools,denied_rpc=(json.loads(x)["result"] for x in mcp.stdout.splitlines())
    names={s["name"] for s in tools["tools"]}
    need("creation.offer" in names and "project.open" not in names and denied_rpc["isError"])
    # A symlink cannot turn the draft's model folder into a write capability.
    folder=store.folder(run)
    target=store.stage(folder,store.read(folder))/"Models"
    target.symlink_to(tmp,target_is_directory=True)
    need(not broker.broker_invoke(run,"world.summary",{})["ok"])
    target.unlink()
    # Pause at a real rendering/validation boundary and resume without new reservations.
    data=dict(brief="Forest echoes",mode="draft",variants=3,background=True)
    rid=api.call("creation.start",data)["run_id"]
    for _ in range(100):
        if resume()["pending"]:break
        time.sleep(.05)
    for i in range(5):
        time.sleep(.15)
        need(resume("pause")["status"]=="paused")
        if i==0:
            resume("cancel",variant="B")
        if i<4:
            proc=subprocess.Popen([*cmd[:-1],"creation.resume",json.dumps(dict(run_id=rid,action="run"))],
                                  stdout=subprocess.DEVNULL)
            for _ in range(70):
                if resume()["status"]=="running" or proc.poll() is not None:break
                time.sleep(.05)
    done=resume("run")
    need([v["status"] for v in done["candidates"]]==["passed","cancelled","passed"],done["status"])
    need(done["usage"]["calls"]==3)
    need(hash_tree(workspace.ROOT)==initial)
    api.call("scene.apply",dict(base_revision=0,request_id="editor",operations=[
        dict(op="add_primitive",shape="box",id="editor.wall",at_xz=[20,21],size_m=[2,1,1])]))
    need(resume()["stale"])
    need(not api.invoke("review.submit",dict(run_id=rid,variant="A"))["ok"])
    rebased=resume("rebase")
    need(rebased["base_revision"]==1 and not rebased["stale"])
    need(any(e["id"]=="editor.wall" for e in state.load()["entities"]))
    # Three failed trials with protected host checks cannot become valid via repairs.
    failure=api.call("creation.start",dict(brief="Golden lighthouse in rain",mode="iterate",checks={"max_entities":2}))
    need(failure["status"]=="blocked" and all(len(c["repairs"])==2 for c in failure["candidates"]))
    need(not api.invoke("review.submit",dict(run_id=failure["run_id"],variant="A"))["ok"])
    save(out/"budget-isolation.json",dict(public_regression=True,planning_interrupts=5,before_review_interrupts=5,
        candidate_interrupts=5,parallel_calls=done["usage"]["calls"],approval_tamper_denied=denied,
        mcp_tools=sorted(names),blocked=blocked,protected_files_unchanged=True,rebase_revision=1,
        time_limit=exp["budget"]["max_seconds"],stopped_at_s=exp["usage"]["elapsed_s"],
        preserved_completed_variant=True,repairs=failure["candidates"][0]["repairs"]))
    return plans



def modeling(tmp,out):
    workspace.create(tmp/"model","Model isolation","sandbox",True)
    original=hash_tree(workspace.ROOT)
    request=dict(brief="Interactive sign in a valley",backend="external")
    run=api.call("creation.start",request)["run_id"]
    row=dict(run_id=run,request=request,intent=planlib.interpret(request["brief"]))
    plan=planlib.greybox(state.load(),row,"A")
    # Protected objects cannot be mutated even through valid nested operations.
    bad=copy.deepcopy(plan)
    bad["groups"][0]["steps"][0]["operations"].append(dict(op="translate",id="actor.player",delta_m=[3,0,0]))
    check=broker.broker_invoke(run,"creation.offer",dict(request_id="negative",plan=bad))
    need(not check["ok"] or check["result"]["candidates"][0]["status"]=="failed",check)
    check=broker.broker_invoke(run,"creation.offer",dict(request_id="positive",plan=plan))
    need(check["ok"] and check["result"]["candidates"][0]["status"]=="passed",check.get("error"))
    prior=check["result"]["usage"]["calls"]
    repeated=broker.broker_invoke(run,"creation.offer",dict(request_id="positive",plan=plan))
    need(repeated["result"]["usage"]["calls"]==prior)
    alt=planlib.greybox(state.load(),row,"B")
    check=broker.broker_invoke(run,"creation.offer",dict(request_id="other",plan=alt))
    need(check["ok"] and check["result"]["candidates"][-1]["status"]=="passed",check.get("error"))
    model=dict(name="Etched Bronze Pillar",parts=[
        dict(shape="cylinder",height_m=2,radius_m=.2,material=dict(base_color="#388577")),
        dict(shape="sphere",radius_m=.3,at_xyz=[0,1.1,0],material=dict(base_color="#FDBA48"))])
    for i in range(5):
        reply=[]
        thread=threading.Thread(target=lambda:reply.append(broker.broker_invoke(run,"model.generate",model)))
        thread.start()
        for _ in range(60):
            if store.read(store.folder(run)).get("tool_job"):break
            time.sleep(.02)
        time.sleep(.08)
        paused=api.call("creation.resume",dict(run_id=run,action="pause"))
        thread.join(timeout=5)
        need(paused["status"]=="paused" and reply and not reply[0]["ok"],reply)
        api.call("creation.resume",dict(run_id=run,action="run"))
    result=broker.broker_invoke(run,"model.generate",model)
    need(result["ok"],result)
    asset=result["result"]
    again=broker.broker_invoke(run,"model.generate",model)
    need(again["result"]["source_id"]==asset["source_id"])
    count=api.call("creation.resume",dict(run_id=run))["usage"]["calls"]
    need(count==prior+2,count,prior)
    alt["groups"].append({"id":"model","requires":["signal"],"steps":[
        dict(op="asset.place",asset=asset["asset"],source_id=asset["source_id"],version=1,id="art.pillar",
             at_xyz=[8,1,8],collision="none")]})
    result=broker.broker_invoke(run,"creation.offer",dict(request_id="refined",plan=alt))
    need(result["ok"],result)
    view=api.call("review.compare",dict(run_id=run))
    selected=view["candidates"][-1]
    need("art.pillar" in selected["affected_ids"],selected["repairs"])
    need(hash_tree(workspace.ROOT)==original)
    proposal=api.call("review.submit",dict(run_id=run,variant="B"))
    files=proposal["creation"]["published_files"]
    need(any(f.endswith(".blend") for f in files) and state.load()["revision"]==0)
    accept=api.call("scene.accept",dict(proposal_id=proposal["proposal_id"]))
    need(accept["revision"]==1)
    save(out/"model-recovery.json",dict(interrupts=5,confirmed_calls=1,generated_once=True,blender=asset["blender_version"],
        model=asset["asset"],published=files,scene_revision=accept["revision"],checksum=state.content_hash(state.load())))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--kit",type=Path)
    parser.add_argument("--only",choices=["valley","local","model"])
    args=parser.parse_args()
    out=args.out.resolve()
    out.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory() as scratch:
        tmp=Path(scratch).resolve()
        os.environ["VENUS_SETTINGS_DIR"]=str(tmp/"settings")
        if args.only in ("valley",None) and args.kit:
            valley(tmp,out,args.kit.resolve())
        if args.only in ("local",None):
            plans=local(tmp,out)
            check_adapter(tmp,out,plans)
        if args.only in ("model",None):
            modeling(tmp,out)


if __name__=="__main__":
    main()
