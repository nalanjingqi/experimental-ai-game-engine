"""Read-only MCP benchmark against synthetic, isolated Venus projects on macOS."""
import argparse
import hashlib
import json
import os
import platform
from pathlib import Path
import math
import statistics
import subprocess
import tempfile
import time


def fixture(path, n):
    path.mkdir()
    (path/"Venus.venus").write_text(json.dumps(dict(format="venus.workspace/1", name="Bench", scene="bench.json")))
    entities = [dict(id="ground", name="ground", at=[0,0], kind="blank_ground", tags=["ground"], pick_code=1)]
    for i in range(n):
        name = "box." + str(i)
        entities.append(dict(id=name, name=name, kind="primitive", tags=["bench"], pick_code=i+2,
                             at=[(i % 64 - 32)*1.5, (i // 64 - 32)*1.5], at_y=0,
                             collision={"mode":"auto"},
                             primitive={"shape":"box","anchor":"bottom","size_m":[1,1,1]}))
    for e in entities:
        e["material"] = {"base_color":"#729771","roughness":0.9}
    doc = dict(schema_version=1, layout="blank", id="main", name="Bench", seed=7241, revision=0, history=[],
               environment={}, entities=entities,
               cameras=[dict(id="camera.origin",name="view",position=[6,5,11],target=[0,0,0],fov=50)])
    (path/"bench.json").write_text(json.dumps(doc))


def test(exe, root, n, loops):
    proj = root/str(n)
    fixture(proj,n)
    env = {k:v for k,v in os.environ.items() if not k.startswith("VENUS_")}
    env.update(TMPDIR=str(root), VENUS_SETTINGS_DIR=str(root/"settings"), VENUS_WORKER_IDLE_S="30")
    cmd = [exe,"--cli","--project",proj/"Venus.venus"]
    proc = subprocess.Popen(cmd+["mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
    try:
        def call(method, args):
            nonlocal seq
            seq += 1
            msg = json.dumps(dict(jsonrpc="2.0",id=seq,method=method,params=args))+"\n"
            t0 = time.perf_counter()
            proc.stdin.write(msg)
            proc.stdin.flush()
            resp = json.loads(proc.stdout.readline())
            ms = 1000*(time.perf_counter()-t0)
            if "error" in resp or resp["id"]!=seq:
                raise RuntimeError(resp)
            return resp["result"], ms
        seq = 0
        server,_=call("initialize",dict(protocolVersion="2025-11-25",capabilities={},clientInfo={"name":"bench","version":"1"}))
        proc.stdin.write(json.dumps(dict(jsonrpc="2.0",method="notifications/initialized"))+"\n")
        ids = ["box."+str(i) for i in range(64)]
        base = dict(mode="bounds",kind="primitive",limit=64)
        queries = dict(page=base, by_id=dict(base,ids=ids), no_ground=dict(base,include_ground=False))
        times = {key:[] for key in queries}
        for turn in range(loops + 1):
            keys = list(queries)
            keys = keys[turn%3:]+keys[:turn%3]
            values = {}
            for key in keys:
                result, ms = call("tools/call",dict(name="scene.spatial",arguments=queries[key]))
                body = result["structuredContent"]
                if not body["ok"]:
                    raise RuntimeError(body)
                rec = body["result"]
                if rec["total"] != (64 if key=="by_id" else n) or len(rec["items"])!=64:
                    raise ValueError("unexpected page length or total")
                values[key] = rec["items"]
                if turn:
                    times[key].append(round(ms,3))
            if values["page"]!=values["by_id"] or not all(r["has_collider"] and "ground_y_m" in r for r in values["page"]):
                raise ValueError("page mismatch")
        return dict(boxes=n,entities=n+1,version=server["serverInfo"]["version"],item_equality=True,
                    p95_ms={k:sorted(v)[math.ceil(len(v)*.95)-1] for k,v in times.items()},
                    median_ms={k:statistics.median(v) for k,v in times.items()},samples_ms=times)
    finally:
        proc.stdin.close()
        proc.wait(timeout=15)
        subprocess.run(cmd+["worker.stop"],env=env,stdout=subprocess.DEVNULL,check=True,timeout=15)
