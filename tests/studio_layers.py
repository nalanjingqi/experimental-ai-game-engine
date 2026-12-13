import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from engine import workspace

def test(project,out):
    out.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory() as scratch:
        scratch=Path(scratch).resolve()
        cp=scratch/"test"
        shutil.copytree(project,cp,ignore=shutil.ignore_patterns("Proof",".venus"))
        workspace.select(cp)
        exe=scratch/"editor"
        sources=sorted(str(f) for f in (ROOT/"native/Sources").glob("*.swift") if f.name!="main.swift")
        subprocess.run(["swiftc","-j","2","-Onone","-swift-version","5","-parse-as-library","-module-name","VenusEngine",
                        *sources,Path(__file__).with_suffix(".swift").resolve(),"-o",exe],cwd=ROOT,check=True,timeout=420)
        env=workspace.runtime_env()
        env.update(VENUS_SETTINGS_DIR=str(scratch/"settings"),VENUS_NO_WORKER="1",VENUS_PYTHON=sys.executable,
                   VENUS_CLI=str(ROOT/"venus"),VENUS_NATIVE_BIN=str(ROOT/"native/build/VenusEngine"))
        r=subprocess.run([exe,cp/"Venus.venus",out],env=env,capture_output=True,cwd=ROOT,timeout=150,text=True)
        if r.returncode:raise RuntimeError((r.stdout+r.stderr)[-1260:])
        report=json.loads((out/"report.json").read_bytes())
        print(report)
        assert report["ok"] and len(report["checks"])>=10

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("project",type=Path)
    p.add_argument("output",type=Path)
    a=p.parse_args()
    test(a.project.resolve(),a.output.resolve())
