"""Regional authoring API. The editor, CLI and MCP use the same transactions."""
from .i18n import tr
import copy
from . import atlas_graph30, atlas_world30, expedition24, state, story25, story_graph25, story_world25
from .state import Fault


def definitions(api):
    def string(n):return dict(type="string",minLength=1,maxLength=n)
    def array(items,lo,hi):return dict(type="array",items=items,minItems=lo,maxItems=hi)
    def enum(keys):return dict(type="string",enum=list(keys))
    old=story25.definitions(api)
    story=copy.deepcopy(old["story.plan"][1]["properties"]["story"])
    story["required"]=["start","steps"]
    ids=story["properties"].pop("gate")
    layer=dict(type="integer",minimum=0,maximum=5)
    key=string(24)
    region=api.obj(dict(id=layer,name=string(64),style=enum(atlas_world30.STYLES)),("id","name","style"))
    site=api.obj(dict(id=key,name=string(64),layer=layer,xz=api.XZ,kind=enum(["gate","tower","camp","shrine"])),
                 ("id","name","layer","xz","kind"))
    via=array(api.XZ,0,4)
    road=api.obj(dict(a=key,b=key,via=via),("a","b"))
    link=api.obj(dict(a=key,b=key,requires=ids,return_requires=ids),("a","b"))
    atlas=api.obj(dict(regions=array(region,2,6),sites=array(site,4,32),roads=array(road,1,48),
                       links=array(link,1,12),story=story),("regions","sites","roads","links","story"))
    atlas["description"]=tr("Region 0 needs a camp named port. Coordinates within ±105 m. Keep sites 14 m apart. Pair each gate with one other region.")
    cfg=dict(seed=dict(type="integer",minimum=0,maximum=2147483647),atlas=atlas)
    palette=api.obj(dict(name=string(64),style=enum(atlas_world30.STYLES)),("name","style"))
    cfg["compose"]=api.obj(dict(count=dict(type="integer",minimum=2,maximum=6),regions=array(palette,2,6),
                            structure=enum(["hub","chain"]),target_m=dict(type="integer",minimum=100,maximum=2400)),("count",))
    cfg["compose"]["description"]=tr("Alternative to atlas. Compare ten layouts by full-ending distance. Choose hub or progressive chain.")
    edits=api.obj(dict(moves=array(api.obj(dict(id=key,xz=api.XZ),("id","xz")),1,32),
                       curves=array(api.obj(dict(index=dict(type="integer",minimum=0,maximum=47),via=via),("index","via")),1,48),
                       story=story,links=array(link,1,12)))
    params=dict(api.COMMON,atlas_changes=edits,expected_sha256=api.TEXT,client_id=api.REQUEST)
    params["dry_run"]=dict(type="boolean",default=True)
    return {
        "atlas.plan":(tr("Plan regions and check reachable branches. Omit atlas for a sample plan.atlas to customize for atlas.create."),api.proj_obj(cfg)),
        "atlas.create":(tr("Build a partitioned project with terrain, roads, models and quests. Test all endings natively before saving to a new folder."),
                        api.proj_obj(dict(cfg,directory=api.TEXT,name=string(80)),("directory",))),
        "atlas.inspect":(tr("Read the blueprint, revision, quest states and reachable routes."),api.proj_obj({})),
        "atlas.route":(tr("Plan a cross-region route. Specify an ending or exclude blocked sites."),old["story.route"][1]),
        "atlas.verify":(tr("Run cross-region travel and verify saves, quests, gate order and ending."),old["story.verify"][1]),
        "atlas.revise":(tr("Move sites or edit roads, story and gates. Preview all endings. Commit with the same inputs, dry_run=false and expected_sha256."),
                        api.proj_obj(params,("base_revision","request_id","atlas_changes"))),
    }


def live(doc):
    g=doc.get("adventure",{})
    if not g.get("atlas"):raise Fault("atlas_missing",tr("Open a multi-region project"))
    graph=atlas_graph30.plan(g)
    if state.digest(graph)!=state.digest(g) or graph["passages"]!=doc.get("passages"):
        raise Fault("atlas_modified",tr("Blueprint out of sync. Revert individual road or gate edits."))
    if state.digest(doc.get("gameplay"))!=state.digest(story_world25.gameplay(graph["story"])):
        raise Fault("story_modified",tr("Gameplay rules were edited separately. Cannot overwrite."))
    expedition24.validate_passages(doc)
    rows={e["id"]:e for e in doc["entities"]}
    for n in graph["atlas"]["sites"]:
        k=n["id"]
        e=rows.get("actor.player" if k=="port" else k,{})
        if (e.get("layer",0)!=n["layer"] or e.get("parent") or not e.get("visible",True)
            or e.get("at")!=n["xz"] or any(e.get("offset_m",[]))
            or (k!="port" and not any(c["type"]=="interactable" and not c.get("once") for c in e.get("components",[])))):
            raise Fault("stale_node",tr("Landmark moved, missing or inactive. Edit positions in the region map."),node=k)
    for k,layer,pts,_ in atlas_world30.paths(graph):
        e=rows.get(k,{})
        if e.get("path",{}).get("points_xz")!=pts or e.get("layer",0)!=layer or any(e.get("offset_m",[])):
            raise Fault("stale_road",tr("Check separately edited roads first"),id=k)
    return graph


def rewrite(doc,p):
    old=live(doc)
    atlas=copy.deepcopy(old["atlas"])
    edits=p["atlas_changes"]
    sites={s["id"]:s for s in atlas["sites"]}
    shift={};layers=set();curves=set()
    for m in edits.get("moves",[]):
        k=m["id"]
        if k not in sites or k in shift:raise Fault("atlas_move",tr("Unknown or duplicate site"),site=k)
        n=sites[k]
        shift[k]=[a-b for a,b in zip(m["xz"],n["xz"])]
        n["xz"]=m["xz"]
        layers.add(n["layer"])
    for c in edits.get("curves",[]):
        i=c["index"]
        if i>=len(atlas["roads"]) or i in curves:raise Fault("atlas_curve",tr("Unknown or duplicate road ID"),index=i)
        curves.add(i)
        road=atlas["roads"][i]
        road["via"]=c["via"]
        layers.add(sites[road["a"]]["layer"])
    for field in ("links","story"):
        if field in edits:atlas[field]=edits[field]
    if atlas==old["atlas"]:raise Fault("no_change",tr("Blueprint unchanged"))
    graph=atlas_graph30.plan(dict(atlas=atlas,seed=old["seed"]))
    story_graph25.analyze(graph)
    changes=[]
    def change(k,field,value):changes.extend(state.asset_change(doc,k,"$"+field,value))
    for field,value in (("adventure",graph),("passages",graph["passages"]),("gameplay",story_world25.gameplay(graph["story"]))):
        if value!=doc.get(field):change("$"+field,field,value)
    paths={k:pts for k,level,pts,_ in atlas_world30.paths(graph) if level in layers}
    rows={e["id"]:e for e in doc["entities"]}
    forest={}
    for layer in sorted(layers):
        key="land."+str(layer)
        spec=copy.deepcopy(rows.get(key,{}).get("terrain",{}))
        stamps=spec.get("stamps",[])
        prev=atlas_world30.grading(old,layer)
        found=[i for i in range(len(stamps)-len(prev)+1) if stamps[i:i+len(prev)]==prev]
        if len(found)!=1:raise Fault("atlas_grading",tr("Road grading changed. Overwrite stopped."),layer=layer)
        start=found[0]
        stamps[start:start+len(prev)]=atlas_world30.grading(graph,layer)
        ground=dict(layout="blank",entities=[rows[key]])
        # A hand-positioned tree is no longer governed by the scatter pass.
        managed={k for k,at,y in atlas_world30.forest(old,layer,ground)
                 if k in rows and rows[k]["at"]==at and not any(rows[k].get("offset_m",[]))
                 and abs(rows[k].get("at_y",0)-y)<1e-5 and rows[k].get("layer",0)==layer}
        change(key,"terrain",spec)
        for k,at,y in atlas_world30.forest(graph,layer,ground):
            if k in managed:forest[k]=(at,y)
    destinations={r["entity"]:r["to_layer"] for r in graph["passages"]}
    labels={r["id"]:r["name"] for r in atlas["regions"]}
    for i,e in enumerate(doc["entities"]):
        k=e["id"];anchor=e.get("atlas_anchor")
        if k in paths and e["path"]["points_xz"]!=paths[k]:change(k,"path",dict(e["path"],points_xz=paths[k]))
        if anchor not in shift and k not in forest and k not in destinations:continue
        item=copy.deepcopy(e)
        if anchor in shift:
            item["at"]=[a+b for a,b in zip(e["at"],shift[anchor])]
            if k==anchor or k=="actor.player":item["at"]=sites[anchor]["xz"]
        if k in destinations:
            for comp in item["components"]:
                if comp["type"]=="interactable":comp["prompt"]="Travel to"+labels[destinations[k]]
        if k in forest:item["at"],item["at_y"]=forest[k]
        if item!=e:change(k,"entity",dict(index=i,entity=item))
    for i,c in enumerate(doc["cameras"]):
        k=c["id"][5:]
        if k not in shift or c["id"]!="view."+k:continue
        dx,dz=shift[k];new=copy.deepcopy(c)
        for field in ("position","target"):
            new[field][0]+=dx;new[field][2]+=dz
        change(c["id"],"camera",dict(index=i,camera=new))
    if shift:
        sound=copy.deepcopy(doc.get("soundscapes",[]))
        for r in sound:
            if r.get("anchor") in shift:r["xz"]=sites[r["anchor"]]["xz"]
        change("$soundscapes","soundscapes",sound)
    live(doc)
    return changes


def dispatch(name,params):
    if name in ("atlas.plan","atlas.create"):
        ranking={}
        if "compose" in params:
            if "atlas" in params:raise Fault("atlas_ambiguous","Choose either compose or atlas")
            from .atlas_compose30 import compose
            graph,ranking=compose(params)
            params=dict(params,atlas=graph["atlas"])
        if name=="atlas.plan":
            graph=atlas_graph30.plan(params)
            return dict(plan=graph,analysis=story_graph25.analyze(graph),search=ranking)
    if name=="atlas.create":return story25.create(params,atlas_graph30.plan,atlas_world30.compile_world)
    if name=="atlas.revise":return story25.revise(params,name,rewrite)
    doc=state.load()
    if not doc.get("adventure",{}).get("atlas"):raise Fault("atlas_missing",tr("Open a multi-region project"))
    if name=="atlas.inspect":
        return dict(story25.analyze(doc,params),atlas=doc["adventure"]["atlas"],seed=doc["adventure"]["seed"])
    return (story25.verify if name=="atlas.verify" else story25.route)(doc,params)
