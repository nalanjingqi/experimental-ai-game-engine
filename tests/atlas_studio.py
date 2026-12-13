"""Cross-process F5/F6, corrupted regions, Studio tools and gesture tests."""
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
from engine import api,workspace,state


def main(original,app,out,compiled):
    out.mkdir(exist_ok=False,parents=True)
    with tempfile.TemporaryDirectory(prefix="venus-atlas-studio-") as temp:
        tmp=Path(temp).resolve()
        project=tmp/"fixture"
        shutil.copytree(original,project,ignore=shutil.ignore_patterns("Proof",".venus"))
        workspace.select(project)
        original_hash=state.content_hash(state.load())
        plan=api.call("atlas.route",dict(ending="confluence"))
        (tmp/"plan.json").write_text(json.dumps(plan,ensure_ascii=False))
        if compiled is None:
            sources=sorted(str(p) for p in (ROOT/"native/Sources").glob("*.swift") if p.name!="main.swift")
            compiled=tmp/"workbench"
            subprocess.run(["swiftc","-O","-j","4","-swift-version","5","-parse-as-library","-module-name","VenusEngine",
                            *sources,Path(__file__).with_suffix(".swift").resolve(),"-o",compiled],check=True,cwd=ROOT,timeout=650)
        home=tmp/"user";home.mkdir()
        env=workspace.runtime_env()
        env.update(HOME=str(home),CFFIXED_USER_HOME=str(home),VENUS_PYTHON=sys.executable,VENUS_CLI=str(ROOT/"venus"),
                   VENUS_NATIVE_BIN=str(ROOT/"native/build/VenusEngine"),VENUS_SETTINGS_DIR=str(tmp/"settings"),VENUS_NO_WORKER="1")
        scene=app/"Contents/Resources/Engine/Station/station.json"
        # Never touch the signed bundle, even during fault injection.
        shutil.copytree(scene.parent,tmp/"damaged")
        bad=tmp/"damaged/station.json"
        index=json.loads(bad.read_bytes())["region_index"]
        first=next(a["entity"] for a in plan["actions"] if a.get("entity") in ("east","west"))
        target=next(e for e in index if e["layer"]==(2 if first=="east" else 1))
        (bad.parent/"Regions"/(target["sha256"]+".json")).write_bytes(b"[]" + b" "*(target["size"]-2))
        reports={}
        for phase in ("write","read","broken","editor"):
            editor=phase=="editor"
            source=workspace.MANIFEST if editor else bad if phase=="broken" else scene
            p=subprocess.run([compiled,source,out if editor else tmp/"plan.json",tmp,phase],
                             capture_output=True,text=True,env=env,cwd=ROOT,timeout=270)
            (out/(phase+".log")).write_text(p.stdout+p.stderr)
            if p.returncode:raise RuntimeError((p.stdout+p.stderr)[:1450])
            if not editor:reports[phase]=json.loads(p.stdout.strip().splitlines()[-1])
            if phase=="write":
                slot=Path(reports[phase]["file"])
                check=api.call("world.checkpoint",dict(path=str(slot)))
                assert check["compatible"] and check["slot_name"]==slot.name,check
                reports["slot"]=check["slot_name"]
            print("PASS",phase,flush=True)
        ui=json.loads((out/"studio.json").read_bytes())
        assert ui["ok"] and len(ui["checks"])>=18,ui
        write=reports["write"];read=reports["read"]
        assert write["saved"]==read["read"] and write["file"]==read["file"] and read["won"]
        assert reports["broken"]["preserved"]
        workspace.select(original)
        assert state.content_hash(state.load())==original_hash
        (out/"report.json").write_text(json.dumps(dict(ok=True,processes=reports,studio=ui,original_unchanged=True),ensure_ascii=False,indent=2))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for field in ("project","app","out"):parser.add_argument(field,type=Path)
    parser.add_argument("--compiled",type=Path)
    args=parser.parse_args()
    main(args.project.resolve(),args.app.resolve(),args.out.resolve(),args.compiled)
