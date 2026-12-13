"""Build movable macOS bundles containing their own rendering and scripting runtimes."""
from .i18n import tr
import ctypes
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import struct
import subprocess
import tempfile
import zipfile

from . import models, state, workspace
from .state import Fault


def copy_tree(source,dest):
    # APFS copy-on-write keeps both copies independent on first modification.
    source,dest=Path(source),Path(dest)
    clone=ctypes.CDLL(None,use_errno=True).clonefile
    if clone(os.fsencode(source),os.fsencode(dest),0)==0:return
    if dest.exists():raise OSError(ctypes.get_errno(),"clonefile",str(dest))
    if source.is_dir():shutil.copytree(source,dest,symlinks=True,copy_function=copy_tree)
    else:shutil.copy2(source,dest)


def dump_json(path,doc):
    path.write_text(json.dumps(doc,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


STATION_ONLY_PROFILES = {
    "creek_profile.json",
    "driftwood_profile.json",
    "raft_profile.json",
    "sail_profile.json",
    "steering_profile.json",
}


def shared_source(src, dst, editor, blank_game=False):
    dst.mkdir(parents=True)
    for item in src.iterdir():
        if item.name.startswith(".") or item.is_dir() or item.suffix.lower() != ".json" or item.name == "station.json":
            continue
        if blank_game and item.name in STATION_ONLY_PROFILES:
            continue
        shutil.copy2(item, dst / item.name)


def resolve_assets(doc):
    from . import logic
    from .library import member
    todo = {host[prop]["file"] for host in [doc, *doc["entities"]] for prop in ("asset", *state.ART_SLOTS.values()) if host.get(prop)}
    project_models = {}
    for ent in doc["entities"]:
        for asset in (ent.get("asset",{}),ent.get("lod_asset",{})):
            if asset.get("category") != "model":
                if asset.get("file"):todo.add(asset["file"])
                continue
            rel = asset["file"]
            if rel not in project_models:
                path = models.model_path(asset["id"])
                if rel != "Models/" + path.name:
                    raise Fault("model_path_invalid", tr("Model path mismatch"), id=ent["id"])
                project_models[rel] = path
                todo.discard(rel)
    todo.update(e["treeline_model"]["sprite"] for e in doc["entities"] if e.get("treeline_model"))
    todo.update(logic.collect_gameplay_assets(doc))
    if any(e["kind"] == "traveler" or (e["kind"] == "player" and e.get("player", {}).get("use_mannequin", True)) for e in doc["entities"]):
        todo.update(key for key in workspace.STATION_MOTION if workspace.station_motion_file(key).is_file())
    result={}
    def strings(obj):
        if isinstance(obj,str):yield obj
        elif isinstance(obj,dict):
            for key,val in obj.items():
                if key not in ("source","source_path","raw","raw_file"):yield from strings(val)
        elif isinstance(obj,list):
            for val in obj:yield from strings(val)
    while todo:
        rel=todo.pop()
        if rel in result:continue
        path=workspace.station_motion_file(rel) if rel in workspace.STATION_MOTION else member(rel)
        if not path.is_file():raise Fault("asset_dependency_missing",tr("Referenced asset missing from export"),file=rel)
        result[rel]=path
        data=None
        if path.suffix.lower() in (".json",".gltf"):
            data=json.loads(path.read_bytes())
        elif path.suffix.lower()==".glb":
            with path.open("rb") as f:
                magic,version,_length,n,kind=struct.unpack("<4sIIII",f.read(20))
                if magic==b"glTF" and version==2 and kind==0x4e4f534a:data=json.loads(f.read(n))
        for token in strings(data):
            if len(token)>1024 or token.startswith("data:") or Path(token).suffix.lower() not in (".png",".jpg",".jpeg",".webp",".ogg",".wav",".bin",".json",".gltf",".glb"):continue
            for possible in (token,(Path(rel).parent/token).as_posix()):
                try:child=member(possible)
                except Fault:continue
                if child.is_file():
                    if possible not in result:todo.add(possible)
                    break
    return {**result, **project_models}


def binary_paths():
    bundle = os.environ.get("VENUS_APP_PATH")
    if bundle:
        mac = Path(bundle) / "Contents/MacOS"
        res = Path(bundle) / "Contents/Resources"
        ml = res / "default.metallib" if (res / "default.metallib").is_file() else mac / "default.metallib"
        if (mac / "Venus").is_file() and (mac / "VenusEngine").is_file() and ml.is_file():
            return mac / "Venus", mac / "VenusEngine", ml
    from .frames import native_binary
    nb = Path(native_binary())
    return workspace.HOME / "desktop/build/Venus", nb, nb.parent / "default.metallib"


def _sign_error(message, stderr):
    details = stderr[-1500:]
    hint = (tr("Synced folders may add Finder metadata. Use ~/Applications") + " " +
            tr("or export a .zip and extract locally in Applications."))
    if "resource fork" in stderr or "Finder information" in stderr:
        return Fault("sign_failed", message, detail=details, hint=hint)
    return Fault("sign_failed", message, detail=details)


def make_bundle(target, doc, editor=False, python_home=None, ffmpeg=None):
    if target.suffix.lower() != ".app":
        raise Fault("invalid_output", tr("Output must end in .app"))
    if target.exists() or target.is_symlink():
        raise Fault("output_exists", tr("Destination already exists"), path=str(target))
    target.parent.mkdir(parents=True, exist_ok=True)
    launcher, native_bin, metallib = binary_paths()
    if not launcher.is_file():
        raise Fault("launcher_missing", tr("Build the desktop launcher first"))
    if not native_bin.is_file() or not metallib.is_file():
        raise Fault("runtime_missing", tr("Run python3 native/build_native.py first"))
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".venus-build-") as tmp:
        app = Path(tmp) / target.name
        resources = app / "Contents/Resources"
        mac = app / "Contents/MacOS"
        mac.mkdir(parents=True)
        resources.mkdir()
        home = resources / "Engine"
        home.mkdir()
        bundle_id = "org.venusengine.engine" if editor else "org.venusengine.game." + hashlib.sha256(doc["id"].encode()).hexdigest()[:12]
        info = {
            "CFBundleExecutable": "Venus",
            "CFBundleIdentifier": bundle_id,
            "CFBundleName": target.stem,
            "CFBundleDisplayName": target.stem,
            "CFBundleVersion": "300",
            "CFBundleShortVersionString": "3.0.0",
            "CFBundlePackageType": "APPL",
            "LSMinimumSystemVersion": "13.0",
            "NSHighResolutionCapable": True,
            "NSPrincipalClass": "NSApplication",
            "LSApplicationCategoryType": "public.app-category.developer-tools" if editor else "public.app-category.games",
        }
        icon = workspace.HOME / "desktop/Venus.icns"
        if icon.exists():
            shutil.copy2(icon, resources / "Venus.icns")
            info["CFBundleIconFile"] = "Venus.icns"
        (app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
        (resources / "VenusLaunch.plist").write_bytes(plistlib.dumps({"mode": "studio" if editor else "game"}))
        shutil.copy2(launcher, mac / "Venus")
        shutil.copy2(native_bin, mac / "VenusEngine")
        shutil.copy2(metallib, resources / "default.metallib")
        shared_source(workspace.GAME, home / "Station", editor, blank_game=(not editor and doc.get("layout") == "blank"))
        snapshot=dict(doc)
        if not editor:
            from .pages24 import split
            snapshot,streaming=split(doc,home/"Station")
            snapshot.update(revision=0,history=[])
        dump_json(home/"Station/station.json",snapshot)
        dump_json(home/"Venus.venus",{"format":"venus.workspace/1","name":doc["name"],"scene":"Station/station.json","library":"ArtLibrary"})
        shutil.copytree(workspace.HOME / "locales", home / "locales")
        assets={}
        if editor:
            shutil.copytree(workspace.HOME/"engine",home/"engine",ignore=shutil.ignore_patterns("__pycache__","*.pyc"))
            shutil.copy2(workspace.HOME/"venus",home/"venus")
            if icon.exists():
                (home/"desktop").mkdir()
                shutil.copy2(icon,home/"desktop/Venus.icns")
            copy_tree(workspace.LIBRARY,home/"ArtLibrary")
            python_dir=resources/"Python"
            (python_dir/"bin").mkdir(parents=True)
            shutil.copy2(python_home/"bin/python3.12",python_dir/"bin/python3.12")
            shutil.copytree(python_home/"lib/python3.12",python_dir/"lib/python3.12",symlinks=False,
                            ignore=shutil.ignore_patterns("site-packages","__pycache__","test","tests","idlelib","ensurepip","tkinter","turtledemo","config-*"))
            if ffmpeg:
                shutil.copy2(ffmpeg,mac/"venus-ffmpeg")
        else:
            from . import model_sources
            from .studio23 import readiness
            audit = readiness(doc)
            dump_json(resources/"VenusBuild.json",dict(audit,engine="3.0.0",streaming=streaming,channel="local",signature="ad-hoc"))
            assets=resolve_assets(doc)
            sources=model_sources.manifest(doc)
            # Keep editor metadata in the receipt. Ship only attribution and
            # immutable build IDs, never source locations or unused versions.
            provenance = {"format":"venus.release-resources/1","scene_sha256":state.content_hash(doc),
                          "models":[{k:row[k] for k in ("asset","name","logical_id","version","rights","license","origin") if k in row}
                                    for row in sources["items"]],
                          "library":[{"file":key,"rights":"unverified"} for key in sorted(assets) if not key.startswith("Models/")]}
            dump_json(resources/"VenusResources.json",provenance)
            for rel,source in assets.items():
                dest = home / rel if source.parent == workspace.ROOT / "Models" else home / "ArtLibrary" / rel
                dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(source,dest)
        # Keep the engine license at the same path in source and packaged Studio.
        # A game exported from Studio must inherit the original notice as well.
        shutil.copy2(workspace.HOME / "LICENSE", home / "LICENSE")
        legal=workspace.HOME/"desktop/licenses"
        if legal.is_dir():shutil.copytree(legal,resources/"Licenses")
        for attribute in ("com.apple.FinderInfo","com.apple.ResourceFork"):
            subprocess.run(["/usr/bin/xattr","-dr",attribute,str(app)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        sign=subprocess.run(["/usr/bin/codesign","--force","--deep","--verbose=2","--sign","-",str(app)],capture_output=True,text=True)
        if sign.returncode:raise _sign_error(tr("App signing failed"), sign.stderr)
        verify=subprocess.run(["/usr/bin/codesign","--verify","--deep","--strict",str(app)],capture_output=True,text=True)
        if verify.returncode:raise _sign_error(tr("App verification failed"), verify.stderr)
        app.rename(target)
    return {"app":str(target),"platform":"macOS","architecture":"arm64","scene":doc["id"],"source_revision":doc["revision"],
            "source_sha256":state.content_hash(doc),"included_dependencies":sorted(assets),"signature":"ad-hoc",
            **({"model_sources":sources,"library_review":provenance["library"]} if not editor else {})}


def export_game(output):
    path = Path(output).expanduser()
    if path.suffix.lower() not in (".app", ".zip") or path.stem in ("", ".", ".."):
        raise Fault("invalid_output", tr("Use .app or .zip for game output"))
    target = path.parent.resolve() / path.name
    if target.exists() or target.is_symlink():
        raise Fault("output_exists", tr("Destination already exists"), path=str(target))
    doc = state.load()
    if target.suffix.lower() == ".app":
        return make_bundle(target, doc)
    # File providers may attach FinderInfo to a bundle at any time. Sign and
    # verify locally, and only publish a completed ZIP to the chosen directory.
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="venus-export-") as local, \
            tempfile.TemporaryDirectory(prefix=".venus-archive-", dir=target.parent) as stage:
        app = Path(local) / (target.stem + ".app")
        result = make_bundle(app, doc)
        archive = Path(stage) / "game.zip"
        # ditto omits the UTF-8 flag on Chinese member names. This game
        # bundle contains regular files only. ZipFile preserves POSIX modes,
        # streams large GLBs and marks non-ASCII paths in both headers.
        try:
            with zipfile.ZipFile(archive,"x",compression=zipfile.ZIP_DEFLATED,allowZip64=True) as output_zip:
                for item in [app,*sorted(app.rglob("*"))]:
                    if item.is_symlink():
                        raise Fault("archive_failed",tr("Unexpected symlink inside game"),file=str(item.relative_to(app)))
                    output_zip.write(item,item.relative_to(app.parent).as_posix())
        except (OSError,RuntimeError,ValueError,zipfile.LargeZipFile) as exc:
            raise Fault("archive_failed",tr("Cannot archive game"),detail=str(exc)) from exc
        with archive.open("rb") as stream:
            digest = hashlib.sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        try:
            os.link(archive, target)
        except FileExistsError:
            raise Fault("output_exists", tr("Destination already exists"), path=str(target))
        result.pop("app")
        return dict(result, archive=str(target), bundle=app.name, archive_sha256=digest.hexdigest(),
                    archive_bytes=archive.stat().st_size)
