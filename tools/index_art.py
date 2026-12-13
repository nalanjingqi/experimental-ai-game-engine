"""Rebuild the offline library after importing or updating the collections."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import library, workspace

def main():
    root = workspace.LIBRARY
    library.build_index(root, root / "library.sqlite3")
    print(json.dumps(library.search({"limit":1})["categories"], ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
