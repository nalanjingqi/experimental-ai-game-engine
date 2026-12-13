"""Resolve and dynamically switch the portable authoring workspace separately from the installed runtime."""
from .i18n import tr
from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile

HOME = Path(os.environ.get("VENUS_ENGINE_HOME", Path(__file__).resolve().parents[1])).expanduser().resolve()
GAME = HOME / "Station"
STATION_MOTION = ("Rigs/PlayerRig.json", "Animation/PlayerMotion.json", "Rigs/TrailBot.glb",
                  "Animation/PlayerClipIndex.json", "Animation/PlayerClipData.bin")

MANIFEST: Path
PROJECT: dict
DEFAULT_SCENE: Path
ROOT: Path
SOURCE: Path
LIBRARY: Path


def manifest_path(value):
    p = Path(value).expanduser().resolve()
    return p / "Venus.venus" if p.is_dir() else p


def read_manifest(path):
    doc = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(doc, dict) or doc.get("format") != "venus.workspace/1"
            or not isinstance(doc.get("name"), str) or not doc["name"].strip()
            or not isinstance(doc.get("scene"), str) or not isinstance(doc.get("library", "ArtLibrary"), str)):
        raise ValueError(tr("Expected a Venus.venus manifest"))
    scene = (path.parent / doc["scene"]).resolve()
    if not scene.is_relative_to(path.parent) or not scene.is_file():
        raise ValueError(tr("Editable scene missing"))
    return doc, scene


def discover():
    explicit = os.environ.get("VENUS_PROJECT")
    if explicit:
        return manifest_path(explicit)
    for directory in (Path.cwd(), *Path.cwd().parents):
        candidate = directory / "Venus.venus"
        if candidate.is_file():
            return candidate.resolve()
    return HOME / "Venus.venus"


def resolve(project_path=None, scene_override=None, library_override=None):
    manifest = manifest_path(project_path) if project_path is not None else discover()
    project, default_scene = read_manifest(manifest)
    root = manifest.parent
    source = Path(scene_override).expanduser().resolve() if scene_override else default_scene
    local_library = (root / project.get("library", "ArtLibrary")).resolve()
    if library_override:
        library = Path(library_override).expanduser().resolve()
    else:
        library = (local_library if local_library.is_dir() else HOME / "ArtLibrary").resolve()
    return manifest, project, default_scene, root, source, library


def _apply(state_tuple):
    global MANIFEST, PROJECT, DEFAULT_SCENE, ROOT, SOURCE, LIBRARY
    MANIFEST, PROJECT, DEFAULT_SCENE, ROOT, SOURCE, LIBRARY = state_tuple


def select(project_path, scene_path=None, library_path=None):
    from .state import Fault
    try:
        resolved = resolve(project_path, scene_override=scene_path, library_override=library_path)
    except (OSError, ValueError, KeyError) as err:
        raise Fault(
            "project_invalid",
            str(err),
            project=str(project_path),
            hint=tr("Provide a valid project directory or Venus.venus file or use project.create."),
        ) from err
    _apply(resolved)
    return {
        "project": str(MANIFEST),
        "name": PROJECT["name"],
        "source": str(SOURCE),
        "library": str(LIBRARY),
    }


@contextmanager
def use_project(project_path=None):
    if not project_path:
        yield
        return
    previous = (MANIFEST, PROJECT, DEFAULT_SCENE, ROOT, SOURCE, LIBRARY)
    select(project_path)
    try:
        yield
    finally:
        _apply(previous)


def reload_from_env():
    _apply(
        resolve(
            os.environ.get("VENUS_PROJECT"),
            scene_override=os.environ.get("VENUS_SCENE"),
            library_override=os.environ.get("VENUS_LIBRARY"),
        )
    )


reload_from_env()


def station_motion_file(relative):
    local = LIBRARY / relative
    return local if local.is_file() else HOME / "ArtLibrary" / relative


def create(destination, name, template, open_project=False):
    from .state import Fault
    if not name.strip():
        raise Fault("invalid_params", tr("Project name required"))
    target = Path(destination).expanduser().resolve()
    if target.exists():
        raise Fault(
            "project_exists",
            tr("New projects require an unused folder"),
            path=str(target),
            hint=tr("Choose a new path or use project.open."),
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".venus-project-") as staging:
        folder = Path(staging) / "project"
        (folder / "Scenes").mkdir(parents=True)
        if template == "station":
            scene = json.loads((GAME / "station.json").read_bytes())
            scene.update(name=name, revision=0, history=[])
        elif template == "sandbox":
            scene = {
                "schema_version": 1,
                "layout": "blank",
                "id": "main",
                "name": name,
                "revision": 0,
                "seed": 7241,
                "history": [],
                "environment": {"time_of_day_hours": 11.5, "weather": "clear", "wind_speed_mps": 2.5},
                "cameras": [
                    {"id": "camera.origin", "name": "Design View", "position": [9, 6.5, 14], "target": [0, 1.0, 0], "fov": 50},
                    {"id": "camera.overview", "name": "Bird's Eye", "position": [20, 18, 22], "target": [0, 0.5, 0], "fov": 48},
                ],
                "entities": [
                    {
                        "id": "ground",
                        "name": "Editable Terrain",
                        "kind": "blank_ground",
                        "tags": ["ground", "terrain", "walkable"],
                        "pick_code": 1,
                        "at": [0, 0],
                        "material": {"base_color": "#7D9B5A", "roughness": 0.9},
                        "terrain": {
                            "size_m": [80.0, 80.0],
                            "resolution": 80,
                            "base_y_m": 0.0,
                            "stamps": [
                                {"type": "noise", "amplitude_m": 0.9, "frequency": 0.045, "seed": 7241, "octaves": 3},
                                {"type": "flatten", "center_xz": [0.0, 0.0], "radius_m": 8.0, "blend_m": 5.0, "target_y_m": 0.0},
                            ],
                        },
                    },
                    {
                        "id": "actor.player",
                        "name": "Player",
                        "kind": "player",
                        "tags": ["player", "actor"],
                        "pick_code": 2,
                        "at": [0, 5],
                        "material": {"base_color": "#5B8E7D", "roughness": 0.72},
                        "player": {"move_speed_mps": 4.6, "sprint_speed_mps": 7.2, "jump_speed_mps": 5.4, "use_mannequin": True},
                    },
                ],
            }
        else:
            scene = {
                "schema_version": 1,
                "layout": "blank",
                "id": "main",
                "name": name,
                "revision": 0,
                "seed": 7241,
                "history": [],
                "environment": {"time_of_day_hours": 12, "weather": "clear", "wind_speed_mps": 3},
                "cameras": [{"id": "camera.origin", "name": "Design View", "position": [6, 5, 11], "target": [0, 0.7, 0], "fov": 50}],
                "entities": [
                    {
                        "id": "ground",
                        "name": "Ground",
                        "kind": "blank_ground",
                        "tags": ["ground", "walkable"],
                        "pick_code": 1,
                        "at": [0, 0],
                        "material": {"base_color": "#86927B", "roughness": 0.9},
                    }
                ],
            }
        (folder / "Scenes/main.json").write_text(json.dumps(scene, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        spec = {"format": "venus.workspace/1", "name": name, "scene": "Scenes/main.json"}
        (folder / "Venus.venus").write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        folder.rename(target)
    result = {"project": str(target / "Venus.venus"), "source": str(target / "Scenes/main.json"), "template": template}
    if open_project:
        opened = select(target / "Venus.venus")
        result["opened"] = True
        result["library"] = opened["library"]
    return result


def runtime_env():
    env = os.environ.copy()
    env.update(
        VENUS_ENGINE_HOME=str(HOME),
        VENUS_PROJECT=str(MANIFEST),
        VENUS_LIBRARY=str(LIBRARY),
        VENUS_SCENE=str(SOURCE),
    )
    return env
