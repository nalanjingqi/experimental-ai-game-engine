"""Measure camera clearance along the center ray against the authored terrain."""
from .i18n import tr
import math
from . import terrain
from .state import Fault


def definitions(api):
    return {"camera.clearance":(tr("Check terrain clearance per floor and suggest camera_set corrections. Excludes trees and buildings. Read only."),
            api.proj_obj(dict(ids=dict(type="array",minItems=1,maxItems=128,items=api.TEXT),
                              margin_m=dict(type="number",minimum=.05,maximum=5))))}


def scan(doc,cameras,margin=.8):
    ground=dict(layout=doc.get("layout","station"),
                entities=[e for e in doc["entities"] if e["kind"]=="blank_ground"])
    details=[];ops=[]
    for camera in cameras:
        p=camera["position"];target=camera["target"]
        layer=camera.get("layer",0)
        def sample(eye):
            steps=min(192,max(8,math.ceil(math.dist(eye,target)*2)))
            # Taper the margin near the focus: aiming at the ground is valid.
            least=float("inf");need=0
            for i in range(steps):
                k=i/steps
                x,y,z=[a+(b-a)*k for a,b in zip(eye,target)]
                value=y-terrain.scene_ground_y(ground,x,z,layer)
                least=min(least,value)
                need=max(need,margin-value/(1-k))
            return round(least,4),need,steps
        clearance,rise,count=sample(p)
        row=dict(id=camera["id"],layer=layer,min_clearance_m=clearance,samples=count,blocked=rise>1e-5)
        if row["blocked"]:
            # Prefer a shorter dolly move to a large upward tilt. Reject
            # proposals which would need an extreme rise or lie inside terrain.
            for ratio in (1,.72,.54,.38):
                position=[p[axis] if axis==1 else round(target[axis]+(p[axis]-target[axis])*ratio,5) for axis in range(3)]
                _,dy,_=sample(position)
                if dy>max(1.0,margin)*2 and ratio>.38:continue
                if dy>24:continue
                position[1]=round(position[1]+dy+.02,5)
                after,still,_=sample(position)
                if still>1e-5 or math.dist(position,target)<.5:continue
                row.update(fixed_clearance_m=after,position=position)
                ops.append(dict(op="camera_set",id=camera["id"],position=position,target=target))
                break
        details.append(row)
    return dict(base_revision=doc.get("revision",0),checks=details,operations=ops,
                blocked=sum(r["blocked"] for r in details),coverage="terrain_centerline")


def dispatch(name,params):
    from . import state
    doc=state.load()
    ids=params.get("ids",[e["id"] for e in doc["cameras"]])
    by_id={e["id"]:e for e in doc["cameras"]}
    if len(ids)>128 or len(set(ids))!=len(ids) or not set(ids)<=by_id.keys():
        raise Fault("camera_selection",tr("Select up to 128 distinct custom cameras"),missing=sorted(set(ids)-by_id.keys()))
    return scan(doc,[by_id[k] for k in ids],params.get("margin_m",.8))
