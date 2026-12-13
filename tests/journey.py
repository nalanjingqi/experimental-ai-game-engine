"""Run actual F5/F6 in two fresh processes with an isolated Application Support directory."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from engine import api,workspace


def run(project,output):
    workspace.select(project)
    output.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="venus-journey-") as directory:
        tmp=Path(directory).resolve()
        exe=tmp/"savecheck"
        swift=ROOT/"native/Sources"
        sources=sorted(str(p) for p in swift.glob("*.swift") if p.name!="main.swift")
        subprocess.run(["swiftc","-j","3","-Onone","-swift-version","5","-parse-as-library",
                        "-module-name","VenusEngine",*sources,Path(__file__).with_suffix(".swift").resolve(),
                        "-o",exe],cwd=ROOT,check=True,timeout=420)
        home=tmp/"home";home.mkdir()
        env=workspace.runtime_env()
        env.update(HOME=str(home),CFFIXED_USER_HOME=str(home))
        reports=[]
        for phase in ("write","read"):
            r=subprocess.run([exe,workspace.SOURCE,project/"Proof/adventure.json",tmp,phase],
                cwd=ROOT,capture_output=True,text=True,env=env,timeout=200)
            if r.returncode:raise RuntimeError((r.stdout+r.stderr)[:1800])
            reports.append(json.loads(r.stdout.strip().splitlines()[-1]))
        a,b=reports
        assert a["file"]==b["file"] and a["ticks"]==b["restoredTicks"] and b["won"]
        slot=next(tmp.rglob(a["file"]))
        for previous in (False,True):
            result=api.call("world.checkpoint",dict(path=str(slot),use_previous=previous))
            assert result["compatible"] and result["slot_name"]==a["file"] and result["surface_layer"]==-1
        print(reports,flush=True)
        (output/"report.json").write_text(json.dumps(dict(ok=True,previous=True,slot_name_matches=True,processes=reports),indent=2,ensure_ascii=False))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("project",type=Path)
    p.add_argument("output",type=Path)
    args=p.parse_args()
    run(args.project.resolve(),args.output.resolve())
