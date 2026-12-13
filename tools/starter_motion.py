"""Build TrailBot from boxes and polynomial curves. No external files or DCC required."""
import gzip
import hashlib
import json
from pathlib import Path
import struct
import sys
import zlib


def digest(data):
    return hashlib.sha256(data).hexdigest()


def blob(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def save(root, relative, data):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else json.dumps(data, indent=2).encode() + b"\n")


def unit_cube():
    vertices = []
    for axis in range(3):
        for sign in (-1, 1):
            normal = [0] * 3
            normal[axis] = sign
            for u, v in ((-1,-1),(1,-1),(1,1),(1,1),(-1,1),(-1,-1)):
                p = [x * .5 for x in normal]
                p[(axis + 1) % 3] = sign * u * .5
                p[(axis + 2) % 3] = v * .5
                vertices.append(struct.pack("<6f", *p, *normal))
    return b"".join(vertices)


def robot():
    raw = unit_cube()
    colors = ((.02,.29,.34),(.03,.05,.08),(.89,.61,.16),(.87,.91,.83),(.16,.94,.8))
    materials = [dict(pbrMetallicRoughness=dict(baseColorFactor=[*rgb,1], metallicFactor=.2,
                      roughnessFactor=.44)) for rgb in colors]
    nodes, bones = [], []
    model = dict(asset=dict(version="2.0", generator="Venus TrailBot"), materials=materials,
                 buffers=[dict(byteLength=len(raw))],
                 bufferViews=[dict(buffer=0,byteLength=len(raw),byteStride=24,target=34962)],
                 accessors=[dict(bufferView=0,componentType=5126,count=36,type="VEC3",byteOffset=0,
                                 min=[-.5]*3,max=[.5]*3),
                            dict(bufferView=0,componentType=5126,count=36,type="VEC3",byteOffset=12)],
                 meshes=[dict(primitives=[dict(attributes=dict(POSITION=0,NORMAL=1),material=i)])
                         for i in range(len(colors))],nodes=nodes,scene=0)

    def bone(name, parent, position):
        bones.append(dict(name=name,parent=parent,translation=position,rotation=[0,0,0,1],scale=[1,1,1]))
        return len(bones)-1

    def box(joint, color, pos, size):
        key = bones[joint]["name"]
        nodes.append(dict(name=f"{key}__{len(nodes)}",extras=dict(venus_bone=key),mesh=color,
                          translation=pos,scale=size))

    base = bone("Root",-1,[0,0,0])
    chest = bone("Spine_1",base,[0,.89,0])
    head = bone("Head",chest,[0,.58,0])
    box(chest,0,[0,1.15,0],[.49,.55,.32])
    box(chest,1,[0,.91,0],[.5,.1,.34])
    box(chest,2,[0,.92,.175],[.14,.085,.02])
    box(chest,2,[0,1.42,0],[.54,.09,.4])
    box(chest,3,[0,1.17,-.22],[.4,.38,.17])
    box(head,3,[0,1.67,0],[.48,.4,.39])
    box(head,1,[0,1.67,.19],[.44,.22,.06])
    box(head,0,[0,1.9,0],[.59,.09,.49])
    box(head,2,[0,1.99,0],[.39,.11,.33])
    for side, label in [(-1,"L"), (1,"R")]:
        box(head,4,[side*.1,1.69,.226],[.047,.091,.03])
        arm = bone("Arm_"+label,chest,[side*.34,.43,0])
        leg = bone("Leg_"+label,base,[side*.14,.89,0])
        box(arm,0,[side*.34,1.24,0],[.165,.24,.23])
        box(arm,1,[side*.34,1.04,0],[.12,.24,.14])
        box(arm,2,[side*.34,.89,0],[.17,.19,.19])
        box(leg,1,[side*.14,.52,0],[.205,.72,.22])
        box(leg,0,[side*.14,.37,0],[.23,.32,.25])
        box(leg,2,[side*.14,.15,.04],[.24,.2,.35])
        box(leg,1,[side*.14,.04,.04],[.255,.075,.36])
    model["scenes"]=[dict(nodes=list(range(len(nodes))))]
    header=blob(model)
    header+=b" "*(-len(header)%4)
    glb=(struct.pack("<4sIII4s",b"glTF",2,28+len(header)+len(raw),len(header),b"JSON") +
         header + struct.pack("<I4s",len(raw),b"BIN\0") + raw)
    return bones,glb


def curve(axis, keys):
    # Smoothstep in each quarter of a 30-frame cycle.
    coefficients = []
    for a,b in zip(keys,keys[1:]+keys[-1:]):
        coefficients.extend([a,0,3*(b-a),-2*(b-a)])
    return [axis,[0,7.5,15,22.5,30],1,0,coefficients]


def motion(name):
    stride = {"walk":.44,"run":.72,"dash":.91,"climb":.56,"swim":.69,"crouch":.28}.get(name,0)
    tracks=[]
    for label,sign in (("R",1),("L",-1)):
        swing = stride * sign
        arm = [0,swing,0,-swing,0]
        if name=="wave" and label=="R":
            arm=[0,-2.3,-1.7,-2.3,0]
        if name=="jump":
            arm=[0,-.8,-1.2,-.8,0]
        tracks.append(dict(bone="Arm_"+label,r=[0,0,0],c=[curve(32,arm)]))
        tracks.append(dict(bone="Leg_"+label,r=[0,0,0],c=[curve(32,[-x for x in [0,swing,0,-swing,0]])]))
    if name=="glide":
        for t in tracks:
            if t["bone"].startswith("Arm"):
                t["r"][2]=1.45 if t["bone"].endswith("R") else -1.45
    tracks.append(dict(bone="Head",r=[0,0,0],c=[curve(36,[0,.09,0,-.09,0])]))
    if name=="crouch":
        tracks.append(dict(bone="Spine_1",r=[-.4,0,0],t=[0,.64,0]))
    events=[]
    if name in ("walk","run","dash","crouch"):
        events=[{"Event":{"FloorContact":{"Trigger Array":[{"Start Frame":i} for i in [3,18]]}}}]
    return dict(name=name,tracks=tracks,events=events)


def build(root):
    bones,glb=robot()
    model="Rigs/TrailBot.glb"
    save(root,model,glb)
    rig=dict(id="rig.trailbot",source=model,source_sha256=digest(glb),bones=bones,
             coordinate_system="Y up",length_unit="m",quaternion_order="xyzw")
    save(root,"Rigs/PlayerRig.json",rig)
    row=dict(id=rig["id"],file="Rigs/PlayerRig.json",source=model,source_sha256=digest(glb),bones=len(bones))
    save(root,"Rigs/NativeRigIndex.json",dict(format="venus.rig-index/1",rigs=[row]))
    save(root,"Animation/PlayerMotion.json",dict(clips={}))
    aliases=dict(crouch_idle="crouch",crouch_walk="crouch",crouch_run="crouch",
                 glide_fwd="glide",swim_idle="idle",swim_move="swim",swim_dash="swim",
                 climb_up="climb",climb_down="climb",climb_left="climb",climb_right="climb",
                 sprint="dash",push="walk",carry="walk",clamber="climb")
    data=bytearray(b"VSKA\x01\x00\x00\x00")
    clips=[]
    events={}
    names="idle walk run dash crouch jump glide swim climb wave fall land".split()
    for name in names:
        record=motion(name)
        encoded=zlib.compress(blob(record))
        key=digest(name.encode())[:12]
        events[key]=record["events"]
        clips.append(dict(source_name=name,name_hash=key,frame_count=30,loop=name not in ("jump","land","wave"),
                          bone_count=len(record["tracks"]),curve_count=sum(len(t.get("c",[])) for t in record["tracks"]),
                          commands=[name],has_clip_events=bool(events[key]),state_nodes=[],offset=len(data),
                          bytes=len(encoded),sha256=digest(encoded)))
        data+=encoded
    save(root,"Animation/PlayerClipData.bin",bytes(data))
    save(root,"Animation/PlayerClipIndex.json",dict(format="venus.player-clips/1",source_sha256=digest(data),
         source_fps=30,aliases=aliases,clips=clips))
    graph=dict(graph=dict(Nodes=[]),node_events={},clip_events=events)
    save(root,"Animation/PlayerStateGraph.json.gz",gzip.compress(blob(graph),mtime=0))
    member=dict(kind="animation_bank",path="Animation/PlayerClipIndex.json",sha256=digest(data),skeletal_clips=names)
    save(root,"Sources/Animation/Archive.animation.index.json",dict(format="venus.archive-animation/1",members=[member]))


if __name__=="__main__":
    build(Path(sys.argv[1]) if len(sys.argv)==2 else Path(__file__).resolve().parents[1]/"ArtLibrary")
