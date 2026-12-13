"""Original parametric kits shared by the editor, autonomous tools and the valley."""
import math
from . import modeling

def recipe(kind, style="lagoon", length=8.0, simple=False):
    ivory,wood,deep,roof,brass,glass,green,pale = (
        ("#F5E8C8","#895135","#203946","#2A7876","#FFB64E","#A5FFF0","#28624F","#66A978") if style=="lagoon" else
        ("#FFF1DA","#66423D","#412E4D","#9D423C","#FFA15E","#FFF0C3","#794252","#DF7336"))
    parts=[]
    def add(shape,at,color,glow=0,**kw):
        mat=dict(base_color=color,roughness=.54,metallic=.38 if color==brass else 0)
        if glow: mat.update(emission_color=color,emission_energy=glow)
        parts.append(dict(id="p"+str(len(parts)),shape=shape,at_xyz=at,material=mat,**kw))
    def box(x,y,z,a,b,c,color,rot=0):
        add("box",[x,y,z],color,size_m=[a,b,c],rotation_deg=[0,0,rot])
    def drum(y,r,h,col,light=0):
        add("cylinder",[0,y,0],col,light,radius_m=r,height_m=h,segments=12)
    def lathe(col,coords):
        add("lathe",[0,0,0],col,profile_m=coords,segments=12)
    plugs=[]; bounds=[1,1,1]
    if kind=="tower":
        bounds=[8,24,8]
        lathe(wood,[[4,0],[4,1],[3,2],[2.25,13],[3.6,14],[3.6,14.8],[2.15,15]])
        lathe(ivory,[[3,2.05],[2.28,13.05],[2.44,13.32]])
        drum(1.4,3.8,.36,brass);drum(14.7,3.7,.23,brass)
        drum(16.9,1.3,3.7,glass,2.4)
        lathe(roof,[[4.4,19],[3.8,19.35],[2,20],[.45,22],[.18,24]])
        drum(19.0,4.32,.18,brass);drum(23.9,.27,.8,brass)
        add("torus",[0,25,0],brass,.6,radius_m=1.2,tube_m=.12,rotation_deg=[90,0,0],segments=28)
        if not simple:
            for i in range(12):
                t=math.pi*i/6;a,b=math.cos(t),math.sin(t)
                for r,y,h,w,c in [(2.7,7.8,11,.17,deep),(2.14,17,4,.18,wood),(3.44,15.45,1.35,.10,brass)]:
                    box(a*r,y,b*r,w,h,w,c)
                add("box",[a*2.54,11.2,b*2.54],glass,1.2,size_m=[.33,1.35,.33])
            for y,r in ((3,3.06),(3.6,3),(8,2.8),(12.6,2.6),(15.9,3.48),(18.6,2.33),(21.6,1.05)):
                drum(y,r,.18,brass)
        plugs=[[0,0,4],[0,14.84,3.5]]
    elif kind=="bridge":
        bounds=[4.4,1.6,length];plugs=[[0,0,-length/2],[0,0,length/2]]
        n=1 if simple else max(2,round(length/.5))
        for i in range(n):
            box(0,-.09,(i+.5)*length/n-length/2,4,.18,length/n*.96,wood if i%3 else ivory)
        for x in (-1.94,1.94):
            box(x,-.24,0,.24,.36,length,deep)
            box(x,.87,0,.14,.14,length,roof)
            for i in range(2 if simple else 5):
                z=length*(i/(1 if simple else 4)-.5)*.96
                box(x,.34,z,.22,1.45,.22,wood);box(x,1.08,z,.26,.12,.26,brass)
                if i%2==0: add("sphere",[x,1.27,z],glass,1.7,radius_m=.16,segments=8)
    elif kind=="maple":
        bounds=[7,8,7]
        drum(1.85,.32,3.7,wood)
        for side in [-1,1]:
            box(side*.8,3.23,0,.29,2.8,.32,wood,-side*42)
        for i,(x,y,z,r) in enumerate([(0,4.7,0,2.75),(-1.76,4.28,-.4,1.9),(1.9,4.5,.55,1.55),(.6,5.54,-1.23,1.82),
                                           (-.4,5.9,.8,1.95),(-1.1,5,2,1.18),(2.25,5.67,-.12,1.14)]):
            if simple and i>2:continue
            col=([green,pale,"#D19937","#72A262","#AACA68","#57936A","#F3BE53"] if style=="lagoon" else
                 ["#B44732","#E69242","#DF6231","#C97037","#FFB85E","#A73532","#FFC565"])[i]
            add("sphere",[x,y,z],col,radius_m=r,segments=8,smooth=False)
    elif kind=="ring":
        bounds=[.5,9,9]
        for r,t,col in [(4.5,.24,deep),(4.21,.12,brass),(3.92,.065,glass)]:
            add("torus",[0,4.5,0],col,1.6 if col==glass else 0,radius_m=r,tube_m=t,rotation_deg=[0,0,90],segments=36)
        for i in range(12):
            a=math.pi*i/6
            add("box",[0,4.5+4.55*math.cos(a),4.55*math.sin(a)],brass,.6,size_m=[.6,.54,.54],rotation_deg=[45+i*30,0,0])
    elif kind=="cypress":
        bounds=[2,7,2]
        drum(1.65,.24,3.3,wood)
        for i in range(1 if simple else 4):
            add("cone",[0,3.7+i*.83,0],green if i<2 else pale,radius_m=1.65-i*.27,height_m=4.8 if simple else 3.43-i*.22,segments=7,
                rotation_deg=[0,17*i,0])
    elif kind=="boat":
        bounds=[4,10,10];plugs=[[0,1.2,4]]
        for y,w,d,c in [(.3,2.1,8,deep),(.74,2.9,9,wood),(1.1,3.3,9.8,brass),(1.26,3.4,9.9,wood)]:
            box(0,y,0,w,.42,d,c)
        drum(5.6,.13,9.2,wood)
        box(0,8.9,0,6.1,.14,.2,wood)
        box(0,3.2,.2,6,.14,.2,wood)
        for i in range(1 if simple else 8):
            box(0,3.62+i*.7,.2+math.sin(math.pi*i/8)*.8,5.6-i*.22,.77,.13,ivory if i%3 else roof)
        add("sphere",[0,9.8,0],brass,1.2,radius_m=.38,segments=10)
    elif kind=="pavilion":
        bounds=[8,7,8];plugs=[[0,0,4],[0,0,-4]]
        for x in (-2.7,2.7):
            for z in (-2.7,2.7):
                box(x,2,z,.39,4,.39,wood);box(x,.5,z,.67,1,.67,ivory)
                box(x,3.8,z,.8,.24,.8,brass)
        for i in range(6):box(0,4.15+.33*i,0,8.6-1.3*i,.46,8.6-1.3*i,roof if i else deep)
        drum(6.45,.35,1,brass)
        add("sphere",[0,3.5,0],glass,2,radius_m=.59,segments=10)
    else: raise ValueError("unknown kit")
    return dict(name={"maple":"Amber Maple","ring":"Wind Ring","tower":"Mist Beacon","boat":"Skiff","bridge":"Tide Bridge","pavilion":"Wind Pavilion","cypress":"Ridge Pine"}[kind]+(" LOD" if simple else ""),
                parts=parts,origin="Venus 2.3 / modules23 / "+style),dict(unit="m",up="Y",sockets_m=plugs,proxy_box_m=bounds,style=style,kind=kind)

def generate(params):
    kind=params["kind"]
    result={}
    for lod in range(1+int(params.get("lod",True))):
        rec,meta=recipe(kind,params.get("style","lagoon"),params.get("length_m",8),bool(lod))
        row=modeling.invoke("model.generate",{**rec,"dry_run":params.get("dry_run",False)})
        result["lod1" if lod else "lod0"]=row
    if "stats" in result["lod0"]:
        # The preview recipe is only an estimate. Use evaluated Blender
        # bounds across both levels for the final collider and its offset.
        levels=[row["stats"]["bounds"] for row in result.values()]
        lo=[min(level[0][i] for level in levels) for i in range(3)]
        hi=[max(level[1][i] for level in levels) for i in range(3)]
        meta["proxy_box_m"]=[b-a for a,b in zip(lo,hi)]
        meta["proxy_center_m"]=[(a+b)/2 for a,b in zip(lo,hi)]
    result["module"]=meta
    return result
