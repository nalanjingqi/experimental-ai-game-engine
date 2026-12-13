#!/usr/bin/env python3
"""Create a deterministic tiled load fixture in a NEW workspace (never overwrite)."""
import argparse
import copy
import json
from pathlib import Path
import random
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from engine import state, workspace, world23


def build(directory,entities=10000,decorations=50000,side=8,cell_size=128,seed=23017):
    directory=Path(directory).expanduser().absolute()
    if directory.exists() or directory.is_symlink():
        raise ValueError("Project directory must be unused")
    total=side*side
    if not (1<=side<=32 and total*2+1<=entities<=world23.MAX_ENTITIES and
            0<=decorations<=1_000_000 and cell_size in (64,128,256)):
        raise ValueError("Invalid load test dimensions or counts")
    directory.parent.mkdir(parents=True,exist_ok=True)
    rnd=random.Random(seed)
    colors=["#8E866D","#80915D","#6B7D51","#636D58","#B89B70","#6B8461"]
    with tempfile.TemporaryDirectory(dir=directory.parent,prefix=".pressure-") as tmp:
        stage=Path(tmp)/"world"
        workspace.create(stage,"Kilometer Grid • Partition Stress Test","sandbox")
        with workspace.use_project(stage):
            scene=state.load()
            ground,player=scene["entities"]
            items=[]
            scene.update(entities=items,seed=seed)
            def add(item):
                item["pick_code"]=len(items)+1
                items.append(item)
            player["at"]=[1,1]
            add(player)
            for i in range(total):
                x,z=i%side-side//2,i//side-side//2
                a,b=x*cell_size,z*cell_size
                cell=f"{i:04d}"
                tile=copy.deepcopy(ground)
                tile.update(id="ground" if x==z==0 else "ground."+cell,name="Meadow {0}, {1}".format(f"{x}", f"{z}"),
                            at=[a+cell_size/2,b+cell_size/2],
                            terrain=dict(size_m=[cell_size]*2,resolution=32,base_y_m=0,stamps=[]))
                add(tile)
                def position():
                    # Leave a continuous crossing route through all tiles.
                    def axis(start):
                        v=round(rnd.uniform(3,cell_size-3),3)
                        return start+v
                    return [axis(a),axis(b)]
                def box(index,at):
                    return dict(id=f"box.{cell}.{index:05d}",name="sign" if index==0 else "Shrub",
                                tags=["landmark"] if index==0 else ["foliage"],kind="primitive",at=at,
                                primitive=dict(shape="box",size_m=[.58,1.35,.58]),
                                collision=dict(mode="none"),physics=dict(body="static"),
                                material=dict(base_color=colors[index%len(colors)],roughness=.92))
                host=box(0,[a+5,b+5])
                host["decorations"]=[]
                for _ in range(decorations//total+(i<decorations%total)):
                    px,pz=position()
                    host["decorations"].append([px,0,pz,rnd.randrange(360),round(rnd.uniform(.18,.58),3)])
                add(host)
                extra=entities-2*total-1
                for j in range(extra//total+(i<extra%total)):
                    add(box(j+1,position()))
            assert len(items)==entities
            state.validate_scene(scene)
            workspace.SOURCE.write_text(json.dumps(scene,ensure_ascii=False,separators=(",",":"))+"\n")
            result=world23.enable(cell_size)
            assert result["cells"]==total
            check=world23.dispatch("world.summary",{})
            assert check["decoration_count"]==decorations
            assert check["content_sha256"]==state.content_hash(state.load())
        if directory.exists():
            raise ValueError("Destination exists")
        stage.rename(directory)
    return dict(project=str(directory/"Venus.venus"),world_id=result["world_id"],seed=seed,
                cells=total,entity_count=entities,decoration_count=decorations,
                size_m=side*cell_size,cell_size_m=cell_size,content_sha256=result["content_sha256"],
                edit_id=f"box.{side//2*side+side//2:04d}.00000")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    parser.add_argument("--entities",type=int,default=10000)
    parser.add_argument("--decorations",type=int,default=50000)
    parser.add_argument("--side",type=int,default=8)
    parser.add_argument("--cell-size",type=int,default=128)
    parser.add_argument("--seed",type=int,default=23017)
    print(json.dumps(build(**vars(parser.parse_args())),ensure_ascii=False,indent=2))
