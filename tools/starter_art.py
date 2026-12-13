"""Create an offline starter library from the procedural kit, tones and a tiled surface."""
from pathlib import Path
import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import frames


def preview(root, dest, item):
    bounds = item["details"]["bounds"]
    target = [(a+b)/2 for a,b in zip(*bounds)]
    radius = max(b-a for a,b in zip(*bounds))
    camera = dict(position=[target[0]+radius*.82, target[1]+radius*.42, target[2]+radius*1.35],
                  target=target, fov=46)
    entity = dict(id=item["id"], name=item["name"], kind="library", at=[0,0], pick_code=1,
                  asset={key:item[key] for key in ("category","file","id","name")}, tags=[])
    scene = dict(id="catalog", layout="blank", revision=0, seed=45, entities=[entity],
                 environment=dict(time_of_day_hours=14, weather="clear"))
    with tempfile.TemporaryDirectory() as temp:
        folder=Path(temp)
        source=folder/"scene.json"
        source.write_text(json.dumps(scene))
        env=dict(os.environ, VENUS_ENGINE_HOME=str(ROOT), VENUS_LIBRARY=str(root.resolve()))
        subprocess.run([frames.native_binary(),"--capture",str(source),temp,"","256","256","1","0",
                        json.dumps(camera)],env=env,check=True,capture_output=True,timeout=60)
        shutil.copyfile(folder/"rgb.png",dest)


def build(root):
    kitdir = ROOT / "engine/kit24"
    kit = json.loads((kitdir/"Kit.json").read_bytes())
    folder = root / "Starter"
    folder.mkdir(exist_ok=True,parents=True)
    catalog = root / "catalog"
    catalog.mkdir(exist_ok=True)
    entries = []

    def register(category, key, title, file, details, tags, thumbnail=None):
        row = dict(id=key, name=title, file=file.relative_to(root).as_posix(), category=category,
                   details=details, tags=tags, sha256=hashlib.sha256(file.read_bytes()).hexdigest(),
                   source="Venus starter generator")
        if thumbnail:
            row["thumbnail"]=thumbnail.relative_to(root).as_posix()
        entries.append(row)
        return row

    for kind, level, key, title in [
        ("cypress","lod0","veg.ridge_pine","Ridge Pine"),("cypress","lod1","veg.young_pine","Young Pine"),
        ("maple","lod0","veg.amber_maple","Amber Maple"),("pavilion","lod0","arch.pavilion","Wind Pavilion"),
        ("tower","lod0","arch.beacon","Mist Beacon"),("bridge","lod0","arch.bridge","Tide Bridge")]:
        model=kit[kind][level]
        target=folder/(key+".glb")
        thumb=target.with_suffix(".png")
        shutil.copyfile(kitdir/"Models"/(model["asset"].split(".")[1]+".glb"),target)
        tree=key.startswith("veg.")
        entry=register("vegetation" if tree else "architecture",key,title,target,
                       {k:model["stats"][k] for k in ("bounds","triangles")},["tree" if tree else "building",kind],thumb)
        preview(root,thumb,entry)

    for i,freq in enumerate([330,392,440,523,659],1):
        seconds=.5+i*.1
        rate=22050
        audio=folder/f"chime{i}.wav"
        with wave.open(str(audio),"wb") as stream:
            stream.setparams((1,2,rate,0,"NONE","not compressed"))
            data=bytearray()
            for n in range(round(rate*seconds)):
                t=n/rate
                phase=math.tau*t*freq
                envelope=min(1,t*120)*math.exp(-6*t/seconds)*max(0,1-t/seconds)
                sample=envelope*(math.sin(phase)+.24*math.sin(phase*2.01))
                data.extend(struct.pack("<h",round(sample*16384)))
            stream.writeframes(data)
        register("sfx",f"sfx.chime{i}",f"Chime {i}",audio,dict(duration_s=seconds,channels=1),["bell","tone"])
    tile=folder/"slate.png"
    rgb=bytearray()
    for y in range(128):
        for x in range(128):
            grain=(x*31+y*23+x*y*7)%17
            shade=grain if (x+(y//32)*16)%64>1 and y%32>1 else -32
            rgb.extend([117+shade,142+shade,154+shade])
    frames.write_png(tile,128,128,bytes(rgb),8,2,384)
    register("texture","tex.slate","Slate Tile",tile,dict(width=128,height=128,mips=1,layers=1),["stone"],tile)
    mat=folder/"slate.json"
    mat.write_text(json.dumps(dict(scalars=dict(roughness=.68,metallic=0),albedo="Starter/slate.png"),indent=2)+"\n")
    register("material","mat.slate","Slate",mat,dict(channels=["albedo"]),["stone"],tile)
    (catalog/"starter.jsonl").write_text("".join(json.dumps(row,sort_keys=True)+"\n" for row in entries))
    print(f"Built {len(entries)} library items")


if __name__=="__main__":
    build(Path(sys.argv[1]) if len(sys.argv)==2 else ROOT/"ArtLibrary")
