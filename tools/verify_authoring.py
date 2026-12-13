#!/usr/bin/env python3
"""Repeat the ten 2.2 authoring scenarios from clean snapshots. No background model service is required."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
TASKS = {
    "A01":"Find and move the new tree blocking the pavilion",
    "A02":"Level the branch road junction",
    "A03":"Curve the side road around the flowers",
    "A04":"Place lights along the road",
    "A05":"Generate a walkable stone arch",
    "A06":"Upgrade a group of arches",
    "A07":"Specify a target behind a wall",
    "A08":"Explain an unreachable goal",
    "A09":"Resume after another edit",
    "A10":"Deliver the coastal road and standalone game"
}

def dump(file,data):
    file.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n")

def hashes(path):
    return {str(p.relative_to(path)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(path.rglob("*")) if p.is_file() and p.name!=".DS_Store"}

def trial(task,source,out,round_id,choice=None):
    name=task+"-"+str(round_id)
    target=out/name
    args=[task,source,target]
    program="scene"
    if task in {"A07","A08"}:
        program="authoring_navigation"
        args=[task,target,"--source",source]
    if task in {"A05","A09","A10"}:
        program="delivery"
    cmd=[sys.executable,"-B",ROOT/"tests"/(program+".py"),*args]
    status=dict(task=task,round=round_id,ok=False,program=program)
    with tempfile.TemporaryDirectory(prefix="venus-case-") as tmp:
        env={k:v for k,v in os.environ.items() if not k.startswith("VENUS_") and k!="PYTHONOPTIMIZE"}
        env.update(TMPDIR=tmp,VENUS_SETTINGS_DIR=tmp+"/settings",VENUS_WORKER_IDLE_S="4",PYTHONDONTWRITEBYTECODE="1")
        if choice:
            status["decision"]=choice
            env["VENUS_TRIAL_PLAN"]=json.dumps(choice,ensure_ascii=False)
        start=time.monotonic()
        try:
            proc=subprocess.run(cmd,cwd=ROOT,env=env,text=True,capture_output=True,timeout=300)
            (out/(name+".log")).write_text(proc.stdout+"\n"+proc.stderr)
            result=json.loads(proc.stdout.strip().splitlines()[-1])
            if proc.returncode or result["task"]!=task or not result["ok"] or not 0<=result["repairs"]<=2 or result["tool_calls"]<=0:
                raise RuntimeError(result)
            status.update(ok=True,result=result,repairs=result["repairs"],tool_calls=result["tool_calls"])
        except Exception as exc:
            status.update(ok=False,error=str(exc))
        status["elapsed_s"]=round(time.monotonic()-start,3)
    return status

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path)
    p.add_argument("output",type=Path,help="use a new local directory outside cloud-sync folders for codesign")
    p.add_argument("--rounds",type=int,default=3)
    p.add_argument("--plans",type=Path,help="structured choices by independent agents, JSON with model, seed and rounds")
    args=p.parse_args()
    src=args.source.resolve()
    out=args.output.resolve()
    if args.rounds<1 or src==out or src in out.parents or not __debug__:
        p.error("Use one or more rounds, a new directory outside the project and Python assertions")
    scene=json.loads((src/"Scenes/main.json").read_bytes())
    assert len(scene["entities"])==145 and scene["revision"]==1
    out.mkdir(parents=True)
    known=hashes(src)
    inputs=[ROOT/"tests"/(n+".py") for n in ("scene","authoring_navigation","delivery","model_history")]
    inputs.extend([Path(__file__),ROOT/"tools/build_coast.py",ROOT/"tools/verify_coast.py",ROOT/"native/build/VenusEngine",
                   ROOT/"native/build/default.metallib",*sorted((ROOT/"engine").glob("*.py"))])
    report=dict(harness="deterministic scripted API scenarios",model=None,engine="3.0.0",
                seed=scene.get("seed"),tasks=TASKS,rounds=args.rounds,source=known,ok=False,
                scripts={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in inputs},runs=[])
    plans=None
    if args.plans:
        data=json.loads(args.plans.read_bytes())
        assert data["seed"]==scene["seed"] and len(data["rounds"])==args.rounds
        plans=data["rounds"]
        assert all(set(r)==set(TASKS) and all(r.values()) for r in plans)
        report.update(model=data["model"],harness="agent-chosen tool parameters + fixed fixtures and assertions",
                      prompt=(ROOT/"tools/examples/agent22.txt").read_text())
        dump(out/"plans.json",data)
    for idx in range(1,args.rounds+1):
        for task in TASKS:
            row=trial(task,src,out,idx,plans[idx-1][task] if plans else None)
            row["source_unchanged"]=hashes(src)==known
            if not row["source_unchanged"]:
                row.update(ok=False,error="Input project changed")
            print(idx,task,"PASS" if row["ok"] else "FAIL",row["elapsed_s"],flush=True)
            report["runs"].append(row)
            dump(out/"report.json",report)
            if not row["source_unchanged"]:
                raise RuntimeError(row["error"])
    runs=report["runs"]
    passed=sum(x["ok"] for x in runs)
    required=all(x["ok"] for x in runs if x["task"] in {"A06","A09","A10"})
    unchanged=all(hashlib.sha256(f.read_bytes()).hexdigest()==report["scripts"][str(f.relative_to(ROOT))] for f in inputs)
    report.update(ok=required and passed>=len(runs)*.9 and unchanged,passed=passed,total=len(runs),
                  first_passed=sum(x["ok"] and x["repairs"]==0 for x in runs),same_version=unchanged,
                  total_calls=sum(x.get("tool_calls",0) for x in runs),elapsed_s=round(sum(x["elapsed_s"] for x in runs),3))
    dump(out/"report.json",report)
    return 0 if report["ok"] else 1

if __name__=="__main__":
    sys.exit(main())
