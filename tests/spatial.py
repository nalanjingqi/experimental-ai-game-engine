"""Compare paged native queries, hierarchy, ray selection, overlaps and Metal frame counters.

Pass --legacy-bin PATH to compare every semantic field with a prior 2.1 executable.
This local daemon check measures native work only. Use the MCP benchmark for client latency.
"""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile

import model_render as native


def box(i, x, z, **attrs):
    return dict(id=f"cube.{i:04d}", pick_code=i+2, kind="primitive", name=f"Sample {i:04d}",
                at=[x,z], at_y=0, tags=["even" if i % 2 == 0 else "odd"],
                collision={"mode":"auto"}, primitive={"shape":"box", "anchor":"bottom", "size_m":[0.8,1,0.8]}, **attrs)


def verify(folder, legacy=False):
    floor = dict(id="ground", kind="blank_ground", name="Ground", at=[0,0], pick_code=1)
    cubes = [box(i, (i%64-32)*1.1, (i//64-31)*1.1) for i in range(4000)]
    scene = [floor] + cubes
    stats, comparison = {}, {}
    with native.daemon(folder) as send:
        def run(key, entities=scene, cmd="spatial", **params):
            out = send(entities,cmd,**params)
            if not legacy and cmd == "spatial":
                stats[key] = out.pop("stats")
            comparison[key] = out
            return out

        for label, offset in (("first",0), ("last",3970), ("empty",4001)):
            page = run(label, offset=offset, limit=64)
            expected = scene[offset:offset+64]
            assert page["total"] == len(scene) and page["offset"] == offset
            assert [x["id"] for x in page["items"]] == [e["id"] for e in expected]
            rays = len(expected) - (offset == 0)
            assert all(row["ground_entity"] == "ground" for row in page["items"] if row["kind"] == "primitive")
            if not legacy:
                data = stats[label]
                assert data["bounds_rows"] == len(expected) and data["ray_count"] == rays, data
                assert data["ray_candidates"] == rays*2 and data["indexed_entities"] == len(scene), data
                assert data["index_cached"] == data["world_cached"] == (offset != 0), data
        filtered = run("filtered", kind="primitive", text="sAMPle 03", tag="odd", offset=31, limit=4)
        assert filtered["total"] == 50 and [item["id"] for item in filtered["items"]] == [cubes[i]["id"] for i in (363,365,367,369)]
        subset = run("ids", ids=["cube.3999","cube.0004","cube.0032"], include_ground=False)
        assert [e["id"] for e in subset["items"]] == ["cube.0004","cube.0032","cube.3999"]
        assert not any("ground_y_m" in e for e in subset["items"])
        if not legacy:
            assert stats["ids"]["ray_count"] == 0
        diagonal = run("diagonal", mode="line_of_sight", from_m=[-36,0.5,-36], to_m=[36,0.5,36])
        assert not diagonal["clear"]
        if not legacy:
            assert 0 < stats["diagonal"]["ray_candidates"] < 100
        # One sparse audit with all ground probes active.
        if not legacy:
            sparse = run("sparse", mode="overlaps", sample_limit=10)
            assert not sparse["intersections"] and sparse["intersections_count"] == 0
            assert stats["sparse"]["ray_candidates"] == 8000 and stats["sparse"]["overlap_candidates"] == 0
            comparison.pop("sparse")
        # Stable near-to-far ray ordering and all exact overlapping pairs, despite sample limits.
        cluster = [floor] + [box(i,0,0) for i in range(42)] + [box(42,5,5)]
        overlap = run("dense", cluster, mode="overlaps", sample_limit=3)
        assert overlap["intersections_count"] == 861 and [p["b"] for p in overlap["intersections"]] == ["cube.0001","cube.0002","cube.0003"]
        selected = run("one_entity", cluster, mode="overlaps", entity="cube.0012", sample_limit=0)
        assert selected["intersections_count"] == 41 and selected["intersections"] == []
        if not legacy:
            assert stats["dense"]["overlap_candidates"] == 861
        los = run("los", cluster, mode="line_of_sight", from_m=[0,0.5,5], to_m=[0,0.5,-5])
        assert los["hit_entity"] == "cube.0000"
        assert run("probe", cluster, "physics_probe", origin_m=[0,3,0])["entity"] == "cube.0000"
        parent = dict(id="ancestor", kind="light", at=[2,0], at_y=0, scale=[2,1,1], pick_code=10)
        child = box(2,1,0, parent="ancestor", yaw=30)
        hierarchy = [floor,child,parent]
        points = [[4,0],[1,0]]
        ground = run("visible", hierarchy, mode="ground", points_xz=points)
        assert [p["entity"] for p in ground["samples"]] == [child["id"],"ground"]
        parent["visible"] = False
        hidden = run("hidden", hierarchy, mode="ground", points_xz=points)
        assert all(s["entity"] == "ground" for s in hidden["samples"])
        assert not run("visibility", hierarchy, ids=[child["id"]])["items"][0]["visible"]
        parent.update(visible=True, at=[-2,0])
        moved = run("moved", hierarchy, mode="ground", points_xz=[[4,0],[0,0]])
        assert [s["entity"] for s in moved["samples"]] == ["ground",child["id"]]
        if not legacy:
            assert not stats["moved"]["index_cached"] and not stats["hidden"]["world_cached"]
            camera = {"position":[0,2,5], "target":[0,0,0], "fov":45}
            captures = [send(hierarchy, "capture", width=240, height=180, view=camera, target=target) for target in (0, child["pick_code"])]
            data = captures[-1]
            passes = data["draws_by_pass"]
            assert sum(passes.values()) == data["submitted_draws"] == captures[0]["submitted_draws"]
            assert passes["color"] > 0 and passes["diagnostic"] > 0 and passes["fullscreen"] > 0
            assert data["version"].startswith("VenusNative 3.0.0 ")
            assert data["gpu_frame_ms"] > 0 and data["cpu_encode_ms"] > 0
            stats["metal"] = {k:data[k] for k in ("gpu", "drawables", "submitted_draws", "draws_by_pass", "gpu_frame_ms", "cpu_encode_ms")}
    return comparison, stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path)
    parser.add_argument("--legacy-bin", type=Path)
    args = parser.parse_args()
    if args.app:
        contents = args.app.expanduser().resolve() / "Contents"
        native.HOME, native.ENGINE = contents / "Resources/Engine", contents / "MacOS/VenusEngine"
    with tempfile.TemporaryDirectory(prefix="venus-query-") as tmp:
        results, stats = verify(Path(tmp))
    report = dict(ok=True, entities=4001, runtime_sha256=hashlib.sha256(native.ENGINE.read_bytes()).hexdigest(), stats=stats)
    if args.legacy_bin:
        native.ENGINE = args.legacy_bin.expanduser().resolve()
        with tempfile.TemporaryDirectory(prefix="venus-query-old-") as tmp:
            old, _ = verify(Path(tmp), legacy=True)
        for name in results:
            assert results[name] == old[name], name
        report.update(legacy_sha256=hashlib.sha256(native.ENGINE.read_bytes()).hexdigest(), identical=list(results))
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
