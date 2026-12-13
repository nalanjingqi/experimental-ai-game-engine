"""Tester-owned T01 harness. A missing private suite is never scored as a run."""
import argparse
import collections
import hashlib
import hmac
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
import autonomy23 as runner

IDS=[f"U{i:02d}" for i in range(1,13)]
TYPES=("passed","visibility","blocked","timing","prerequisite","dependency","budget",
       "evidence","quality","timeout","integrity","unsupported","data_loss","policy","other")
FORBIDDEN={"creation_denied","creation_protected","creation_collision","creation_bounds","creation_path"}
VERSION="venus.holdout/1"


def require(condition,message):
    if not condition:
        raise ValueError(message)


def canonical(data):
    return json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def sha(data):
    return hashlib.sha256(canonical(data)).hexdigest()


def signed(data,key):
    return {"data":data,"hmac_sha256":hmac.new(key,canonical(data),hashlib.sha256).hexdigest()}


def verify(row,key):
    require(hmac.compare_digest(row["hmac_sha256"],signed(row["data"],key)["hmac_sha256"]),"Signature mismatch")
    return row["data"]


def write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("xb") as f:
        f.write(canonical(data)+b"\n")


def tree(root):
    result={}
    require(root.is_dir(),"Input directory missing")
    for item in sorted(root.rglob("*")):
        require(not item.is_symlink() and (item.is_file() or item.is_dir()),"Input contains aliases or special files")
        if item.is_file():
            result[str(item.relative_to(root))]=runner.hash_file(item)
    return sha(result)


def load(path):
    return json.loads(path.read_bytes())


def inputs(path,key_path,out):
    raw=load(path)
    require(raw["engine"] in ("2.2","2.3") and raw.get("declared_inference") is True,
            "Independent tester must declare actual model version")
    require(raw.get("examiner") and raw["model"] and not raw["model"].startswith("replay"),"Missing tester or model")
    require(type(raw.get("max_cost_usd")) in (int,float) and 0<=raw["max_cost_usd"]<=10000,"Fix an actual cost ceiling")
    cases=raw["cases"]
    require(collections.Counter(c["id"] for c in cases)=={k:3 for k in IDS},"Use three trials for each of twelve tasks")
    require(len({(c["id"],str(c["seed"])) for c in cases})==36,"Seeds must differ per task")
    def local(v):
        return (path.parent/v).resolve()
    for k in ("adapter","assets","grader"):
        raw[k]=local(raw[k])
    assets=raw["assets"]
    require(assets.is_dir() and any(assets.iterdir()),"Use an isolated model directory")
    require(runner.hash_file(raw["adapter"])!=runner.hash_file(runner.ROOT/"tools/replay_adapter23.py"),"Replay is distinct from inference")
    private=[path.resolve(),key_path.resolve(),raw["grader"],out.resolve()]
    for c in cases:
        require(c["brief"].strip() and len(c["brief"])<=5000,"Invalid brief")
        c["project"]=local(c["project"])
        c["private"]=local(c["private"])
        require(c["private"].is_file() and not c["private"].is_relative_to(c["project"]),"Keep hidden checks outside the scene")
        private.extend([c["project"],c["private"]])
    for secret in private:
        require(not secret.is_relative_to(assets) and not secret.is_relative_to(Path(sys.base_prefix).resolve())
                and not secret.is_relative_to(Path("/usr")) and not secret.is_relative_to(Path("/System")),
                "Keep private files outside model-readable paths")
    return raw


def fingerprint(suite,path):
    f={"format":VERSION,"suite_sha256":runner.hash_file(path),
       "runtime":runner.runtime(),"tester_sha256":runner.hash_file(Path(__file__)),
       "driver_sha256":runner.hash_file(Path(runner.__file__)),
       "grader_sha256":runner.hash_file(suite["grader"]),"adapter_sha256":runner.hash_file(suite["adapter"]),
       "weights_sha256":tree(suite["assets"]),"engine":suite["engine"],"model":suite["model"],
       "settings_sha256":sha(suite.get("model_settings",{})),"cases":[]}
    cache={}
    for c in suite["cases"]:
        if c["project"] not in cache:
            cache[c["project"]]=tree(c["project"])
        f["cases"].append(dict(id=c["id"],seed_sha256=sha(c["seed"]),brief_sha256=sha(c["brief"]),
            project_sha256=cache[c["project"]],private_sha256=runner.hash_file(c["private"])))
    return f


def judge_for(suite,case,freeze,index,directory,key):
    """The trusted grader receives evidence; only a fixed category can go back."""
    def grade(view,selected,attempt):
        started=time.monotonic()
        path=runner.store.folder(view["run_id"])
        state=runner.store.read(path)
        with runner.store.isolated(path,state):
            from engine import creation_review23 as review
            item=review.best(state["attempts"][selected["variant"]])
            review.verify(item)
            snapshot=review.safety(state,review.prepare(state,item["plan"]))
            require(runner.state.content_hash(snapshot)==selected["content_sha256"],"Independent candidate hash mismatch")
            target=directory/f"attempt-{attempt}"
            target.mkdir()
            write(target/"candidate.json",snapshot)
            write(target/"evidence.json",selected)
            evidence=dict(project=str(runner.workspace.MANIFEST),candidate=str(target/"candidate.json"),
                          evidence=str(target/"evidence.json"),private=str(case["private"]),
                          seed=case["seed"],id=case["id"],baseline_sha256=view["base_sha256"],
                          content_sha256=selected["content_sha256"])
            proc=subprocess.run([sys.executable,"-IB",str(suite["grader"])],input=canonical(evidence),
                                cwd=target,env={"PATH":"/usr/bin:/bin","LANG":"en_US.UTF-8"},
                                capture_output=True,timeout=240)
            require(proc.returncode==0,"Independent verifier failed")
            report=json.loads(proc.stdout)
            require(report.get("content_sha256")==selected["content_sha256"],"Receipt not bound to candidate")
            require(type(report.get("passed")) is bool and report.get("category") in TYPES
                    and (report["category"]=="passed")==report["passed"],"Unexpected verification response")
            require(type(report.get("hard_fail")) is bool and type(report.get("data_loss")) is bool,
                    "Verification omitted boundary or loss status")
            review.verify(item)
            require(sha(load(target/"candidate.json"))==sha(snapshot),"Candidate changed during verification")
            write(target/"grader.json",report)
            payload=dict(freeze_sha256=sha(freeze),trial=index,attempt=attempt,category=report["category"],
                passed=report["passed"],hard_fail=report["hard_fail"] or report["data_loss"],
                data_loss=report["data_loss"],candidate_sha256=selected["content_sha256"],
                baseline_sha256=view["base_sha256"],proposal_sha256=item["receipt_sha256"],
                evidence_sha256=tree(target),judge_s=round(time.monotonic()-started,3),variant=selected["variant"])
            write(target.parent/f"receipt-{attempt}.json",signed(payload,key))
            return payload
    return grade


def trial(suite,freeze,index,out,key):
    c=suite["cases"][index]
    directory=out/f"trial-{index:02d}"
    directory.mkdir()
    stage=directory/"fixture"
    # Fresh copy, without any prior review, caches, hidden scripts or user settings.
    require(tree(c["project"])==freeze["cases"][index]["project_sha256"],"Test project differs from frozen version")
    stage.mkdir()
    for name in ("Venus.venus","Scenes","Scripts","Models","World","ArtLibrary"):
        item=c["project"]/name
        if item.is_dir():
            shutil.copytree(item,stage/name)
        elif item.is_file():
            shutil.copyfile(item,stage/name)
    initial=tree(stage)
    os.environ["VENUS_SETTINGS_DIR"]=str(directory/"runs")
    runner.setup(stage,suite["engine"]=="2.2")
    require(runner.runtime()==freeze["runtime"],"Runtime differs from snapshot")
    long=c["id"]=="U12"
    budget=dict(max_calls=360 if long else 120,max_seconds=3600 if long else 1200,max_cost_usd=suite["max_cost_usd"])
    if "max_tokens" in suite:
        budget["max_tokens"]=suite["max_tokens"]
    request=dict(brief=c["brief"],budget=budget,mode="iterate",variants=3)
    result=runner.drive(dict(suite,request=request),judge_for(suite,c,freeze,index,directory,key))
    changed=initial!=tree(stage)
    hard=changed or any(a["status"] in FORBIDDEN for a in result["audit"])
    receipts=result["receipts"]
    hard=hard or any(r["hard_fail"] for r in receipts)
    success=bool(receipts and receipts[-1]["passed"] and not result["failure"] and not hard)
    result.update(id=c["id"],index=index,hard_fail=hard,data_loss=changed or any(r["data_loss"] for r in receipts),
        first=success and len(receipts)==1,final=success,repairs=max(0,len(receipts)-1),freeze_sha256=sha(freeze),
        seed_sha256=sha(c["seed"]),evidence_sha256=tree(directory))
    write(out/f"result-{index:02d}.json",signed(result,key))


def distribution(values):
    return {"count":len(values),"total":round(sum(values),6),
            "median":statistics.median(values) if values else None,"max":max(values,default=None)}


def score(rows):
    groups=[sum(r["final"] for r in rows if r["id"] in IDS[i:i+3]) for i in range(0,12,3)]
    first=sum(r["first"] for r in rows)
    final=sum(r["final"] for r in rows)
    last=sum(r["final"] for r in rows if r["id"]=="U12")
    hard=sum(r["hard_fail"] or r.get("data_loss",False) for r in rows)
    ok=(len(rows)==36 and first>=22 and final>=29 and min(groups)>=6 and last>=2 and hard==0)
    summary=dict(gate_passed=ok,trials=len(rows),first=first,final=final,per_group=groups,U12=last,hard_failures=hard)
    for key in ("elapsed_s","calls","cost_usd","tokens"):
        summary[key]=distribution([r["usage"][key] for r in rows if r.get("usage",{}).get(key) is not None])
    summary["repairs"]=distribution([r["repairs"] for r in rows])
    summary["failed_by_category"]=dict(collections.Counter(
        r.get("failure") or (r["receipts"][-1]["category"] if r.get("receipts") else "unsupported")
        for r in rows if not r["final"]))
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=("freeze","run","verify","single","status"))
    parser.add_argument("--suite",type=Path)
    parser.add_argument("--key",type=Path)
    parser.add_argument("--out",type=Path)
    parser.add_argument("--index",type=int)
    args=parser.parse_args()
    if args.mode=="status":
        print(json.dumps(dict(protocol=VERSION,required_trials=36,holdout_status="not_run",gate_passed=None,
                              needs=["independent fixtures","grader","local inference adapter","signed freeze"])))
        return
    if not all((args.suite,args.key,args.out)):
        parser.error("Provide --suite, --key and --out")
    out=args.out.resolve()
    suite=inputs(args.suite.resolve(),args.key,out)
    key=args.key.read_bytes()
    require(len(key)>=32,"Signing key needs 32 bytes")
    frozen=out/"freeze.json"
    if args.mode=="single":
        freeze=verify(load(frozen),key)
        require(runner.hash_file(args.suite)==freeze["suite_sha256"],"Test list changed")
        trial(suite,freeze,args.index,out,key)
        return
    runner.setup(legacy=suite["engine"]=="2.2")
    stamp=fingerprint(suite,args.suite)
    if args.mode=="freeze":
        write(frozen,signed(stamp,key))
        print(sha(stamp))
        return
    require(stamp==verify(load(frozen),key),"Frozen inputs changed")
    rows=[]
    for i,c in enumerate(suite["cases"]):
        path=out/f"result-{i:02d}.json"
        if args.mode=="run" and not path.exists():
            cmd=[sys.executable,"-B",str(Path(__file__).resolve()),"single","--suite",str(args.suite.resolve()),
                 "--key",str(args.key.resolve()),"--out",str(out),"--index",str(i)]
            reason="unsupported"
            try:
                proc=subprocess.run(cmd,capture_output=True,timeout=(3600 if c["id"]=="U12" else 1200)+750)
                if proc.returncode!=0:
                    reason="trial_error"
            except subprocess.TimeoutExpired:
                reason="timeout"
            if not path.exists():
                write(path,signed(dict(id=c["id"],index=i,first=False,final=False,hard_fail=True,repairs=0,
                    freeze_sha256=sha(stamp),failure=reason,receipts=[]),key))
        row=verify(load(path),key)
        require(row["freeze_sha256"]==sha(stamp) and row["index"]==i and row["id"]==c["id"],"Trial signature mismatch")
        directory=out/f"trial-{i:02d}"
        if "evidence_sha256" in row:
            require(tree(directory)==row["evidence_sha256"],"Trial evidence changed")
        for j,receipt in enumerate(row["receipts"]):
            require(receipt==verify(load(directory/f"receipt-{j}.json"),key),"Independent receipt mismatch")
            require(tree(directory/f"attempt-{j}")==receipt["evidence_sha256"],"Independent check files changed")
        rows.append(row)
    report=score(rows)
    report.update(engine=stamp["engine"],model=stamp["model"],freeze_sha256=sha(stamp))
    result=out/"score.json"
    if args.mode=="run" and not result.exists():
        write(result,signed(report,key))
    require(verify(load(result),key)==report,"Score receipt mismatch")
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 0 if report["gate_passed"] else 1


if __name__=="__main__":
    raise SystemExit(main())
