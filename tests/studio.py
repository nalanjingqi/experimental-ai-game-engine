#!/usr/bin/env python3
"Test AppKit in a temporary project on a graphical macOS session."
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=ROOT / "native/build/VenusEngine")
    parser.add_argument("--models", action="store_true", help="Generate two models in Blender and test search, placement and replacement")
    parser.add_argument("--output", type=Path, help="Empty directory for reports and screenshots")
    options = parser.parse_args()
    engine = options.binary.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="studio-edit-") as temp:
        project = Path(temp) / "Test"
        report = (options.output or Path(temp) / "Report").resolve()
        if report.is_dir() and any(report.iterdir()):
            raise ValueError("Output directory must be empty")
        env = {**os.environ, "VENUS_NO_WORKER":"1", "TMPDIR":temp, "VENUS_ENGINE_HOME": str(ROOT), "VENUS_NATIVE_BIN": str(engine),
               "VENUS_CLI": str(ROOT / "venus"), "VENUS_PYTHON": sys.executable,
               "VENUS_STUDIO_DRAFT_TEST": "1", "VENUS_STUDIO_EXTENDED_TEST": "1", "VENUS_STUDIO_MODEL_TEST": str(int(options.models))}
        for key in ("VENUS_PROJECT", "VENUS_SCENE", "VENUS_LIBRARY"):
            env.pop(key, None)

        def cli(method, params):
            target = ["--project", str(project)] if project.exists() else []
            proc = subprocess.run([sys.executable, str(ROOT / "venus"), *target, method,
                                   json.dumps(params, ensure_ascii=False)], cwd=ROOT, env=env,
                                  stdout=subprocess.PIPE, text=True, timeout=180)
            data = json.loads(proc.stdout)
            assert data["ok"], data
            return data["result"]

        cli("project.create", {"name": "Studio Test", "template": "blank", "directory": str(project)})
        second = Path(temp) / "Other"
        cli("project.create", {"name": "Second Project", "template": "blank", "directory": str(second)})
        env["VENUS_STUDIO_SECOND_PROJECT"] = str(second / "Venus.venus")
        initial = cli("project.describe", {})["content_sha256"]
        if options.models:
            for i in range(2):
                cli("model.generate", {"name": "Test Model" + str(i), "parts": [
                    {"shape": "box", "size_m": [1+i,1,1], "at_xyz": [0,0.5,0], "bevel_m": 0.03}
                ]})
        subprocess.run([str(engine), "--studio", str(project / "Venus.venus"), "--smoke-out", str(report)],
                       cwd=ROOT, env=env, check=True, timeout=190)
        data = json.loads((report / "studio_smoke.json").read_text(encoding="utf-8"))
        required = {"language_menu", "localized_panel", "restore_scene", "drafts_restore_scene", "proposal_atomic_accept", "road_marker_resync", "brush_reload_1cm"}
        if options.models:
            required.update({"blender_source_reopened", "source_batch_skip_locked", "source_prior_version"})
        assert data["ok"] and all(data["checks"].get(key) for key in required), data
        assert (report / "review.png").stat().st_size > 10000
        if options.models:
            assert (report / "model_versions.png").stat().st_size > 10000
        assert cli("project.describe", {})["content_sha256"] == initial, "Initial scene not restored"
        assert (report / "studio_panels.png").stat().st_size > 10000
        assert json.loads((second / "Scenes/main.json").read_text(encoding="utf-8"))["revision"] == 1


if __name__ == "__main__":
    main()
