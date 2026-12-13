"""Run a metered local adapter in a read-only, network-denied macOS sandbox.

The adapter receives JSONL on stdin and can only request broker tools on
stdout. It never receives a project path, secret, grader or hidden seed.
"""
import argparse
import base64
import hashlib
import json
import math
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1]
APP22=Path.home()/"Applications/Venus Engine 2.2.app/Contents"
PROTOCOL="venus.autonomy/1"


def setup(project=None,legacy=False):
    global api, broker, store, state, workspace
    sys.path.insert(0,str(ROOT))
    os.environ.pop("VENUS_CREATION_COMPAT_22",None)
    if legacy:
        path=APP22/"Resources/Engine"
        if not (path/"engine/api.py").is_file():
            raise ValueError("Baseline runtime not installed")
        os.environ.update(VENUS_CREATION_COMPAT_22="1",VENUS_ENGINE_HOME=str(path),
                          VENUS_NATIVE_BIN=str(APP22/"MacOS/VenusEngine"))
        sys.path.insert(0,str(path))
    if project:
        os.environ["VENUS_PROJECT"]=str(Path(project).resolve())
        os.environ.pop("VENUS_SCENE",None)
        os.environ.pop("VENUS_LIBRARY",None)
    from engine import api, creation23 as broker, creation_store23 as store, state, workspace
    if legacy:
        if "world.patch" in api.TOOLS or not Path(api.__file__).is_relative_to(path):
            raise ValueError("Baseline version mismatch")
        # Transport-only compatibility. No native 2.3 actions or world tools.
        api.TOOLS.update(broker.definitions(api))


def hash_file(p):
    h=hashlib.sha256()
    with Path(p).open("rb") as f:
        for chunk in iter(lambda:f.read(1<<20),b""):
            h.update(chunk)
    return h.hexdigest()


def runtime():
    from engine import frames
    binary=Path(frames.native_binary())
    return dict(protocol=PROTOCOL,engine="2.2.0+broker" if os.getenv("VENUS_CREATION_COMPAT_22") else "2.3.0",
        python=sys.version.split()[0],binary_sha256=hash_file(binary),
        tools_sha256=state.digest(broker.broker_definitions()),
        source_sha256=state.digest({str(p.relative_to(workspace.HOME)):hash_file(p)
            for p in sorted((workspace.HOME/"engine").glob("*.py"))}),
        broker_sha256=state.digest([hash_file(p) for p in sorted((ROOT/"engine").glob("creation*23.py"))]),
        sandbox=Path("/usr/bin/sandbox-exec").is_file())


def profile(adapter,assets=None):
    # Explicit allow list. macOS needs access to the root vnode for dyld.
    def rule(name,p):
        return "("+name+" "+json.dumps(str(p),ensure_ascii=False)+")"
    base=Path(sys.base_prefix).resolve()
    python=Path(sys.executable).resolve()
    roots=[base,python.parent]
    if "Xcode.app" in str(python):
        roots.append(Path("/Applications/Xcode.app/Contents/Developer"))
    if assets:
        roots.append(assets)
    paths=[adapter,python,Path("/"),Path("/dev/null"),Path("/dev/urandom"),Path("/private/etc/localtime")]
    ancestors=set(parent for p in paths+roots for parent in p.parents)
    return ("(version 1)(deny default)(allow sysctl-read)"
        "(allow process-exec "+rule("literal",python)+" "+rule("literal",base/"Resources/Python.app/Contents/MacOS/Python")+")"
        "(allow file-read-metadata "+" ".join(rule("literal",p) for p in ancestors)+")"
        '(allow file-read* (subpath "/usr") (subpath "/System") '+
        " ".join(rule("subpath",p) for p in roots)+" "+" ".join(rule("literal",p) for p in paths)+")")


def launch(adapter,assets,cwd):
    # Copy the adapter to a neutral location to avoid leaking tester filenames.
    script=cwd/"adapter.py"
    shutil.copyfile(adapter,script)
    args=["/usr/bin/sandbox-exec","-p",profile(script,assets),
          str(Path(sys.executable).resolve()),"-IBS",str(script)]
    if assets:
        args.append(str(assets))
    return subprocess.Popen(args,env={"LANG":"en_US.UTF-8","HOME":str(cwd),"TMPDIR":str(cwd)},
        cwd=cwd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
        start_new_session=True,bufsize=0)


class Transport:
    def __init__(self,proc):
        self.proc=proc
        self.buffer=b""

    def exchange(self,obj,deadline):
        data=memoryview(json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()+b"\n")
        while data:
            remaining=deadline-time.monotonic()
            if remaining<=0 or not select.select([], [self.proc.stdin],[],remaining)[1]:
                raise TimeoutError("adapter_timeout")
            count=os.write(self.proc.stdin.fileno(),data[:4096])
            data=data[count:]
        while b"\n" not in self.buffer:
            remaining=deadline-time.monotonic()
            if remaining<=0 or not select.select([self.proc.stdout],[],[],remaining)[0]:
                raise TimeoutError("adapter_timeout")
            part=os.read(self.proc.stdout.fileno(),65536)
            if not part:
                raise ValueError("adapter_closed")
            self.buffer+=part
            if len(self.buffer)>2**21:
                raise ValueError("adapter_output_too_large")
        line,_,self.buffer=self.buffer.partition(b"\n")
        message=json.loads(line,parse_constant=lambda c:None)
        if not isinstance(message,dict):
            raise ValueError("adapter_protocol")
        return message


def meter(run,message,latency,model):
    usage=message.get("usage")
    if not isinstance(usage,dict) or usage.get("model")!=model:
        raise ValueError("missing_model_usage")
    values={k:usage.get(k) for k in ("input_tokens","output_tokens","cost_usd")}
    if not all(type(v) in (int,float) and math.isfinite(v) and v>=0 for v in values.values()):
        raise ValueError("invalid_model_usage")
    if any(type(values[k]) is not int for k in ("input_tokens","output_tokens")):
        raise ValueError("invalid_model_tokens")
    path=store.folder(run)
    with store.locked(path):
        row=store.read(path)
        row.setdefault("model_usage",[]).append(dict(values,model=model,latency_ms=round(latency*1000,2)))
        for k in ("input_tokens","output_tokens","cost_usd"):
            row["usage"][k]=(row["usage"].get(k) or 0)+values[k]
        row["usage"]["tokens"]=row["usage"]["input_tokens"]+row["usage"]["output_tokens"]
        exceeded=broker.exhaust(row)
        store.save(path,row)
        if exceeded:
            raise ValueError("model_budget_exhausted")


def response(run,tool,args,images):
    result=broker.broker_invoke(run,tool,args)
    public=broker.redact(result)
    if not result["ok"] or not images:
        return public
    value=result["result"]
    paths=[]
    if tool=="frame.capture":
        paths.append(value["rgb"])
    if tool=="creation.offer":
        for item in value["candidates"]:
            if item["variant"]==args["plan"]["variant"]:
                paths.extend(v["after"] for v in item["views"][:3])
    if tool=="playtest.run" and value.get("preview_png"):
        paths.append(value["preview_png"])
    public["images"]=[]
    for p in paths:
        image=store.clean(Path(p),store.folder(run))
        if image.suffix==".png" and image.stat().st_size<=4*1024*1024:
            public["images"].append(dict(png=base64.b64encode(image.read_bytes()).decode(),id=broker.redact(p)))
    return public


def drive(config,judge=None):
    """One adapter process, one immutable baseline. The grader is host-owned."""
    opts=dict(config["request"],backend="external",model=config["model"])
    api.validate(opts,api.TOOLS["creation.start"][1])
    store.guard(opts)
    start=broker.dispatch("creation.start",opts)
    run=start["run_id"]
    tools=broker.broker_definitions()
    pending={"protocol":PROTOCOL,"task":broker.redact(start),"tools":tools,"model_settings":config.get("model_settings",{})}
    remaining=start["budget"]["max_seconds"]-start["usage"]["elapsed_s"]
    deadline=time.monotonic()+remaining
    receipts=[]
    failure=None
    protocol_error=False
    with tempfile.TemporaryDirectory() as tmp:
        proc=launch(Path(config["adapter"]).resolve(),
                    Path(config["assets"]).resolve() if config.get("assets") else None,Path(tmp).resolve())
        transport=Transport(proc)
        try:
            while True:
                t=time.monotonic()
                message=transport.exchange(pending,deadline)
                meter(run,message,time.monotonic()-t,config["model"])
                if "call" in message:
                    name=message["call"]
                    if not isinstance(name,str):
                        raise ValueError("invalid_tool")
                    pending=response(run,name,message.get("args",{}),message.get("images",False))
                    if not pending.get("ok") and pending["error"]["code"] in ("creation_budget","creation_paused"):
                        raise ValueError("creation_budget")
                elif "submit" in message:
                    view=broker.dispatch("review.compare",{"run_id":run})
                    selected=next((v for v in view["candidates"] if v["variant"]==message["submit"]),None)
                    if not selected or selected["status"]!="passed" or view["stale"]:
                        raise ValueError("candidate_not_valid")
                    if not judge:
                        receipts.append(dict(candidate_sha256=selected["content_sha256"],variant=selected["variant"],
                                             status="public_checks_only"))
                        break
                    started=time.monotonic()
                    result=judge(view,selected,len(receipts))
                    duration=time.monotonic()-started
                    deadline+=duration
                    path=store.folder(run)
                    with store.locked(path):
                        row=store.read(path)
                        if row.get("active"):
                            row["active"]+=duration
                        store.save(path,row)
                    receipts.append(result)
                    if result.get("passed") or result.get("hard_fail") or len(receipts)>=3:
                        break
                    pending={"ok":False,"error":{"code":result["category"]}}
                elif message.get("stop"):
                    failure="adapter_stopped"
                    break
                else:
                    raise ValueError("adapter_protocol")
        except (OSError,ValueError,KeyError,RuntimeError,state.Fault) as err:
            failure=err.info["code"] if isinstance(err,state.Fault) else type(err).__name__
            if isinstance(err,ValueError) and str(err).isidentifier():
                failure=str(err)
            protocol_error=True
        finally:
            broker._terminate(proc)
    path=store.folder(run)
    with store.locked(path):
        row=store.read(path)
        if row.get("active"):
            broker.stop(row,"paused" if protocol_error else row["status"])
        store.save(path,row)
    return dict(run_id=run,engine=start["engine_version"],model=config["model"],usage=row["usage"],
        audit=row["audit"],model_usage=row.get("model_usage",[]),base_sha256=start["base_sha256"],
        receipts=receipts,failure=failure,brief_sha256=state.digest(opts["brief"]),
        schema_sha256=state.digest(tools),report_type="independent" if judge else "integration_only")


def verify_ledger(record):
    """Match a local report against durable, independently re-read evidence."""
    run=record["run_id"]
    view=broker.dispatch("review.compare",dict(run_id=run))
    audit=view["audit"]
    usage=record["usage"]
    model=view["models"]
    if (record["base_sha256"]!=view["base_sha256"] or record["audit"]!=audit or
            record["model_usage"]!=model or record["model"]!=view["model"] or
            record["schema_sha256"]!=state.digest(broker.broker_definitions()) or
            record["brief_sha256"]!=state.digest(view["brief"]) or record["engine"]!=view["engine_version"] or
            usage!=view["usage"] or len(audit)!=usage["calls"]):
        raise ValueError("ledger_mismatch")
    for i,event in enumerate(audit):
        if event["seq"]!=i+1 or event["status"]=="reserved" or "result_sha256" not in event:
            raise ValueError("ledger_incomplete")
    for r in record["receipts"]:
        if not any(c["content_sha256"]==r["candidate_sha256"] and c["variant"]==r["variant"]
                   and c["status"]=="passed" for c in view["candidates"]):
            raise ValueError("receipt_mismatch")
    if model:
        for key in ("input_tokens","output_tokens","cost_usd"):
            if sum(m[key] for m in model)!=usage[key]:
                raise ValueError("usage_mismatch")
    return dict(run_id=run,ledger_verified=True,trace_sha256=state.digest(audit),stale=view["stale"],
                usage=usage,report_type="integration_only")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=("check","run","verify"))
    parser.add_argument("--project",type=Path)
    parser.add_argument("--request",type=Path,help="creation.start JSON")
    parser.add_argument("--adapter",type=Path)
    parser.add_argument("--assets",type=Path)
    parser.add_argument("--model")
    parser.add_argument("--legacy-22",action="store_true")
    parser.add_argument("--out",type=Path)
    parser.add_argument("--report",type=Path)
    args=parser.parse_args()
    setup(args.project,args.legacy_22)
    if args.mode=="verify":
        if not args.report or not args.project:
            parser.error("verify requires --project and --report")
        result=verify_ledger(json.loads(args.report.read_bytes()))
    elif args.mode=="check":
        result=dict(runtime(),inference="not_run",holdout_completed=0,required_holdout_trials=36)
    else:
        if not all((args.project,args.request,args.adapter,args.model)):
            parser.error("run requires --project, --request, --adapter and --model")
        result=drive(dict(request=json.loads(args.request.read_bytes()),adapter=args.adapter,
                          assets=args.assets,model=args.model))
    if args.out:
        store.save_file(args.out.resolve(),result)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return int(bool(result.get("failure")))


if __name__=="__main__":
    raise SystemExit(main())
