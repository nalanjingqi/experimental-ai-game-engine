"""Check a source checkout against its reviewed starter asset inventory."""
import argparse
import ast
import gzip
import hashlib
import json
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs/starter-assets.sha256"
PACKAGES = ("ArtLibrary", "Station", "engine/kit24")
BINARY = {".blend", ".glb", ".png", ".webp", ".wav", ".bin", ".gz"}
LOCAL = {".git", ".venv", ".venus", "build", "__pycache__"}
TEXT_TYPES = {".swift", ".metal", ".py", ".venus", ".json", ".jsonl", ".md", ".txt", ".sha256", ".command"}
PRIVATE = re.compile(rb"/(?:Users|home|private/var/folders)/[A-Za-z0-9_.-]+|[A-Za-z]:\\Users\\[A-Za-z0-9_.-]+")
SECRET = re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|gh[pousr]_[a-zA-Z0-9]{32,}|sk-[a-zA-Z0-9_-]{32,}")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def files():
    for path in sorted(ROOT.rglob("*")):
        name = path.relative_to(ROOT)
        if LOCAL.intersection(name.parts) or path.name in {".DS_Store", ".venus.lock"} or name.as_posix() == "ArtLibrary/library.sqlite3":
            continue
        require(not path.is_symlink(), f"Symlink in source tree {name}")
        require(name.as_posix().isascii(), f"Non-ASCII filename {name}")
        if path.is_file():
            yield path, name.as_posix()


def scan(deep):
    notice = ROOT / "LICENSE"
    require(notice.is_file() and notice.read_bytes().strip(), "Missing or empty project license")
    expected = {line.split("  ",1)[1]:line[:64] for line in MANIFEST.read_text().splitlines()}
    confirmed = set()
    files_seen = 0
    for path, name in files():
        files_seen += 1
        data = path.read_bytes()
        if name.startswith(tuple(f"{p}/" for p in PACKAGES)) or path.suffix.lower() in BINARY:
            require(hashlib.sha256(data).hexdigest() == expected.get(name), f"Unexpected or modified asset {name}")
            confirmed.add(name)
        if path.suffix == ".blend":
            if not deep:
                continue
            if data.startswith(b"\x28\xb5\x2f\xfd"):
                try:
                    import zstandard
                except ImportError:
                    raise ValueError("Deep Blender inspection requires the Python zstandard package")
                with path.open("rb") as stream, zstandard.ZstdDecompressor().stream_reader(stream) as reader:
                    data = reader.read(32 << 20)
                require(len(data) < 32 << 20, f"Unexpected Blender size {name}")
            require(data.startswith(b"BLENDER"), f"Invalid Blender file {name}")
        elif path.suffix == ".glb":
            magic,version,length,size,kind=struct.unpack("<4sIII4s",data[:20])
            require((magic,version,length,kind)==(b"glTF",2,len(data),b"JSON"),f"Invalid mesh {name}")
            data=data[20:20+size]
            model=json.loads(data)
            require(not any("uri" in item for key in ("buffers","images") for item in model.get(key,[])),
                    f"Nonembedded model reference {name}")
        elif path.suffix == ".gz":
            data=gzip.decompress(data)
        elif path.suffix not in BINARY:
            require(path.suffix in TEXT_TYPES or name in {"venus","Makefile","LICENSE",".gitignore",".gitattributes",
                                                              ".github/workflows/checks.yml"},
                    f"Unreviewed file type {name}")
            text = data.decode("utf-8")
            if name != "README.md" and not name.startswith("locales/"):
                require(not re.search(r"[\u3400-\u9fff]",text), f"Move translated text into locales in {name}")
            if path.suffix == ".py" or name == "venus":
                ast.parse(text, name)
            if path.suffix in (".json", ".venus"):
                json.loads(text)
            if path.suffix == ".jsonl":
                for row in text.splitlines():
                    json.loads(row)
        require(not PRIVATE.search(data), f"Local user path in {name}")
        require(not SECRET.search(data), f"Possible credential in {name}")
    require(confirmed == set(expected), "Missing inventoried assets " + str(sorted(set(expected)-confirmed)))
    return dict(files=files_seen, reviewed_assets=len(confirmed), blender_content=deep)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deep",action="store_true",help="Inspect compressed Blender workspaces too")
    try:
        print(json.dumps(scan(parser.parse_args().deep)))
    except (ValueError, OSError, SyntaxError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
