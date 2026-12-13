"""T04. Real MCP requests to three independent 2.3 worker processes, no shared scene."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.build_pressure23 import build
from engine import workspace, state, world23
from spatial_benchmark import test as spatial_test


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def roundtrip(project,tag,edit_id,loops,env):
    sequence=0
    times=[]
    metrics=[]
    cmd=[sys.executable,"-B",str(ROOT/"venus"),"--project",str(project),"mcp"]
    proc=subprocess.Popen(cmd,text=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE,env=env)
    try:
        def call(method,args):
            nonlocal sequence
            sequence+=1
            start=time.perf_counter()
            proc.stdin.write(json.dumps(dict(jsonrpc="2.0",id=sequence,method=method,params=args))+"\n")
            proc.stdin.flush()
            result=json.loads(proc.stdout.readline())
            elapsed=(time.perf_counter()-start)*1000
            assert result["id"]==sequence and "error" not in result,result
            if method=="initialize": return result["result"]["serverInfo"]
            body=result["result"]["structuredContent"]
            assert body["ok"],body
            return body["result"],round(elapsed,3)
        server=call("initialize",dict(protocolVersion="2025-11-25",capabilities={},clientInfo={"name":"T04","version":"1"}))
        before,_=call("tools/call",dict(name="world.summary"))
        window,_=call("tools/call",dict(name="world.stream",arguments=dict(center_xz=[5,5])))
        assert "0,0" in window["resident"]
        for n in range(loops+1):
            patch=dict(base_revision=before["revision"]+n,request_id=f"run-{tag}-{n}",
                       operations=[dict(op="translate",id=edit_id,delta_m=[.01,0,0],space="world")])
            r,ms=call("tools/call",dict(name="world.patch",arguments=patch))
            assert r["revision"]==before["revision"]+n+1 and r["dirty_cells"]==["0,0"]
            assert r["metrics"]["write_bytes"]>0 and r["metrics"]["validation"]=="local"
            if n:
                times.append(ms)
                metrics.append(r["metrics"])
            else:
                warmup=ms
        after,_=call("tools/call",dict(name="world.summary"))
        changed=[(a["id"],b["id"]) for a,b in zip(before["cells"],after["cells"]) if a!=b]
        assert changed==[("0,0","0,0")],changed
        stream,_=call("tools/call",dict(name="world.stream",arguments=dict(center_xz=[5,5])))
        assert stream["loaded"]==["0,0"],stream
        traversal=[]
        for z in range(-4,4):
            for x in (range(-4,4) if z%2==0 else range(3,-5,-1)):
                traversal.append((x,z))
        loaded=set()
        for x,z in traversal+list(reversed(traversal))+[traversal[0]]*3:
            stream,_=call("tools/call",dict(name="world.stream",arguments=dict(
                center_xz=[x*128+64,z*128+64],direction_xz=[1,0],max_cells=9,max_bytes=2*1024*1024)))
            assert stream["center_cell"] in stream["resident"] and len(stream["resident"])<=9
            assert stream["resident_json_bytes"]<=2*1024*1024
            loaded.add(stream["center_cell"])
        assert len(loaded)==64 and not stream["loaded"]
    finally:
        proc.stdin.close()
        assert proc.wait(timeout=15)==0
    with workspace.use_project(project):
        doc=state.load()
        assert state.content_hash(doc)==after["content_sha256"]
        assert len(doc["entities"])==after["entity_count"]==10000
        assert sum(len(e.get("decorations",[])) for e in doc["entities"])==50000
        for e in doc["entities"]:
            if e["id"]==edit_id:
                assert abs(e["offset_m"][0]-.01*(loops+1))<.000001
    p95=sorted(times)[math.ceil(.95*loops)-1]
    return dict(version=server["version"],run=tag,warmup_ms=warmup,p95_ms=p95,median_ms=statistics.median(times),
                mcp_samples_ms=times,metrics=metrics,untouched_cells=63,updated_cells=1,window_cells=9,
                traversal_cells=len(loaded),return_path_verified=True,stop_reload_count=len(stream["loaded"]),
                after_sha256=after["content_sha256"],within_budget=p95<=150)


def main(output,runs=3,loops=30,skip_spatial=False):
    report=dict(cpu=subprocess.check_output(["sysctl","-n","machdep.cpu.brand_string"],text=True).strip(),
                macOS=platform.mac_ver()[0],engine_sha256=digest(ROOT/"engine/world23.py"),runs=[],
                count=loops,method="MCP stdin/stdout + schema + local validation + sync commit + reply",
                workspace="Separate temporary worlds. 10k entities and 50k decoration instances.",
                studio_latency="Not measured in this script")
    with tempfile.TemporaryDirectory(prefix="venus-pressure-") as temp:
        base=Path(temp).resolve()
        env={k:v for k,v in os.environ.items() if not k.startswith("VENUS_")}
        env.update(TMPDIR=str(base),VENUS_SETTINGS_DIR=str(base/"settings"))
        for i in range(1,runs+1):
            fixture=build(base/f"run{i}")
            row=roundtrip(fixture["project"],i,fixture["edit_id"],loops,env)
            report["runs"].append(row)
            print(i,"P95",row["p95_ms"],flush=True)
            output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
        if not skip_spatial:
            exe=base/"venus-source"
            import shlex
            exe.write_text("#!/bin/sh\nshift\nexec "+shlex.quote(sys.executable)+" -B "+shlex.quote(str(ROOT/"venus"))+' "$@"\n')
            exe.chmod(0o700)
            report["native_sha256"]=digest(ROOT/"native/build/VenusEngine")
            row=report["spatial"]=spatial_test(exe,base,4000,loops)
            row["within_budget"]=row["median_ms"]["page"]<=200 and row["p95_ms"]["page"]<=300
            print("spatial",row["median_ms"],row["p95_ms"],flush=True)
    report["within_budget"]=all(r["within_budget"] for r in report["runs"]) and report.get("spatial",{}).get("within_budget",True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    if not report["within_budget"]:
        raise SystemExit("T04 budget exceeded")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("--runs",type=int,default=3)
    parser.add_argument("--loops",type=int,default=30)
    parser.add_argument("--skip-spatial",action="store_true")
    args=parser.parse_args()
    if args.output.exists() or min(args.runs,args.loops)<1:
        parser.error("Provide a fresh path and positive repeats")
    main(**vars(args))
