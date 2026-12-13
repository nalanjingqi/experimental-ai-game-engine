#!/usr/bin/env python3
"""Build an original short playable scene, through the same commands available to MCP."""
import argparse
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import api, state


def set_field(eid, field, value):
    return {"op": "set", "id": eid, "field": field, "value": value}


def component(eid, kind, **properties):
    return {"op": "component_set", "id": eid, "component": dict(type=kind, **properties)}


def material(color, glow=0):
    return dict(base_color=color, roughness=0.72, emission_color=color, emission_energy=glow)


def pine():
    parts = [dict(shape="cone", radius_m=0.26, top_radius_m=0.075, segments=9,
                  height_m=3.8, at_xyz=[0, 1.7, 0], material=material("#704E37"))]
    for j, (radius, h, y, color) in enumerate([
        (1.47, 2.2, 2.28, "#215455"), (1.27, 2.45, 3.06, "#26685E"),
        (1.06, 2.06, 3.92, "#398675"), (0.78, 1.87, 4.73, "#6DA275")]):
        parts.append(dict(shape="cone", radius_m=radius, height_m=h, at_xyz=[0, y, 0],
                          rotation_deg=[0, 23*j, 2*(-1)**j], segments=9, material=material(color)))
    return {"name": "Spruce", "parts": parts}


def lantern():
    return {"name": "Star Lamp", "parts": [
        {"shape": "lathe", "segments": 8, "profile_m": [[0.28, 0], [0.28, 0.18], [0.17, 0.22],
         [0.13, 0.72], [0.26, 0.75], [0.26, 0.82]], "material": material("#435965")},
        {"shape": "sphere", "segments": 12, "at_xyz": [0, 1.015, 0], "radius_m": 0.205, "material": material("#FFD17A", 2.4)},
        {"shape": "cone", "segments": 8, "at_xyz": [0, 1.30, 0], "radius_m": 0.33, "height_m": 0.25, "material": material("#20736F")},
        {"shape": "sphere", "segments": 8, "at_xyz": [0, 1.45, 0], "radius_m": 0.074, "material": material("#FFB153", 0.72)}]}


def wildflowers():
    parts = []
    for i, (x,z,h,color) in enumerate([(-0.25,0.10,0.4,"#FF7845"), (0.1,0.08,0.58,"#FFA681"), (0.2,-0.26,0.32,"#FFF4D0")]):
        parts.append(dict(shape="cylinder", at_xyz=[x,h/2,z], radius_m=0.018, height_m=h,
                          segments=5, material=material("#356433")))
        parts.append(dict(shape="sphere", at_xyz=[x,h+0.05,z], radius_m=0.076, segments=7, material=material("#FFD33D",0.35)))
        for j in range(5):
            a = 2*math.pi*j/5 + i*1.3
            parts.append(dict(shape="sphere", at_xyz=[x+math.cos(a)*0.091,h,z+math.sin(a)*0.091],
                              radius_m=0.078, segments=7, material=material(color,0.12)))
        for j in range(3):
            a = 2*math.pi*j/3 + i*1.7
            parts.append(dict(shape="cone", at_xyz=[x+math.sin(a)*0.089,0.137,z+math.cos(a)*0.089], radius_m=0.055,
                              height_m=0.34, segments=5,rotation_deg=[41,math.degrees(a),0], material=material("#548E35")))
    return {"name":"Wildflowers", "parts":parts}


def build_steps(temple, tree, lamp, flowers):
    stamps = [
        dict(type="noise", amplitude_m=2.3, frequency=0.09, octaves=3, seed=1221),
        dict(type="plateau", center_xz=[0, 5], radius_m=23, height_m=8, flat_top_ratio=0.45),
        dict(type="ridge", points_xz=[[-40,-43], [-27,-35], [-24,-29], [-21,-27]], width_m=21, height_m=14),
        dict(type="hill", center_xz=[10,-46], radius_m=19, height_m=16),
        dict(type="hill", center_xz=[22,-39], radius_m=17, height_m=13),
        dict(type="hill", center_xz=[-41, 5], radius_m=18, height_m=11),
        dict(type="hill", center_xz=[-14, 10], radius_m=10, height_m=3),
        dict(type="hill", center_xz=[21,-6], radius_m=12, height_m=7),
        dict(type="flatten", center_xz=[0, 4], radius_m=8.3, target_y_m=2, blend_m=4),
    ]
    fields = dict(time_of_day_hours=15.2, ambient_strength=1.1, exposure=1.06,
                  palette="sky_island", saturation=1.04, bloom_intensity=0.81, wind_speed_mps=3.4)
    ops = [set_field("env.valley", k, v) for k, v in fields.items()] + [
        set_field("ground", "tags", ["terrain", "ground", "poetic_meadow"]),
        set_field("ground", "material.base_color", "#7FAC56"),
        dict(op="terrain_sculpt", id="ground", mode="replace", size_m=[124,124],
             resolution=150, base_y_m=-6.0, stamps=stamps),
        dict(op="add_player", id="actor.player", name="Traveler", at_xz=[0, 11.3], use_mannequin=True, equip_weapons=False),
        dict(op="add_path", id="promenade", name="Star Trail", points_xz=[[0,3],[0,7],[0,11.6],[1,14]],
             width_m=2.5, material=material("#D3B680")),
        dict(op="add_primitive", id="sea", name="Still Sea", at_xyz=[0,-8.35,0], shape="box",
             size_m=[230,8,230], collision="none", material=material("#167E94")),
        component("sea", "water_volume", fluid="water", density_kgm3=1025, depth_m=8, size_m=[230,8,230],
                  wave_height_m=0.24, wave_wavelength_m=7.8, wave_speed_mps=1.6, flow_mps=[0.18,0,0.04]),
        dict(op="camera_set", id="camera.origin", name="Tidal Observatory", position=[5.5,6.85,15.5], target=[0,5.95,0], fov=42),
        dict(op="camera_set", id="camera.coast", name="North Shore", position=[-18,11.7,-18], target=[0,4.6,1], fov=46),
        dict(op="camera_set", id="camera.trail", name="Star Trail", position=[-0.95,4.1,12.1], target=[0,4.7,0], fov=54),
        dict(op="add_light", id="lamp.zenith", name="Starlight", at_xyz=[0,4.2,0], energy=0, range_m=9, color="#61F9EE"),
        dict(op="gameplay_set", variables={"stars": 0}, hud={
            "objective": "Collect three stars and enter the observatory", "counters":[{"var":"stars","label":"Stars","max":3}]}),
    ]
    for i, (x, z, color) in enumerate([(-0.75,9.4,"#FFCA65"), (0.65,7.1,"#FF9969"), (-0.42,4.85,"#86FFEC")], 1):
        eid = "star." + str(i)
        ops.extend([dict(op="add_primitive", id=eid, name="Spark " + str(i), shape="box", at_xyz=[x,3.03,z],
                         anchor="center", rotation_deg=[35,24*i,45], size_m=[0.32]*3,
                         material=material(color, 2.8), collision="none"),
                    component(eid, "collectible", radius_m=1.38, var="stars", delta=1),
                    component(eid, "rotator", speed_deg_s=75)])
    ops.extend([
        dict(op="rule_set", rule={"id":"light.up","once":True,"when":{"event":"on_var_changed","var":"stars"},
             "if":[{"var":"stars","op":">=","value":3}],
             "do":[{"action":"set_light","entity":"lamp.zenith","energy":5.6,"color":"#65FFE9"},
                   {"action":"set_objective","text":"Step on the astrolabe"}]}),
    ])
    for i in range(11):
        ops.append(dict(op="add_primitive", id="path.tile" + str(i), name="Stone " + str(i+1),
                        at_xyz=[0.045*math.sin(2*i),2.031,3.93+i*0.729], shape="box",
                        rotation_deg=[0, 2.3*math.sin(i*1.4),0], size_m=[2.21-math.cos(i)*0.085,0.025,0.648],
                        material=material(["#D4BE9D","#CBB794","#C8AD8C"][i%3]),collision="none"))
    steps = [
        {"op":"scene.apply", "operations":ops},
        {"op":"asset.place", "asset":temple, "id":"observatory", "name":"Tidal Observatory", "at_xyz":[0,2,0], "collision":"trimesh"},
        {"op":"scene.apply","operations":[
            component("observatory","trigger_zone",radius_m=1.65,once=False),
            dict(op="rule_set", rule={"id":"star.won","once":True,"when":{"event":"on_enter","entity":"observatory"},
                "if":[{"var":"stars","op":">=","value":3}],
                "do":[{"action":"win_game","message":"The astrolabe glows over the sea"}]})]},
        {"op":"scene.compose", "action":"arrange", "layout":"along_path","asset":lamp, "prefix":"trail.light",
         "points_xz":[[0,4],[0,10.2]],"spacing_m":3,"lateral_offset_m":1.85,"both_sides":True},
    ]
    for i, (x, z, scale) in enumerate([(-5.5,-4,1.36), (-5.6,-1,0.95), (-7,2,1.31),
                                         (5.4,-3,0.84), (7.1,-1,1.24), (8.2,3,1.02), (-7,7,0.92)]):
        steps.append({"op":"asset.place","id":"fir." + str(i),"asset":tree,"at_xz":[x,z],"scale":[scale]*3})
    for i, bounds in enumerate([[-15,-4,-8,13], [9,0,14,12], [-32,-38,-18,-23], [6,-52,25,-34]]):
        steps.append({"op":"scene.compose", "action":"scatter", "assets":[tree], "bounds_xz":bounds,
                      "count":22, "min_height_m":0.5, "max_slope_deg":48, "min_spacing_m":2.28,
                      "scale_range":[0.64,1.51], "seed":195+i, "prefix":"grove." + str(i),
                      "avoid_entities":False, "avoid_paths":False})
    for i, bounds in enumerate([[-6,-0.4,-3.75,7], [3.75,-0.4,6,7], [-3.5,3.6,-1.55,10], [1.55,3.6,3.6,10]]):
        steps.append({"op":"scene.compose", "action":"scatter", "assets":[flowers], "bounds_xz":bounds,
                      "count":14, "min_spacing_m":0.71, "scale_range":[0.66,1.42], "seed":509+i,
                      "prefix":"blossom." + str(i), "avoid_entities":False, "avoid_paths":False})
    return steps


def make_project(path):
    api.call("project.create", {"directory":str(path), "name":"Tidal Observatory", "open":True})
    recipes = [json.loads((ROOT / "tools/examples/observatory.json").read_bytes()), pine(), lantern(), wildflowers()]
    models = [api.call("model.generate", recipe)["asset"] for recipe in recipes]
    steps = build_steps(*models)
    payload = {"base_revision":0,"request_id":"observatory-v1","steps":steps,
               "checks":{"require_player":True, "required_ids":["observatory"], "max_model_triangles":250000}}
    draft = api.call("scene.transaction", {**payload, "dry_run": True,
                     "preview":{"width":1280, "height":800, "target":"observatory"}})
    applied = api.call("scene.transaction", {**payload, "expected_sha256":draft["content_sha256"]})
    route = {"route":"custom", "headless":True, "actions":[
        *[{"type":"move_to", "entity":"star." + str(i), "tolerance_m":0.65} for i in range(1, 4)],
        {"type":"move_to","entity":"observatory","tolerance_m":1.0,"auto_jump":False}, {"type":"wait","seconds":0.4}],
        "assertions":[{"type":"var","var":"stars","op":"==","value":3}, {"type":"game_status","value":"won"}]}
    (path / "route.json").write_text(json.dumps(route, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"project":str(path), "preview":draft["preview"]["rgb"],
                      "checks":applied["checks"], "content_sha256":applied["content_sha256"]}, ensure_ascii=False), flush=True)
    run = api.call("playtest.run", route)
    print(json.dumps({"won":run["ok"], "distance_m":run["distance_m"]}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="New project directory")
    try:
        make_project(parser.parse_args().directory.expanduser().resolve())
    except state.Fault as error:
        print(json.dumps(error.info, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1)
