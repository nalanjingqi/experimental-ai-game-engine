#!/usr/bin/env python3
"""Verify the real exported game, with no source checkout or external asset paths in its environment."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
from build_coast import write, verify_walk


def verify_game(app, project, out, launch=False):
    out.mkdir(parents=True,exist_ok=False)
    app, project=app.resolve(), project.resolve()
    home=app/"Contents/Resources/Engine"
    exe=app/"Contents/MacOS/VenusEngine"
    snapshot=home/"Station/station.json"
    resources=json.loads((home.parent/"VenusResources.json").read_bytes())
    assert len(resources["models"])==6 and not list(home.rglob("*.blend"))
    assert not list(home.rglob("*.py")) and not list(home.rglob("coast-proposal.json"))
    report=dict(signature=False,standalone=True,sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
                release=resources,routes={})
    env={k:v for k,v in os.environ.items() if not k.startswith("VENUS_")}
    env.update(VENUS_ENGINE_HOME=str(home), VENUS_LIBRARY=str(home/"ArtLibrary"),
               VENUS_PROJECT=str(home/"Venus.venus"), VENUS_SCENE=str(snapshot))
    def run(name,cmd):
        p=subprocess.run(cmd,cwd=out,capture_output=True,text=True,timeout=180,env=env)
        (out/(name+".log")).write_text(p.stdout+"\n"+p.stderr)
        p.check_returncode()
        return p.stdout
    run("signature",["/usr/bin/codesign","--verify","--deep","--strict",app])
    report["signature"]=True
    if launch:
        result=run("launch",[app/"Contents/MacOS/Venus","--quit-after","30"])
        assert "VENUS_GAME_OK" in result, result[-500:]
        report["launched"]=True
    for key in ("route","coast"):
        route=json.loads((project/(key+".json")).read_bytes())
        folder=out/key
        folder.mkdir()
        opts={k:route[k] for k in ("actions","assertions")}
        assert all(a["type"] in ("wait","move_to") for a in opts["actions"])
        write(folder/"input.json",opts)
        stdout=run(key,[exe,"--playtest-custom",snapshot,folder,json.dumps(opts),"--headless"])
        raw=json.loads(next(line.split(" ",1)[1] for line in stdout.splitlines() if line.startswith("VENUS_CUSTOM_PLAYTEST ")))
        write(folder/"playtest.json",raw)
        assert raw["ok"] and len(raw["assertions"])==len(opts["assertions"])
        assert all(res["passed"] for res in raw["assertions"])
        assert all(res["ok"] for res in raw["action_results"])
        if key=="coast":
            report["crossings"]=verify_walk(folder/"trajectory.json")
        report["routes"][key]={k:raw[k] for k in ["ok","assertions","distance_m","duration_s","player_end_m"]}
    report["ok"]=True
    write(out/"results.json",report)
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ("app","project","output"):
        parser.add_argument(arg,type=Path)
    parser.add_argument("--launch",action="store_true")
    args=parser.parse_args()
    if not __debug__:parser.error("Assertions required")
    print(json.dumps(verify_game(args.app,args.project,args.output,args.launch),ensure_ascii=False))
