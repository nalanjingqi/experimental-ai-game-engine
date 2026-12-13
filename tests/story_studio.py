"""F5/F6 process and UI smoke tests, never writing into the input project."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from engine import workspace,api,state


def run(original,out):
    out.mkdir(exist_ok=False,parents=True)
    with tempfile.TemporaryDirectory(prefix="venus-story25-") as temp:
        tmp=Path(temp).resolve()
        project=tmp/"sample"
        shutil.copytree(original,project,ignore=shutil.ignore_patterns("Proof",".venus"))
        workspace.select(project)
        h=state.content_hash(state.load())
        plan=api.call("story.route",dict(ending="end_rain"))
        (tmp/"plan.json").write_text(json.dumps(plan,ensure_ascii=False))
        sources=sorted(str(p) for p in (ROOT/"native/Sources").glob("*.swift") if p.name!="main.swift")
        exe=tmp/"workbench"
        subprocess.run(["swiftc","-O","-j","3","-swift-version","5","-parse-as-library","-module-name","VenusEngine",
                        *sources,Path(__file__).with_suffix(".swift").resolve(),"-o",exe],check=True,cwd=ROOT,timeout=500)
        home=tmp/"user";home.mkdir()
        env=workspace.runtime_env()
        env.update(HOME=str(home),CFFIXED_USER_HOME=str(home),VENUS_PYTHON=sys.executable,VENUS_CLI=str(ROOT/"venus"),
                   VENUS_NATIVE_BIN=str(ROOT/"native/build/VenusEngine"),VENUS_SETTINGS_DIR=str(tmp/"settings"),VENUS_NO_WORKER="1")
        reports=[]
        for phase in ("write","read","transition","editor"):
            editor=phase=="editor"
            p=subprocess.run([exe,workspace.MANIFEST if editor else workspace.SOURCE,out if editor else tmp/"plan.json",tmp,phase],
                             capture_output=True,text=True,env=env,cwd=ROOT,timeout=240)
            if p.returncode:raise RuntimeError((p.stdout+p.stderr)[:1750])
            if not editor:reports.append(json.loads(p.stdout.strip().splitlines()[-1]))
            print("PASS",phase,flush=True)
        ui=json.loads((out/"studio.json").read_bytes())
        assert ui["ok"] and len(ui["checks"])>=15,ui
        write,read,transition=reports
        assert transition["restored"] and 0<transition["partial_rate"]<.78
        assert write["saved"]==read["read"] and write["file"]==read["file"] and read["won"]
        workspace.select(original)
        assert state.content_hash(state.load())==h
        (out/"report.json").write_text(json.dumps(dict(ok=True,processes=reports,studio=ui,original_unchanged=True),ensure_ascii=False,indent=2))

if __name__=="__main__":
    run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
