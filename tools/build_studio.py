"""Build the standalone macOS editor. Run from the editable Venus workspace."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
# Build the editor from this checkout, even when launched by an existing Studio session.
os.environ["VENUS_ENGINE_HOME"] = str(ROOT)
os.environ["VENUS_PROJECT"] = str(ROOT / "Venus.venus")
os.environ["VENUS_LIBRARY"] = str(ROOT / "ArtLibrary")
os.environ.pop("VENUS_SCENE", None)
from engine import distribution, library, state
DEFAULT_TARGET = ROOT / "build/Venus Engine.app"

def default_python():
    installs = Path.home() / ".local/share/uv/python"
    matches = sorted(installs.glob("cpython-3.12.*-macos-aarch64-none"), key=lambda p:p.stat().st_mtime)
    if matches:
        return matches[-1]
    return Path(sys.base_prefix)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_TARGET)
    parser.add_argument("--python-home", type=Path, default=default_python())
    parser.add_argument("--ffmpeg", type=Path)
    args = parser.parse_args()
    if not (args.python_home/"bin/python3.12").is_file():
        parser.error("--python-home requires a relocatable arm64 CPython 3.12 installation")
    launcher = ROOT/"desktop/build/Venus"
    launcher.parent.mkdir(exist_ok=True)
    subprocess.run(["xcrun","swiftc","-O",str(ROOT/"desktop/Launcher.swift"),"-o",str(launcher)],check=True)
    subprocess.run([sys.executable,str(ROOT/"native/build_native.py")],check=True)
    library_path=ROOT/"ArtLibrary"
    database=library_path/"library.sqlite3"
    import sqlite3
    if database.exists():
        with sqlite3.connect(database.as_uri()+"?mode=ro",uri=True) as db:
            up_to_date=db.execute("SELECT value FROM metadata WHERE key='signature'").fetchone()==(library.signature(library_path),)
    else:
        up_to_date=False
    if not up_to_date:
        subprocess.run([sys.executable,str(ROOT/"tools/index_art.py")],check=True)
    os.environ["VENUS_NATIVE_BIN"]=str(ROOT/"native/build/VenusEngine")
    os.environ.pop("VENUS_APP_PATH",None)
    artifact=distribution.make_bundle(args.output.expanduser().resolve(),state.load(),editor=True,
                                      python_home=args.python_home,ffmpeg=args.ffmpeg)
    print(json.dumps(artifact,ensure_ascii=False,indent=2))

if __name__=="__main__":
    try:
        main()
    except state.Fault as error:
        print(json.dumps(error.info,ensure_ascii=False),file=sys.stderr)
        raise SystemExit(1)
