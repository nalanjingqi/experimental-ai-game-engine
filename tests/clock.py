"""Compile the runtime with a deterministic clock test entry point in a temporary directory."""
from pathlib import Path
import json
import math
import os
import subprocess
import shutil
import sys
import tempfile

home=Path(os.environ.get("VENUS_ENGINE_HOME", Path(__file__).resolve().parents[1]))
out=Path(sys.argv[1]).resolve()
out.mkdir(exist_ok=True,parents=True)
with tempfile.TemporaryDirectory(prefix="venus-clock-") as d:
    copied = Path(d)/"Sources"
    shutil.copytree(home/"native/Sources",copied)
    src=sorted(p for p in copied.rglob("*.swift") if p.name!="main.swift")
    target=Path(d)/"VenusClock"
    subprocess.run(["swiftc","-j","4","-O","-swift-version","5","-parse-as-library",
                    "-module-name","VenusEngine",*src,Path(__file__).with_suffix(".swift"),"-o",target,
                    "-framework","Metal","-framework","AVFoundation","-framework","JavaScriptCore"],check=True)
    data=json.loads(subprocess.check_output([target],timeout=120))
    points=[row["position"] for row in data["runs"]]
    max_distance=max(math.dist(a,b) for a in points for b in points)
    data["max_pair_distance_m"]=max_distance
    (out/"clock.json").write_text(json.dumps(data,ensure_ascii=False,indent=2))
    assert max_distance<=.25 and len(points)==9
    for row in data["runs"]:
        assert row["time_error_s"]<=.5 and row["jump_presses"]==60 and row["travelled_m"]>0
        assert row["dropped_ticks"]==0 and row["catchup_frames"]>0
    assert data["overload"]=={"ticks":8,"discarded_ticks":52}
    print(json.dumps(data,ensure_ascii=False))
