"""Metal attribution, LOD, independent shadow culling, contribution lighting and historical frame tests."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

HOME = Path(os.environ.get("VENUS_ENGINE_HOME", Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(HOME))
sys.path.insert(0, str(HOME / "tests"))
from engine import frames, state
import model_render as glb


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2))


def box(i, x, y, z, size=None):
    return dict(id=f"cube.{i}", guid=f"grid-{i:012d}", pick_code=i, cell_id="0,0", cell_revision=3, appearance_seed=i,
                name=f"cube {i}", kind="primitive", at=[x,z], at_y=y, yaw=0, tags=[], material={"base_color":"#859D63"},
                primitive={"shape":"box","anchor":"center","size_m":size or [0.76,0.76,0.22]},
                collision={"mode":"none"})


def capture(folder, entities, cam, name, target=0, w=480, h=300, cull=True, weather=None, low=False, layout='blank'):
    folder=folder/name
    folder.mkdir()
    doc = dict(id="render.id",revision=34,seed=23017,layout=layout,entities=entities,environment=weather or {})
    save(folder/"scene.json",doc)
    env=dict(os.environ, VENUS_CULL="1" if cull else "0",VENUS_QUALITY="low" if low else "high",
             VENUS_PROJECT=str(folder.parent/"Venus.venus"),VENUS_LIBRARY=str(HOME/"ArtLibrary"))
    proc=subprocess.run([glb.ENGINE,"--capture",folder/"scene.json",folder,"",str(w),str(h),str(target),"0",json.dumps(cam)],
                        env=env,capture_output=True,text=True,timeout=90)
    assert proc.returncode==0, proc.stderr
    stats=json.loads(proc.stdout.split("VENUS_GPU ")[-1])
    return folder,doc,stats


def ids(folder):
    return memoryview((folder/"ids.u32.raw").read_bytes()).cast("I")
