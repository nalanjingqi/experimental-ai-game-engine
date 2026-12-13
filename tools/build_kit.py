"""Rebuild the seven original modular props from primitive recipes using Blender."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import modules23, workspace


def portable(value, project):
    if isinstance(value, dict):
        return {key: portable(v, project) for key, v in value.items()}
    if isinstance(value, list):
        return [portable(v, project) for v in value]
    if isinstance(value, str) and value.startswith(str(project) + "/"):
        return Path(value).relative_to(project).as_posix()
    return value


def build(target):
    if target.exists():
        raise FileExistsError(f"Choose an unused output directory: {target}")
    with tempfile.TemporaryDirectory() as scratch:
        project = Path(scratch).resolve() / "kit"
        workspace.create(project, "Modular props", "sandbox")
        with workspace.use_project(project):
            kit = {}
            for kind in ["tower", "cypress", "bridge", "pavilion", "boat", "maple", "ring"]:
                kit[kind] = modules23.generate(dict(kind=kind, style="lagoon",
                    lod=kind in ("tower", "bridge", "cypress", "maple")))
        target.mkdir(parents=True)
        shutil.copytree(project / "Models", target / "Models",
                        ignore=shutil.ignore_patterns(".*", "*.blend1"))
        (target / "Kit.json").write_text(json.dumps(portable(kit, project), indent=2) + "\n")


if __name__ == "__main__":
    # Blender persists the home directory in its saved workspace, even in factory mode.
    from engine import modeling
    executable = modeling._blender()
    if executable:
        os.environ["VENUS_BLENDER"] = str(executable)
    os.environ["HOME"] = "/tmp"
    build(Path(sys.argv[1]) if len(sys.argv) == 2 else ROOT / "engine/kit24")
