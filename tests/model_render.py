"Native GLB, Metal, physics and hot reload tests in a temporary directory."
from contextlib import contextmanager
import copy
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import struct
import subprocess
import tempfile
import time
import zlib

HOME = Path(__file__).resolve().parents[1]
ENGINE = Path(os.environ.get("VENUS_NATIVE_BIN", HOME / "native/build/VenusEngine")).resolve()
WIDTH, HEIGHT = 240, 180


def texture():
    def chunk(key, raw):
        return struct.pack(">I", len(raw)) + key + raw + struct.pack(">I", zlib.crc32(key + raw))
    ihdr = struct.pack(">IIBBBBB", 2, 1, 8, 6, 0, 0, 0)
    # Left half invisible, right half green.
    pixels = bytes((0, 255, 0, 0, 0, 0, 255, 0, 255))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b"")


def model():
    # Interleaved positions/normalized UVs. UV0 sees only transparent
    # texels. UV1 is selected by the material. One unused outlier tests bounds.
    raw = b"".join(struct.pack("<3f4H", x, y, 0, 16384, 32768, u, 32768)
                   for x, y, u in [(-1, 0, 0), (1, 0, 65535), (1, 2, 65535),
                                   (-1, 2, 0), (100, 100, 0)])
    raw += struct.pack("<6H", 0, 1, 2, 0, 2, 3)
    png = texture()
    doc = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(raw) + len(png)}],
        "bufferViews": [{"buffer": 0, "byteLength": 100, "byteStride": 20},
                        {"buffer": 0, "byteOffset": 100, "byteLength": 12},
                        {"buffer": 0, "byteOffset": len(raw), "byteLength": len(png)}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 5, "type": "VEC3"},
                      {"bufferView": 0, "componentType": 5123, "byteOffset": 12, "normalized": True, "count": 5, "type": "VEC2"},
                      {"bufferView": 0, "componentType": 5123, "byteOffset": 16, "normalized": True, "count": 5, "type": "VEC2"},
                      {"bufferView": 1, "componentType": 5123, "count": 6, "type": "SCALAR"}],
        "images": [{"bufferView": 2, "mimeType": "image/png"}],
        "textures": [{"source": 0}],
        "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0, "texCoord": 1}, "metallicFactor": 0},
                       "alphaMode": "MASK", "alphaCutoff": 0.5}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1, "TEXCOORD_1": 2},
                                    "indices": 3, "material": 0}]}],
        "nodes": [{"children": [1], "translation": [0, 1, 0]}, {"mesh": 0, "scale": [-1, 1, 1]}],
        "scenes": [{"nodes": [0]}], "scene": 0,
    }
    return doc, raw + png


def pack(doc, raw):
    header = json.dumps(doc).encode()
    header += b" " * (-len(header) % 4)
    raw += bytes(-len(raw) % 4)
    return (struct.pack("<4sIII4s", b"glTF", 2, 28+len(header)+len(raw), len(header), b"JSON") + header
            + struct.pack("<I4s", len(raw), b"BIN\x00") + raw)


def stage(folder, data):
    sha = hashlib.sha256(data).hexdigest()
    rel = "Models/" + sha + ".glb"
    (folder / rel).write_bytes(data)
    return {"id": "model." + sha, "category": "model", "file": rel, "sha256": sha}


@contextmanager
def daemon(folder):
    config = folder / "worker.json"
    snap = folder / "scene.json"
    token = secrets.token_hex()
    env = dict(os.environ, VENUS_ENGINE_HOME=str(HOME), VENUS_PROJECT=str(folder / "Venus.venus"),
               VENUS_LIBRARY=str(HOME / "ArtLibrary"))
    with (folder / "native.log").open("wb") as log:
        proc = subprocess.Popen([ENGINE, "--daemon", config, token, "30"], env=env, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 15
            while not config.is_file():
                assert proc.poll() is None and time.monotonic() < deadline, (folder / "native.log").read_text()
                time.sleep(0.025)
            port = json.loads(config.read_bytes())["port"]

            def request(entities, cmd="spatial", invalid=False, **params):
                data = json.dumps({"layout": "blank", "entities": entities}).encode()
                snap.write_bytes(data)
                req = dict(token=token, cmd=cmd, snapshot=str(snap), content_sha256=hashlib.sha256(data).hexdigest(),
                           params=params, output=str(folder))
                with socket.create_connection(("127.0.0.1", port), timeout=15) as client:
                    client.sendall(json.dumps(req).encode() + b"\n")
                    with client.makefile("rb") as stream:
                        response = json.loads(stream.readline())
                if invalid:
                    assert response.get("error") == "model_load_failed", response
                    assert response["detail"]["entities"] == ["wall"]
                else:
                    assert response.get("ok"), response
                return response.get("result")
            yield request
            request([], "shutdown")
            assert proc.wait(timeout=10) == 0
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)


def check(folder):
    (folder / "Models").mkdir()
    (folder / "Venus.venus").write_text(json.dumps({"name": "native test", "format": "venus.workspace/1", "scene": "scene.json"}))
    doc, raw = model()
    good = pack(doc, raw)
    binding = stage(folder, good)
    wall = dict(id="wall", name="wall", kind="library", asset=binding, at=[0, 0], pick_code=7, collision={"mode": "auto"})
    with daemon(folder) as send:
        # Index-aware exact AABB, parent appearing after child, world matrix, visibility and ray hits.
        item = send([wall])["items"][0]
        assert item["has_collider"] and item["aabb_min_m"] == [-1, 1, 0] and item["aabb_max_m"] == [1, 3, 0], item
        parent = dict(id="parent", kind="light", at=[3, 0], at_y=2, scale=[2, 1, 1])
        child = dict(wall, parent="parent", at=[1, 0], rotation_deg=[-90, 0, 0])
        scene = [child, parent]
        item = send(scene, ids=["wall"])["items"][0]
        assert item["world_matrix"][12:] == [5, 2, 0, 1] and item["world_matrix"][0] == 2, item
        assert abs(item["size_m"][2] - 2) < 1e-4 and item["size_m"][0] == 4, item
        hit = send(scene, "physics_probe", origin_m=[5, 9, -2])
        assert hit["entity"] == "wall" and abs(hit["position_m"][1] - 2) < 1e-4, hit
        parent["visible"] = False
        assert not send(scene, "physics_probe", origin_m=[5, 9, -2])["hit"]
        assert not send([dict(child, parent=None, collision={"mode": "none"})])["items"][0]["has_collider"]
        assert send([dict(wall, collision={"mode": "box"})])["items"][0]["has_collider"]

        # Mirrored node, UV1+MASK, GPU buffer reuse, actual color and pick values.
        second = dict(wall, id="other", pick_code=8, at=[10, 0])
        camera = {"position": [0, 2, 4], "target": [0, 2, 0], "fov": 45}
        cap = send([wall, second], "capture", width=WIDTH, height=HEIGHT, view=camera)
        assert cap["gpu_meshes"] == 1 and cap["drawables"] == 2, cap
        assert cap["gpu_texture_bytes"] and not cap["texture_load_failures"], cap

        def pixel(name, x):
            offset = 3 * (WIDTH * (HEIGHT // 2) + x)
            return tuple((folder / name).read_bytes()[offset:offset+3])

        left, right = WIDTH // 2 - 26, WIDTH // 2 + 26
        assert pixel("ids.raw", left) == (0, 0, 112) and pixel("ids.raw", right) == (0, 0, 0), (pixel("ids.raw", left), pixel("ids.raw", right))
        r, g, b = pixel("rgb.raw", left)
        assert g > r + 15 and g > b + 15, (r, g, b)
        assert any(pixel("depth.raw", left)) and not any(pixel("depth.raw", right))

        # Reject tampering and symlinks even when daemon still has that scene cached.
        original = folder / binding["file"]
        original.write_bytes(good[:-1] + b"x")
        send([wall], invalid=True)
        original.write_bytes(good)
        assert send([wall])["items"][0]["has_bounds"]
        alt = folder / "other.glb"
        original.rename(alt)
        original.symlink_to(alt)
        send([wall], invalid=True)
        original.unlink()
        alt.rename(original)
        send([dict(wall, asset=dict(binding, file="../" + original.name))], invalid=True)

        # Bypass Python admission and pass intentionally malformed assets directly to Swift.
        def reject_change(path, value):
            changed = copy.deepcopy(doc)
            target = changed
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            send([dict(wall, asset=stage(folder, pack(changed, raw)))], invalid=True)

        cases = [
            (["accessors", 0, "count"], -1), (["accessors", 0, "count"], 2**63-1),
            (["accessors", 0, "bufferView"], -1), (["bufferViews", 0, "byteOffset"], 2**63-1),
            (["bufferViews", 0, "byteLength"], 99), (["bufferViews", 1, "byteLength"], 11),
            (["textures", 0, "source"], -1), (["images", 0, "bufferView"], -1),
            (["images", 0], {"uri": "../other.png"}), (["scene"], -1),
            (["nodes", 1, "mesh"], -1), (["nodes", 1, "children"], [0]),
            (["meshes", 0, "primitives", 0, "attributes", "COLOR_0"], -1),
            (["nodes", 1, "rotation"], [0, 0, 0, 0]),
        ]
        for path, value in cases:
            reject_change(path, value)
        for data in (good[:-1], pack(doc, raw[:100] + b"\xff\xff" + raw[102:]), pack(doc, struct.pack("<f", float("nan")) + raw[4:])):
            send([dict(wall, asset=stage(folder, data))], invalid=True)
        assert send([wall])["items"][0]["has_bounds"]

        crate = dict(id="crate", kind="crate", at=[0, 0])
        assert send([crate], "physics_probe", origin_m=[0, 6, 0])["mass_kg"] == 20
        crate["physics"] = {"mass_kg": 38}
        assert send([crate], "physics_probe", origin_m=[0, 6, 0])["mass_kg"] == 38
        cubes = [dict(id=f"cube{i}", kind="primitive", at=[0, 0], primitive={"shape":"box", "size_m":[1, 1, 1]}) for i in range(10)]
        report = send(cubes, mode="overlaps", sample_limit=3)
        assert report["intersections_count"] == 45 and len(report["intersections"]) == 3, report
        print(json.dumps({"ok": True, "gpu": cap["gpu"], "green_pixel": [r, g, b], "meshes": cap["gpu_meshes"],
                          "malformed_rejected": len(cases)+3, "overlaps": report["intersections_count"]}))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="venus-model-") as tmp:
        check(Path(tmp))
