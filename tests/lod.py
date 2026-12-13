"""Distant batching must keep the original owner of every selected pixel."""
import os,json,sys,hashlib,tempfile,shutil
from pathlib import Path
import render as render
def run(out):
    out.mkdir(parents=True)
    if os.environ.get("VENUS_NATIVE_BIN"):render.glb.ENGINE=Path(os.environ["VENUS_NATIVE_BIN"])
    rows=[dict(render.box(101+i,3.0+i*3,1,2),primitive={"shape":"sphere","radius_m":.76+i*.04}) for i in range(4)]
    stats={}
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        for near,dist in [(False,51),(True,11)]:
            cam=dict(position=[7.5,1,dist],target=[7.5,1,2],fov=55)
            for cond in ("0","1"):
                os.environ["VENUS_MERGE_DISTANT"]=cond
                label=("near" if near else "far")+cond
                f,_,r=render.capture(root,rows,cam,label,w=480,h=270)
                ids=set(render.ids(f))
                assert ids=={0,101,102,103,104},ids
                if cond=="0":
                    baseline=(f/"ids.u32.raw").read_bytes()
                else:assert (f/"ids.u32.raw").read_bytes()==baseline
                stats[label]=dict(ids=sorted(ids),id_digest=hashlib.sha256(baseline).hexdigest(),
                        draws=r["draws_by_pass"],plan=r["draw_plan"],levels=r["lod_by_id"])
                if (f/"rgb.png").is_file():shutil.copyfile(f/"rgb.png",out/(label+".png"))
    assert stats["far1"]["draws"]["color"]<stats["far0"]["draws"]["color"],stats
    assert stats["far1"]["plan"]["merged_distant_draws"]==3
    assert stats["near1"]["plan"]["merged_distant_draws"]==0 and set(stats["near1"]["levels"].values())=={0}
    (out/"summary.json").write_text(json.dumps(dict(ok=True,stats=stats,sha256=hashlib.sha256(Path(render.glb.ENGINE).read_bytes()).hexdigest()),indent=2))
    print("C5",stats["far0"]["draws"]["color"],stats["far1"]["draws"]["color"],stats["near1"]["draws"]["color"])
if __name__=="__main__":run(Path(sys.argv[1]))
