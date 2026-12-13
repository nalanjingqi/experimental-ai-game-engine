from .i18n import tr
import binascii
import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import uuid
import zlib
from collections import Counter
from copy import deepcopy
from functools import lru_cache
from contextlib import contextmanager
from pathlib import Path
from statistics import median

from . import state
from . import worker
from . import workspace
from .state import Fault

try:
    import numpy as _np
except ImportError:
    _np = None

PIXEL_V2 = struct.Struct("<If3B")  # frame ID, metres, RGB8
PIXEL = struct.Struct("<HH3B")  # entity code, view-axis depth in cm, RGB8
STEERING = json.loads((workspace.GAME / "steering_profile.json").read_text(encoding="utf-8"))
ROUTES = (
    "bridge_to_beacon",
    "wade_and_drift",
    "raft_passage",
    "sail_passage",
    "tack_to_berth",
    "surface_braking",
    "crate_push",
    "freight_carry",
    "freight_voyage",
    "freight_balance",
    "freight_gust",
)
ROUTE_SCRIPTS = {r: r for r in ROUTES}


def write_png(path, width, height, samples, bits, color_type, stride):
    def chunk(name, body):
        return struct.pack(">I", len(body)) + name + body + struct.pack(">I", binascii.crc32(name + body) & 0xFFFFFFFF)

    if _np is not None and isinstance(samples, (bytes, bytearray, memoryview)):
        arr = _np.frombuffer(samples, dtype=_np.uint8).reshape(height, stride)
        padded = _np.empty((height, stride + 1), dtype=_np.uint8)
        padded[:, 0] = 0
        padded[:, 1:] = arr
        rows = padded.tobytes()
    else:
        rows = b"".join(b"\x00" + samples[y * stride : (y + 1) * stride] for y in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, bits, color_type, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def _paeth(a, b, c):
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def read_png_rgb(path):
    """Pure-stdlib PNG decoder returning (width, height, rgb_bytes) for 8-bit RGB/RGBA PNGs."""
    raw = Path(path).read_bytes()
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise Fault("capture_invalid", tr("Cannot parse PNG"), file=str(path))
    pos = 8
    width = height = bits = color_type = 0
    idat = bytearray()
    while pos + 8 <= len(raw):
        length, ctype = struct.unpack(">I4s", raw[pos : pos + 8])
        body = raw[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, bits, color_type, _comp, _filt, _inter = struct.unpack(">IIBBBBB", body)
        elif ctype == b"IDAT":
            idat.extend(body)
        elif ctype == b"IEND":
            break
    if bits != 8 or color_type not in (2, 6):
        raise Fault("capture_invalid", tr("Unsupported PNG pixel format"), bits=bits, color_type=color_type)
    bpp = 3 if color_type == 2 else 4
    stride = width * bpp
    data = zlib.decompress(bytes(idat))
    out = bytearray(height * stride)
    prev = bytes(stride)
    idx = 0
    for y in range(height):
        filt = data[idx]
        idx += 1
        line = data[idx : idx + stride]
        idx += stride
        row = bytearray(stride)
        if filt == 0:
            row[:] = line
        elif filt == 1:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (line[i] + left) & 0xFF
        elif filt == 2:
            for i in range(stride):
                row[i] = (line[i] + prev[i]) & 0xFF
        elif filt == 3:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif filt == 4:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                up = prev[i]
                ul = prev[i - bpp] if i >= bpp else 0
                row[i] = (line[i] + _paeth(left, up, ul)) & 0xFF
        else:
            raise Fault("capture_invalid", tr("Unknown PNG filter"), filter=filt)
        out[y * stride : (y + 1) * stride] = row
        prev = row
    if bpp == 3:
        return width, height, bytes(out)
    if _np is not None:
        return width, height, _np.frombuffer(out, dtype=_np.uint8).reshape(height, width, 4)[:, :, :3].tobytes()
    rgb = bytearray(width * height * 3)
    rgb[0::3] = out[0::4]
    rgb[1::3] = out[1::4]
    rgb[2::3] = out[2::4]
    return width, height, bytes(rgb)


def _fit_tile_rgb(w, h, data, tw, th, bg=(20, 26, 26)):
    """Scale (preserve aspect) and center-pad an RGB buffer into exact tw x th dimensions."""
    if w == tw and h == th:
        return data
    scale = min(tw / max(w, 1), th / max(h, 1))
    nw = max(1, min(tw, int(round(w * scale))))
    nh = max(1, min(th, int(round(h * scale))))
    ox = (tw - nw) // 2
    oy = (th - nh) // 2
    if _np is not None:
        src = _np.frombuffer(data, dtype=_np.uint8).reshape(h, w, 3)
        ys = _np.clip((_np.arange(nh) * h) // nh, 0, h - 1)
        xs = _np.clip((_np.arange(nw) * w) // nw, 0, w - 1)
        resized = src[ys[:, None], xs[None, :]]
        out = _np.empty((th, tw, 3), dtype=_np.uint8)
        out[:, :] = bg
        out[oy : oy + nh, ox : ox + nw] = resized
        return out.tobytes()
    out = bytearray(bytes(bg) * (tw * th))
    x_map = [min(w - 1, (x * w) // nw) for x in range(nw)]
    for y in range(nh):
        sy = min(h - 1, (y * h) // nh)
        s_row = sy * w * 3
        d_row = ((oy + y) * tw + ox) * 3
        for x, sx in enumerate(x_map):
            si = s_row + sx * 3
            di = d_row + x * 3
            out[di : di + 3] = data[si : si + 3]
    return bytes(out)


def stitch_grid_png(tile_paths, output_path, columns, border=4, bg=(20, 26, 26), tile_size=None):
    tiles = [read_png_rgb(p) for p in tile_paths]
    tw, th = tile_size if tile_size else (tiles[0][0], tiles[0][1])
    fitted = [_fit_tile_rgb(w, h, data, tw, th, bg) for (w, h, data) in tiles]
    cols = max(1, min(columns, len(fitted)))
    rows = math.ceil(len(fitted) / cols)
    gw = cols * tw + (cols + 1) * border
    gh = rows * th + (rows + 1) * border
    if _np is not None:
        canvas = _np.empty((gh, gw, 3), dtype=_np.uint8)
        canvas[:, :] = bg
        for idx, data in enumerate(fitted):
            r, c = divmod(idx, cols)
            y0 = border + r * (th + border)
            x0 = border + c * (tw + border)
            canvas[y0 : y0 + th, x0 : x0 + tw] = _np.frombuffer(data, dtype=_np.uint8).reshape(th, tw, 3)
        write_png(output_path, gw, gh, canvas.tobytes(), 8, 2, gw * 3)
    else:
        bg_row = bytes(bg) * gw
        canvas = bytearray(bg_row * gh)
        for idx, data in enumerate(fitted):
            r, c = divmod(idx, cols)
            y0 = border + r * (th + border)
            x0 = border + c * (tw + border)
            for y in range(th):
                dst = ((y0 + y) * gw + x0) * 3
                src = y * tw * 3
                canvas[dst : dst + tw * 3] = data[src : src + tw * 3]
        write_png(output_path, gw, gh, canvas, 8, 2, gw * 3)
    return gw, gh, cols, rows


def native_binary():
    env_bin = os.environ.get("VENUS_NATIVE_BIN")
    if env_bin and os.access(env_bin, os.X_OK):
        return env_bin
    bundle = os.environ.get("VENUS_APP_PATH")
    if bundle:
        cand = Path(bundle) / "Contents/MacOS/VenusEngine"
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    local = workspace.HOME / "native/build/VenusEngine"
    if local.is_file() and os.access(local, os.X_OK):
        return str(local)
    builder = workspace.HOME / "native/build_native.py"
    if builder.is_file():
        subprocess.run([sys.executable, str(builder)], cwd=workspace.HOME, stdout=sys.stderr, check=True)
        if local.is_file() and os.access(local, os.X_OK):
            return str(local)
    raise Fault("renderer_missing", tr("Runtime missing. Run python3 native/build_native.py."))


def run_native(stage, doc, mode_flag, arguments, marker, timeout_s=100):
    snap = stage / "snapshot.json"
    snap.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    command = [native_binary(), mode_flag, str(snap), str(stage), *arguments]
    proc = subprocess.run(
        command,
        cwd=workspace.HOME,
        env=workspace.runtime_env(),
        capture_output=True,
        text=True,
        timeout=timeout_s,
    )
    output = proc.stdout + "\n" + proc.stderr
    record = next((s[len(marker) :] for s in reversed(output.splitlines()) if s.startswith(marker)), None)
    snap.unlink(missing_ok=True)
    if proc.returncode == 0 and record:
        return json.loads(record), []
    for line in output.splitlines():
        if line.startswith("VENUS_MODEL_ERROR "):
            raise Fault("model_load_failed", tr("Project model failed to load"), detail=json.loads(line.split(" ", 1)[1]))
    raise Fault("render_failed", tr("Native request incomplete"), mode=mode_flag, exit_code=proc.returncode, detail=output[-2200:])


def _inspect_target_numpy(stage, target, labels_arr, codes, rgb, registry, width, height, label_lut):
    if label_lut is None:
        raw = (stage/"target.u32.raw").read_bytes()
        if len(raw) != width * height * 4:
            raise Fault("capture_invalid", tr("Diagnostic image dimensions differ"))
        iso = _np.frombuffer(raw, dtype="<u4").reshape(height, width)
    else:
        raw = (stage / "target.raw").read_bytes().translate(label_lut)
        if len(raw) != width * height * 3:
            raise Fault("capture_invalid", tr("Diagnostic image dimensions differ"))
        raw_arr = _np.frombuffer(raw, dtype=_np.uint8).reshape(height, width, 3)
        iso = (
            (raw_arr[:, :, 0].astype(_np.uint16) << 8)
            | (raw_arr[:, :, 1].astype(_np.uint16) << 4)
            | raw_arr[:, :, 2].astype(_np.uint16)
        )
    nz = iso != 0
    bad = nz & ((iso != target) | (codes == 0))
    if bad.any():
        p = int(_np.flatnonzero(bad.ravel())[0])
        raise Fault("capture_invalid", tr("Diagnostic and full entity passes misaligned"), pixel=p)
    vis = nz & (codes == target)
    occ = nz & (codes != target)
    vis_count = int(vis.sum())
    if vis_count != registry[target]["visible_pixels"]:
        raise Fault("capture_invalid", tr("Visible pixels missing from projection"))
    mask = _np.zeros((height, width), dtype=_np.uint8)
    mask[vis] = 255
    mask[occ] = 112
    occ_codes, occ_counts = _np.unique(codes[occ], return_counts=True)
    blockers = Counter({int(k): int(v) for k, v in zip(occ_codes.tolist(), occ_counts.tolist())})

    lin_lut = _np.array([(v / 255.0 / 12.92 if v <= 10 else ((v / 255.0 + 0.055) / 1.055) ** 2.4) for v in range(256)], dtype=_np.float64)
    rgb_arr = _np.frombuffer(rgb, dtype=_np.uint8).reshape(height, width, 3)
    lum = 0.2126 * lin_lut[rgb_arr[:, :, 0]] + 0.7152 * lin_lut[rgb_arr[:, :, 1]] + 0.0722 * lin_lut[rgb_arr[:, :, 2]]

    contrast_parts = []
    sky_parts = []
    outside = mask == 0
    shifts = (
        (vis[:, 1:], outside[:, :-1], lum[:, 1:], lum[:, :-1], codes[:, :-1]),
        (vis[:, :-1], outside[:, 1:], lum[:, :-1], lum[:, 1:], codes[:, 1:]),
        (vis[1:, :], outside[:-1, :], lum[1:, :], lum[:-1, :], codes[:-1, :]),
        (vis[:-1, :], outside[1:, :], lum[:-1, :], lum[1:, :], codes[1:, :]),
    )
    for p_vis, q_out, la, lb, q_code in shifts:
        edge = p_vis & q_out
        if edge.any():
            a = la[edge]
            b = lb[edge]
            ratios = (_np.maximum(a, b) + 0.05) / (_np.minimum(a, b) + 0.05)
            contrast_parts.append(ratios)
            is_sky = q_code[edge] == 0
            if is_sky.any():
                sky_parts.append(ratios[is_sky])
    all_contrasts = _np.concatenate(contrast_parts) if contrast_parts else _np.empty(0, dtype=_np.float64)
    all_sky = _np.concatenate(sky_parts) if sky_parts else _np.empty(0, dtype=_np.float64)
    projected = vis_count + sum(blockers.values())
    write_png(stage / "target_mask.png", width, height, mask.tobytes(), 8, 0, width)
    (stage / "target.raw").unlink()
    return {
        "target": registry[target]["id"],
        "projected_pixels": projected,
        "visible_pixels": vis_count,
        "visible_fraction": vis_count / projected if projected else None,
        "occluders": [{"id": registry[k]["id"], "kind": registry[k]["kind"], "pixels": n} for k, n in blockers.most_common()],
        "edge_pairs": int(all_contrasts.size),
        "median_edge_contrast": float(_np.median(all_contrasts)) if all_contrasts.size else None,
        "sky_edge_pairs": int(all_sky.size),
        "median_sky_edge_contrast": float(_np.median(all_sky)) if all_sky.size else None,
        "mask_values": {"outside": 0, "occluded": 112, "visible": 255},
    }


def inspect_target(stage, target, labels, rgb, registry, width, height, label_lut):
    wide = label_lut is None
    if wide:
        raw = memoryview((stage / "target.u32.raw").read_bytes()).cast("I")
        if len(raw)!=width * height:
            raise Fault("capture_invalid", tr("Diagnostic image dimensions differ"))
    else:
        raw = (stage / "target.raw").read_bytes().translate(label_lut)
    if not wide and len(raw) != width * height * 3:
        raise Fault("capture_invalid", tr("Diagnostic image dimensions differ"))
    mask = bytearray(width * height)
    visible = []
    blockers = Counter()
    for p in range(len(mask)):
        i = p * 3
        isolated = raw[p] if wide else raw[i] << 8 | raw[i + 1] << 4 | raw[i + 2]
        if not isolated:
            continue
        front = labels[p] if wide else labels[i] << 8 | labels[i + 1] << 4 | labels[i + 2]
        if isolated != target or not front:
            raise Fault("capture_invalid", tr("Diagnostic and full entity passes misaligned"), pixel=p)
        if front == target:
            mask[p] = 255
            visible.append(p)
        else:
            mask[p] = 112
            blockers[front] += 1
    if len(visible) != registry[target]["visible_pixels"]:
        raise Fault("capture_invalid", tr("Visible pixels missing from projection"))
    linear = [(v / 255 / 12.92 if v <= 10 else ((v / 255 + 0.055) / 1.055) ** 2.4) for v in range(256)]

    def luminance(p):
        i = 3 * p
        return 0.2126 * linear[rgb[i]] + 0.7152 * linear[rgb[i + 1]] + 0.0722 * linear[rgb[i + 2]]

    contrasts, sky = [], []
    for p in visible:
        x, y = p % width, p // width
        neighbors = []
        if x:
            neighbors.append(p - 1)
        if x + 1 < width:
            neighbors.append(p + 1)
        if y:
            neighbors.append(p - width)
        if y + 1 < height:
            neighbors.append(p + width)
        for q in neighbors:
            if mask[q]:
                continue
            a, b = luminance(p), luminance(q)
            ratio = (max(a, b) + 0.05) / (min(a, b) + 0.05)
            contrasts.append(ratio)
            if (labels[q] == 0 if wide else labels[q * 3 : q * 3 + 3] == b"\0\0\0"):
                sky.append(ratio)
    projected = len(visible) + sum(blockers.values())
    write_png(stage / "target_mask.png", width, height, mask, 8, 0, width)
    (stage / "target.raw").unlink()
    return {
        "target": registry[target]["id"],
        "projected_pixels": projected,
        "visible_pixels": len(visible),
        "visible_fraction": len(visible) / projected if projected else None,
        "occluders": [{"id": registry[k]["id"], "kind": registry[k]["kind"], "pixels": n} for k, n in blockers.most_common()],
        "edge_pairs": len(contrasts),
        "median_edge_contrast": median(contrasts) if contrasts else None,
        "sky_edge_pairs": len(sky),
        "median_sky_edge_contrast": median(sky) if sky else None,
        "mask_values": {"outside": 0, "occluded": 112, "visible": 255},
    }


def _wide_maps(stage, doc, width, height, target):
    n = width * height
    raw, depths, rgb = ((stage/name).read_bytes() for name in ("ids.u32.raw","depth.f32.raw","rgb.raw"))
    if (len(raw),len(depths),len(rgb)) != (4*n,4*n,3*n):
        raise Fault("capture_invalid", tr("Depth and ID dimensions differ"))
    registry = {}
    boxes = {}
    colors = {}
    fields = ("guid","cell_id","cell_revision","appearance_seed","parent")
    for i, ent in enumerate(doc["entities"]):
        code=ent["pick_code"]
        if not 0 < code <= 0xffffffff or code in registry:
            raise Fault("capture_invalid",tr("Invalid or duplicate frame ID"),code=code)
        entry=state.entry_info(ent,i)
        entry.update({k:ent[k] for k in fields if k in ent})
        # Human-readable swatches only. Authoritative lookup always uses the
        # complete UInt32 code in pixels.v2.zlib, even if RGB swatches collide.
        color=(bytes(((code>>8)*17, ((code>>4)&15)*17, (code&15)*17)) if code<=4095
               else (((code*0x9e3779b1)&0xffffff) or 1).to_bytes(3,"big"))
        entry["id_rgb"]="#"+color.hex().upper()
        colors[code]=color
        registry[code]=entry
        boxes[code]=[width,height,-1,-1,0]

    if _np is not None:
        ids=_np.frombuffer(raw,dtype="<u4")
        z=_np.frombuffer(depths,dtype="<f4")
        if ((ids==0)!=(z==0)).any() or not _np.isfinite(z).all() or (z<0).any():
            raise Fault("capture_invalid",tr("Entity and depth passes misaligned"))
        # Group once, never rescan an entire image for each visual instance.
        indices=_np.flatnonzero(ids)
        order=indices[_np.argsort(ids[indices],kind="stable")]
        sorted_codes=ids[order]
        unique,starts,counts=_np.unique(sorted_codes,return_index=True,return_counts=True)
        palette=_np.zeros((n,3),dtype=_np.uint8)
        if len(order):
            y,x=_np.divmod(order,width)
            coords=zip(_np.minimum.reduceat(x,starts),_np.minimum.reduceat(y,starts),
                       _np.maximum.reduceat(x,starts),_np.maximum.reduceat(y,starts),counts)
            lut=[]
            for code,box in zip(unique.tolist(),coords):
                if code not in boxes:
                    raise Fault("capture_invalid",tr("Unregistered frame ID"),code=code)
                boxes[code]=list(map(int,box))
                lut.append(tuple(colors[code]))
            palette[order]=_np.repeat(_np.array(lut,dtype="u1"),counts,axis=0)
        # Python's memoryview yields a double. Promote before multiplication so
        # half-centimetre boundaries round identically with and without NumPy.
        centimetres = _np.rint(z.astype(_np.float64) * 100.0)
        c = centimetres.clip(0, 65535).astype(">u2")
        depth_png=c.tobytes()
        image=palette.tobytes()
        rec=_np.empty(n,dtype=[("id","<u4"),("z","<f4"),("rgb","3u1")])
        rec["id"],rec["z"],rec["rgb"]=ids,z,_np.frombuffer(rgb,dtype="u1").reshape(n,3)
        packed=rec.tobytes()
        narrow = ids.max() <= 65535 and centimetres.max() <= 65535
        if narrow:
            v1=_np.empty(n,dtype=[("id","<u2"),("z","<u2"),("rgb","3u1")])
            v1["id"],v1["z"],v1["rgb"]=ids,c,rec["rgb"]
            legacy=v1.tobytes()
    else:
        ids=memoryview(raw).cast("I")
        z=memoryview(depths).cast("f")
        packed=bytearray(11*n)
        depth_png=bytearray(2*n)
        image=bytearray(3*n)
        legacy=bytearray(7*n)
        narrow=True
        for channel in range(4):
            packed[channel::11]=raw[channel::4]
            packed[channel+4::11]=depths[channel::4]
        for channel in range(3):
            packed[8+channel::11]=legacy[4+channel::7]=rgb[channel::3]
        for idx,code in enumerate(ids):
            depth=z[idx]
            if not math.isfinite(depth) or depth<0 or bool(code)!=bool(depth) or (code and code not in boxes):
                raise Fault("capture_invalid",tr("Entity and depth passes misaligned"),code=code)
            if not code:continue
            b=boxes[code]
            y,x=divmod(idx,width)
            if x<b[0]:b[0]=x
            if y<b[1]:b[1]=y
            if x>b[2]:b[2]=x
            if y>b[3]:b[3]=y
            b[4]+=1
            image[3*idx:3*idx+3]=colors[code]
            cm=round(depth*100)
            struct.pack_into(">H",depth_png,idx*2,min(65535,cm))
            narrow=narrow and code<=65535 and cm<=65535
            if narrow:PIXEL.pack_into(legacy,idx*7,code,cm,*rgb[idx*3:idx*3+3])
    for code,entry in registry.items():
        box=boxes[code]
        entry.update(visible_pixels=box[4],bbox_px_inclusive=box[:4] if box[4] else None)
    visibility=None
    if target:
        if _np is not None:
            visibility=_inspect_target_numpy(stage,target,None,ids.reshape(height,width),rgb,registry,width,height,None)
        else:
            visibility=inspect_target(stage,target,ids,rgb,registry,width,height,None)
    write_png(stage/"ids.png",width,height,image,8,2,width*3)
    write_png(stage/"depth_cm.png",width,height,depth_png,16,0,width*2)
    (stage/"pixels.v2.zlib").write_bytes(zlib.compress(packed,3))
    if narrow:
        (stage/"pixels.zlib").write_bytes(zlib.compress(legacy,3))
    for name in ("ids.raw","depth.raw","rgb.raw","ids.u32.raw","depth.f32.raw","target.u32.raw"):
        (stage/name).unlink(missing_ok=True)
    return registry,visibility


def encode_maps(stage, doc, width, height, target):
    if (stage/"ids.u32.raw").exists():
        return _wide_maps(stage,doc,width,height,target)
    count = width * height
    buffers = [(stage / name).read_bytes() for name in ("ids.raw", "depth.raw", "rgb.raw")]
    if any(len(b) != count * 3 for b in buffers):
        raise Fault("capture_invalid", tr("GPU image sizes differ"))
    labels, depths, rgb = buffers
    label_lut = bytes(round(x * 16 / 255) for x in range(256))
    depth_lut = bytes(round(x * 32 / 255) for x in range(256))
    labels = labels.translate(label_lut)
    depths = depths.translate(depth_lut)
    registry = {e["pick_code"]: state.entry_info(e, index) for index, e in enumerate(doc["entities"])}

    if _np is not None:
        labels_arr = _np.frombuffer(labels, dtype=_np.uint8).reshape(height, width, 3)
        depths_arr = _np.frombuffer(depths, dtype=_np.uint8).reshape(height, width, 3)
        rgb_arr = _np.frombuffer(rgb, dtype=_np.uint8).reshape(height, width, 3)
        codes = (
            (labels_arr[:, :, 0].astype(_np.uint16) << 8)
            | (labels_arr[:, :, 1].astype(_np.uint16) << 4)
            | labels_arr[:, :, 2].astype(_np.uint16)
        )
        depth_cm = (
            (depths_arr[:, :, 0].astype(_np.uint16) << 10)
            | (depths_arr[:, :, 1].astype(_np.uint16) << 5)
            | depths_arr[:, :, 2].astype(_np.uint16)
        )
        mismatch = (codes == 0) != (depth_cm == 0)
        if mismatch.any():
            p = int(_np.flatnonzero(mismatch.ravel())[0])
            y, x = divmod(p, width)
            raise Fault("capture_invalid", tr("Entity and depth passes misaligned"), x=x, y=y, code=int(codes[y, x]), depth_cm=int(depth_cm[y, x]))
        unique_codes = _np.unique(codes)
        boxes = {code: [width, height, -1, -1, 0] for code in registry}
        for c_val in unique_codes.tolist():
            if c_val == 0:
                continue
            if c_val not in registry:
                ys, xs = _np.nonzero(codes == c_val)
                raise Fault(
                    "capture_invalid",
                    tr("Entity and depth passes misaligned"),
                    x=int(xs[0]),
                    y=int(ys[0]),
                    code=c_val,
                    depth_cm=int(depth_cm[ys[0], xs[0]]),
                )
            ys, xs = _np.nonzero(codes == c_val)
            boxes[c_val] = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()), int(ys.size)]
        rec = _np.empty((height, width), dtype=_np.dtype([("code", "<u2"), ("depth", "<u2"), ("r", "u1"), ("g", "u1"), ("b", "u1")]))
        rec["code"] = codes
        rec["depth"] = depth_cm
        rec["r"] = rgb_arr[:, :, 0]
        rec["g"] = rgb_arr[:, :, 1]
        rec["b"] = rgb_arr[:, :, 2]
        packed = rec.tobytes()
        depth_png = depth_cm.astype(">u2").tobytes()
        for code, entry in registry.items():
            box = boxes[code]
            entry["visible_pixels"] = box[4]
            entry["bbox_px_inclusive"] = box[:4] if box[4] else None
            entry["id_rgb"] = "#{:02X}{:02X}{:02X}".format((code >> 8) * 17, ((code >> 4) & 15) * 17, (code & 15) * 17)
        raw_ids = labels.translate(bytes(min(x * 17, 255) for x in range(256)))
        write_png(stage / "ids.png", width, height, raw_ids, 8, 2, width * 3)
        write_png(stage / "depth_cm.png", width, height, depth_png, 16, 0, width * 2)
        (stage / "pixels.zlib").write_bytes(zlib.compress(packed))
        visibility = _inspect_target_numpy(stage, target, labels_arr, codes, rgb, registry, width, height, label_lut) if target else None
    else:
        boxes = {code: [width, height, -1, -1, 0] for code in registry}
        packed = bytearray(count * PIXEL.size)
        depth_png = bytearray(count * 2)
        for y in range(height):
            for x in range(width):
                p = y * width + x
                i = p * 3
                code = labels[i] << 8 | labels[i + 1] << 4 | labels[i + 2]
                depth = depths[i] << 10 | depths[i + 1] << 5 | depths[i + 2]
                if (code and code not in registry) or (code == 0) != (depth == 0):
                    raise Fault("capture_invalid", tr("Entity and depth passes misaligned"), x=x, y=y, code=code, depth_cm=depth)
                if code:
                    b = boxes[code]
                    b[0], b[1], b[2], b[3] = min(x, b[0]), min(y, b[1]), max(x, b[2]), max(y, b[3])
                    b[4] += 1
                PIXEL.pack_into(packed, p * PIXEL.size, code, depth, rgb[i], rgb[i + 1], rgb[i + 2])
                struct.pack_into(">H", depth_png, p * 2, depth)
        for code, entry in registry.items():
            box = boxes[code]
            entry["visible_pixels"] = box[4]
            entry["bbox_px_inclusive"] = box[:4] if box[4] else None
            entry["id_rgb"] = "#{:02X}{:02X}{:02X}".format((code >> 8) * 17, ((code >> 4) & 15) * 17, (code & 15) * 17)
        raw_ids = labels.translate(bytes(min(x * 17, 255) for x in range(256)))
        write_png(stage / "ids.png", width, height, raw_ids, 8, 2, width * 3)
        write_png(stage / "depth_cm.png", width, height, depth_png, 16, 0, width * 2)
        (stage / "pixels.zlib").write_bytes(zlib.compress(packed))
        visibility = inspect_target(stage, target, labels, rgb, registry, width, height, label_lut) if target else None

    for name in ("ids.raw", "depth.raw", "rgb.raw"):
        (stage / name).unlink()
    return registry, visibility


@contextmanager
def staged_output(output):
    if output.exists():
        raise Fault("frame_exists", tr("Output already exists"), output=str(output))
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".venus-render-", dir=output.parent))
    try:
        yield stage
        with state.locked():
            if output.exists():
                raise Fault("frame_exists", tr("Output already exists"), output=str(output))
            stage.rename(output)
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def hash_files(folder, names):
    return {str(name): hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in names}


def runtime_hash(*entry_points):
    nb = Path(native_binary())
    ml = nb.parent / "default.metallib"
    if not ml.is_file():
        ml = nb.parent.parent / "Resources/default.metallib"
    hashes = {
        "VenusEngine": hashlib.sha256(nb.read_bytes()).hexdigest() if nb.is_file() else None,
        "default.metallib": hashlib.sha256(ml.read_bytes()).hexdigest() if ml.is_file() else None,
        "entry_points": list(entry_points),
    }
    for key in workspace.STATION_MOTION:
        file = workspace.station_motion_file(key)
        hashes[key] = hashlib.sha256(file.read_bytes()).hexdigest() if file.is_file() else None
    return state.digest(hashes)


def _worker_runtime_hash():
    return runtime_hash("native_daemon")


def physics_probe(params):
    slide_fields = {"direction_xz", "speed_mps", "duration_s"}
    if params.get("mode", "ray") != "slide" and slide_fields.intersection(params):
        raise Fault("invalid_params", tr("Slide parameters require slide mode"))
    if "direction_xz" in params and sum(v * v for v in params["direction_xz"]) < 1e-10:
        raise Fault("invalid_params", tr("Slide direction must be nonzero"))
    doc = state.load()
    chash = state.content_hash(doc)
    result = None
    with tempfile.TemporaryDirectory(prefix="venus-contact-") as temp:
        tdir = Path(temp)
        snap = tdir / "snapshot.json"
        snap.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        result = worker.request(
            "headless",
            "headless",
            native_binary(),
            _worker_runtime_hash(),
            "physics_probe",
            snap,
            chash,
            str(tdir),
            params,
            timeout_s=60.0,
        )
        if result is None or "_venus_error" in result:
            result, _ = run_native(tdir, doc, "--physics-probe", [json.dumps(params)], "VENUS_PHYSICS ", timeout_s=60)
    return {**result, "revision": doc["revision"], "content_sha256": chash, "runtime_sha256": runtime_hash("physics_probe")}


def spatial(params, doc=None):
    mode = params.get("mode", "bounds")
    if mode == "nearby" and "origin_m" not in params and "entity" not in params:
        raise Fault("invalid_params", tr("nearby requires origin_m or entity"))
    if mode == "line_of_sight":
        if not any(k in params for k in ("from_m", "from_camera", "from_entity")):
            raise Fault("invalid_params", tr("Provide from_m, from_camera or from_entity"))
        if not any(k in params for k in ("to_m", "to_entity")):
            raise Fault("invalid_params", tr("Provide to_m or to_entity"))
    if mode == "ground" and not params.get("points_xz"):
        raise Fault("invalid_params", tr("ground needs nonempty points_xz"))
    start = time.perf_counter()
    timings = {}
    doc = state.load(timings=timings) if doc is None else doc
    h0 = time.perf_counter()
    chash = state.content_hash(doc)
    timings["hash_ms"] = round((time.perf_counter()-h0)*1000,3)
    with tempfile.TemporaryDirectory(prefix="venus-spatial-") as temp:
        tdir = Path(temp)
        snap = tdir / "snapshot.json"
        encoded = time.perf_counter()
        # Editing receipts are irrelevant to the native read-only snapshot.
        snap.write_text(json.dumps({**doc, "history":[]}, ensure_ascii=False), encoding="utf-8")
        timings["snapshot_ms"] = round((time.perf_counter()-encoded)*1000,3)
        native_start = time.perf_counter()
        res = worker.request(
            "headless",
            "headless",
            native_binary(),
            _worker_runtime_hash(),
            "spatial",
            snap,
            chash,
            str(tdir),
            params,
            timeout_s=60.0,
        )
        if res is None:
            res, _ = run_native(tdir, doc, "--spatial", [json.dumps(params)], "VENUS_SPATIAL ", timeout_s=60)
        elif "_venus_error" in res:
            err = res["_venus_error"]
            detail = err.get("detail", err)
            code = detail.get("error", err.get("error", "spatial_failed"))
            if code == "entity_missing":
                missing = detail.get("id", "")
                raise Fault(
                    "entity_missing",
                    tr("Entity missing from scene"),
                    id=missing,
                    suggestions=state.suggest_ids(missing, [e["id"] for e in doc["entities"]]),
                )
            if code == "camera_missing":
                raise Fault("camera_missing", tr("Camera missing from scene"), camera=detail.get("camera"))
            raise Fault(code, tr("Spatial query failed"), detail=detail)
        elif "error" in res:
            code = res["error"]
            if code == "entity_missing":
                missing = res.get("id", "")
                raise Fault(
                    "entity_missing",
                    tr("Entity missing from scene"),
                    id=missing,
                    suggestions=state.suggest_ids(missing, [e["id"] for e in doc["entities"]]),
                )
            raise Fault(code, tr("Spatial query failed"), detail=res)
    timings["native_roundtrip_ms"] = round((time.perf_counter()-native_start)*1000,3)
    timings["total_ms"] = round((time.perf_counter()-start)*1000,3)
    res["stats"] = {**res.get("stats",{}), **timings}
    return {**res, "scene": doc["id"], "revision": doc["revision"], "content_sha256": chash}


def _validate_view(doc, view_spec):
    if not view_spec:
        return
    if ("position" in view_spec) != ("target" in view_spec):
        raise Fault("invalid_params", tr("Provide both position and target"))
    if "position" in view_spec and view_spec["position"] == view_spec["target"]:
        raise Fault("invalid_params", tr("Camera and target must differ"))
    focus = view_spec.get("focus")
    if isinstance(focus, list) and not state.valid_vec3(focus):
        raise Fault("invalid_params", tr("Use three finite coordinates for focus"))
    if isinstance(focus, str):
        ids = [e["id"] for e in doc["entities"]]
        if focus not in ids:
            raise Fault(
                "entity_missing",
                tr("Focus entity missing"),
                id=focus,
                suggestions=state.suggest_ids(focus, ids),
            )


def capture(params, doc=None):
    doc = state.load() if doc is None else doc
    view_spec = params.get("view")
    camera = params.get("camera", doc["cameras"][0]["id"])
    spec = None
    if view_spec:
        _validate_view(doc, view_spec)
        camera = view_spec.get("id", "camera.adhoc")
    else:
        spec = next((c for c in state.cameras(doc) if c["id"] == camera), None)
        if not spec:
            raise Fault(
                "camera_missing",
                tr("Camera missing from scene"),
                camera=camera,
                available=[c["id"] for c in state.cameras(doc)],
                hint=tr("Select a camera from project.describe or provide view."),
            )
    # Match the renderer's layerView24. Keep the full scene for stable source
    # pointers and content hashes, even when only one floor is resident.
    render_doc = doc
    active_ids = None
    if doc.get("passages"):
        floor = (spec or {}).get("layer", doc.get("surface_layer", 0))
        active_ids = {e["id"] for e in doc["entities"]
                      if e.get("layer", 0) == floor or e["kind"] == "player"}
        local = doc.get("layer_environment", {}).get(str(floor), {})
        render_doc = dict(doc, surface_layer=floor, environment={**doc["environment"], **local})
    target = None
    if "target" in params:
        target = next((e["pick_code"] for e in doc["entities"] if e["id"] == params["target"] and
                       (active_ids is None or e["id"] in active_ids)), None)
        if not target:
            raise Fault(
                "entity_missing",
                tr("Visible entity missing"),
                id=params["target"],
                suggestions=state.suggest_ids(params["target"], [e["id"] for e in doc["entities"]]),
            )
    width, height = params.get("width", 960), params.get("height", 600)
    frame_id = uuid.uuid4().hex
    output = Path(params.get("output", workspace.ROOT / ".venus" / "frames" / frame_id)).expanduser().resolve()
    chash = state.content_hash(doc)
    requested_driver = params.get("rendering_driver")
    preferred_driver = requested_driver or ("metal" if sys.platform == "darwin" else "vulkan")

    with staged_output(output) as stage:
        time_s = params.get("time_s", 0.0)
        snap = stage / "snapshot.json"
        snap.write_text(json.dumps(render_doc, ensure_ascii=False), encoding="utf-8")
        gpu = worker.request(
            "gpu",
            preferred_driver,
            native_binary(),
            _worker_runtime_hash(),
            "capture",
            snap,
            chash if render_doc is doc else state.content_hash(render_doc),
            str(stage),
            {
                "camera": "" if view_spec else camera,
                "view": view_spec or {},
                "width": width,
                "height": height,
                "target": target or 0,
                "time_s": time_s,
            },
            timeout_s=90.0,
        )
        retries = []
        if gpu is None or "_venus_error" in gpu:
            arguments = ["" if view_spec else camera, str(width), str(height), str(target or 0), str(time_s)]
            if view_spec:
                arguments.append(json.dumps(view_spec, ensure_ascii=False))
            gpu, retries = run_native(stage, render_doc, "--capture", arguments, "VENUS_GPU ", timeout_s=90)
        else:
            snap.unlink(missing_ok=True)
            if requested_driver and gpu.get("driver") != requested_driver:
                raise Fault("renderer_mismatch", tr("Capture backend mismatch"), expected=requested_driver, actual=gpu.get("driver"))
        resolved_camera = gpu.pop("camera_resolved", None)
        if spec is None:
            spec = resolved_camera
        registry, visibility = encode_maps(stage, doc, width, height, target)
        if active_ids is not None:
            registry = {code: row for code, row in registry.items() if row["id"] in active_ids}
        positions = gpu.pop("world_positions_m")
        wind = gpu.pop("wind")
        water = gpu.pop("water")
        rain = gpu.pop("rain")
        art = gpu.pop("station_art")
        for entry in registry.values():
            entry["world_position_m"] = positions[entry["id"]]
        v2=(stage/"pixels.v2.zlib").is_file()
        files=["rgb.png","ids.png","depth_cm.png"]
        files.extend(n for n in ("pixels.zlib","pixels.v2.zlib") if (stage/n).is_file())
        lods=gpu.pop("lod_by_id",{})
        transforms=gpu.pop("frame_transforms",{})
        cell_info = {}
        if doc.get("world_id"):
            from . import world23
            cell_info = world23.frame_identities(doc)
        for entry in registry.values():
            entry.update(cell_info.get(entry["id"], {}))
            if entry["id"] in lods:entry["lod"]=lods[entry["id"]]
            if entry["id"] in transforms:entry["world_transform_columns"]=transforms[entry["id"]]
        if visibility:
            files.append("target_mask.png")
        layers = {}
        if (stage / "water_layers.png").is_file():
            files.append("water_layers.png")
            layers = {
                "file": "water_layers.png",
                "r": "shallow-water blend (0..1)",
                "g": "shore and rock foam coverage (0..1)",
                "b": "water column depth in metres, clipped at 1",
                "encoding": "linear RGB8, non-water pixels black",
            }
        rain_layers = (stage / "rain_water.png").is_file()
        if rain_layers:
            files.append("rain_water.png")
        hashes = hash_files(stage, files)
        manifest = {
            "format_version": 1,
            "frame_id": frame_id,
            "scene": doc["id"],
            "revision": doc["revision"],
            "runtime_sha256": runtime_hash("capture"),
            "content_sha256": chash,
            "width": width,
            "height": height,
            "camera": spec,
            "coordinate_origin": "top-left",
            "depth": "linear view-axis centimetres; 0 = sky",
            "pixel_record": "little endian uint16 entity, uint16 depth_cm, RGB8",
            "simulation": {
                "seed": doc["seed"],
                "time_s": time_s,
                "lighting": state.light_settings(render_doc),
                "wind": wind,
                "water": water,
                "rain": rain,
                "station_art": art,
            },
            "renderer": gpu,
            "retry_count": len(retries),
            "entities": registry,
            "sha256": hashes,
        }
        if v2:
            manifest.update(format_version=2,pixel_source="pixels.v2.zlib",
                pixel_record="little endian uint32 frame id, float32 linear view-axis depth in metres, RGB8",
                depth="linear metres, 0 = no hit. depth_cm.png is a preview clipped at 655.35 m",
                identity_sha256=state.digest({str(k):v for k,v in registry.items()}))
        if visibility:
            manifest["visibility"] = visibility
        if layers:
            manifest["water_layers"] = layers
        if rain_layers:
            manifest["rain_water"] = {
                "file": "rain_water.png",
                "r": "capillary crest coverage",
                "g": "0.5 + resolved surface displacement in metres * 20",
                "b": "instantaneous rainfall",
                "encoding": "linear RGB8, non-water pixels black",
            }
        (stage / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "frame": str(output),
        "frame_id": frame_id,
        "revision": doc["revision"],
        "camera": spec["id"],
        "camera_spec": spec,
        "width": width,
        "height": height,
        "origin": "top-left",
        "visible_entities": sum(e["visible_pixels"] > 0 for e in registry.values()),
        "rgb": str(output / "rgb.png"),
        "ids": str(output / "ids.png"),
        "depth_cm": str(output / "depth_cm.png"),
        "manifest": str(output / "manifest.json"),
        "content_sha256": manifest["content_sha256"],
        "renderer": gpu,
        "simulation": manifest["simulation"],
        **({"visibility": visibility, "mask": str(output / "target_mask.png")} if visibility else {}),
        **({"water_layers": str(output / "water_layers.png")} if layers else {}),
        **({"rain_water": str(output / "rain_water.png")} if rain_layers else {}),
    }


def capture_grid(params):
    doc = state.load()
    chash = state.content_hash(doc)
    tile_w = params.get("tile_width", 480)
    tile_h = params.get("tile_height", 300)
    time_s = params.get("time_s", 0.0)
    view_reqs = []

    if "views" in params:
        for i, item in enumerate(params["views"]):
            if "camera" in item:
                cid = item["camera"]
                if not any(c["id"] == cid for c in state.cameras(doc)):
                    raise Fault("camera_missing", tr("Camera missing from scene"), camera=cid)
                view_reqs.append({"camera": cid, "label": item.get("label", cid)})
            elif "view" in item:
                _validate_view(doc, item["view"])
                view_reqs.append({"view": item["view"], "label": item.get("label", f"view_{i}")})
            else:
                raise Fault("invalid_params", tr("Each view requires camera or view"), index=i)
    else:
        orbit = params.get("orbit", {})
        focus = orbit.get("focus")
        if isinstance(focus, str):
            ids = [e["id"] for e in doc["entities"]]
            if focus not in ids:
                raise Fault("entity_missing", tr("Focus entity missing"), id=focus, suggestions=state.suggest_ids(focus, ids))
        angles = orbit.get("azimuths_deg")
        if not angles:
            count = orbit.get("count", 4)
            angles = [i * (360.0 / count) for i in range(count)]
        elevation = orbit.get("elevation_deg", 22.0)
        fov = orbit.get("fov", 48.0)
        for az in angles:
            v = {"azimuth_deg": az, "elevation_deg": elevation, "fov": fov}
            if focus is not None:
                v["focus"] = focus
            if "distance_m" in orbit:
                v["distance_m"] = orbit["distance_m"]
            view_reqs.append({"view": v, "label": f"az_{int(round(az))}"})
        if orbit.get("include_top", False):
            top_v = {"preset": "top_down", "fov": fov}
            if focus is not None:
                top_v["focus"] = focus
            if "distance_m" in orbit:
                top_v["distance_m"] = orbit["distance_m"]
            view_reqs.append({"view": top_v, "label": "top_down"})

    columns = params.get("columns", 2 if len(view_reqs) <= 4 else 3)
    grid_id = uuid.uuid4().hex
    output = Path(params.get("output", workspace.ROOT / ".venus" / "grids" / grid_id)).expanduser().resolve()
    requested_driver = params.get("rendering_driver")
    preferred_driver = requested_driver or ("metal" if sys.platform == "darwin" else "vulkan")
    worker_params = {"views": view_reqs, "tile_width": tile_w, "tile_height": tile_h, "time_s": time_s}

    with staged_output(output) as stage:
        snap = stage / "snapshot.json"
        snap.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        gpu = worker.request(
            "gpu",
            preferred_driver,
            native_binary(),
            _worker_runtime_hash(),
            "capture_grid",
            snap,
            chash,
            str(stage),
            worker_params,
            timeout_s=90.0,
        )
        if gpu is None or "_venus_error" in gpu:
            gpu, _ = run_native(stage, doc, "--capture-grid", [json.dumps(worker_params, ensure_ascii=False)], "VENUS_GRID ", timeout_s=90)
        else:
            snap.unlink(missing_ok=True)
        views_meta = gpu.pop("views")
        tile_paths = [stage / v["file"] for v in views_meta]
        gw, gh, cols, rows = stitch_grid_png(tile_paths, stage / "grid.png", columns)
        manifest = {
            "format_version": 1,
            "grid_id": grid_id,
            "scene": doc["id"],
            "revision": doc["revision"],
            "content_sha256": chash,
            "time_s": time_s,
            "tile_width": tile_w,
            "tile_height": tile_h,
            "grid_width": gw,
            "grid_height": gh,
            "columns": cols,
            "rows": rows,
            "renderer": gpu,
            "views": views_meta,
        }
        (stage / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "frame": str(output),
        "grid_id": grid_id,
        "revision": doc["revision"],
        "grid_png": str(output / "grid.png"),
        "manifest": str(output / "manifest.json"),
        "width": gw,
        "height": gh,
        "columns": cols,
        "rows": rows,
        "views": [{**v, "path": str(output / v["file"])} for v in views_meta],
        "content_sha256": chash,
        "renderer": gpu,
    }


def movie_encoder():
    bundled = os.environ.get("VENUS_FFMPEG")
    if bundled and os.access(bundled, os.X_OK):
        return bundled
    executable = shutil.which("ffmpeg")
    if executable:
        return executable
    try:
        from imageio_ffmpeg import get_ffmpeg_exe
        return get_ffmpeg_exe()
    except (ImportError, RuntimeError) as err:
        raise Fault("encoder_missing", tr("Video requires FFmpeg or imageio-ffmpeg")) from err


def _playtest_custom(doc, params, *, strict_moves=False):
    actions = params.get("actions", [])
    assertions = params.get("assertions", [])
    has_capture = any(isinstance(a, dict) and a.get("type") == "capture" for a in actions)
    use_headless = bool(params.get("headless", not has_capture))
    width = int(params.get("width", 960))
    height = int(params.get("height", 600))
    opts = {"actions": actions, "assertions": assertions, "width": width, "height": height}
    est_ticks = 300
    for act in actions:
        t = act.get("type")
        if t != "move_to" and ("navigation" in act or "max_replans" in act):
            raise Fault("invalid_params", tr("Navigation only applies to move_to"))
        if t == "move_to":
            if act.get("navigation") == "ground":
                point = act.get("target_xz")
                if ("entity" in act) == ("target_xz" in act) or not (
                        isinstance(act.get("entity"), str) and act["entity"] or
                        isinstance(point, list) and len(point)==2 and
                        all(state.finite_number(n) and abs(n) <= 10000 for n in point)):
                    raise Fault("invalid_params",tr("Provide entity ID or target_xz for ground navigation"))
                for key, limit in (("timeout_s", 300),("tolerance_m",20)):
                    if key in act and not (state.finite_number(act[key]) and 0 < act[key] <= limit):
                        raise Fault("invalid_params",tr("Navigation parameter out of range"),field=key)
            est_ticks += int(round(float(act.get("timeout_s", 12.0)) * 60.0)) + 30
        elif t == "wait":
            est_ticks += int(round(float(act.get("seconds", 1.0)) * 60.0)) + 15
        elif t == "input":
            est_ticks += int(round(float(act.get("duration_s", 0.5)) * 60.0)) + 15
        else:
            est_ticks += 60
    max_frames = min(36000, max(1200, est_ticks + 600))
    output = Path(params.get("output", workspace.ROOT / ".venus" / "playtests" / uuid.uuid4().hex)).expanduser().resolve()
    chash = state.content_hash(doc)
    args = [json.dumps(opts, ensure_ascii=False)]
    if use_headless:
        args.append("--headless")
    with staged_output(output) as stage:
        result, retries = run_native(
            stage,
            doc,
            "--playtest-custom",
            args,
            "VENUS_CUSTOM_PLAYTEST ",
            timeout_s=180,
        )
        if strict_moves or any(a.get("navigation") == "ground" for a in actions):
            moves = [v for v in result.get("action_results",[]) if v.get("type")=="move_to"]
            wanted = [a for a in actions if a.get("type")=="move_to"]
            if len(moves) != len(wanted) or any((strict_moves or a.get("navigation")=="ground") and not v.get("ok")
                                             for a,v in zip(wanted, moves)):
                result.update(ok=False, reason="navigation_failed")
        result.update(
            scene=doc["id"],
            revision=doc["revision"],
            content_sha256=chash,
            runtime_sha256=runtime_hash("playtest_custom"),
            lighting=state.light_settings(doc),
            route="custom",
            retry_count=len(retries),
        )
        files = sorted(p.name for p in stage.glob("*.png"))
        if (stage / "trajectory.json").is_file():
            files.append("trajectory.json")
        result["sha256"] = hash_files(stage, files)
        (stage / "playtest.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    images = {k: str(output / v) for k, v in result.get("photos", {}).items()}
    result["report"] = str(output / "playtest.json")
    result["trajectory"] = str(output / "trajectory.json")
    if images:
        result["images"] = images
        result["preview_png"] = list(images.values())[-1]
    if not result["ok"]:
        failed_assertions = [a for a in result.get("assertions", []) if not a.get("passed")]
        failed_actions = [a for a in result.get("action_results", []) if not a.get("ok") and not a.get("skipped")]
        raise Fault(
            "playtest_failed",
            tr("Custom playtest assertions failed"),
            reason=result.get("reason"),
            report=result["report"],
            failed_assertions=failed_assertions,
            failed_actions=failed_actions,
            gameplay=result.get("gameplay"),
            **({"preview_png": result["preview_png"], "images": images} if images else {}),
        )
    return result


def playtest(params):
    doc = state.load()
    route = params.get("route", "bridge_to_beacon")
    if route == "custom":
        return _playtest_custom(doc, params)
    if doc.get("layout") == "blank":
        raise Fault(
            "route_unavailable",
            tr("Station route. Use custom or playtest.session for blank and sandbox projects."),
            hint=tr("Provide a custom route with actions and assertions or use playtest.session."),
        )
    water = route in ("wade_and_drift", "raft_passage", "sail_passage", "tack_to_berth")
    cargo = route in ("crate_push", "freight_carry", "freight_voyage", "freight_balance", "freight_gust")
    options = {k: v for k, v in params.items() if k not in ("route", "output", "rendering_driver")}
    allowed = {
        "bridge_to_beacon": set(),
        "surface_braking": {"time_s"},
        "freight_gust": {"time_s", "light_crate_id", "heavy_crate_id", "gust_response", "record_movie"},
        "freight_balance": {"time_s", "light_crate_id", "heavy_crate_id", "balance_mode", "record_movie"},
        "freight_voyage": {"time_s", "light_crate_id", "heavy_crate_id", "cargo_mode", "record_movie"},
        "freight_carry": {"time_s", "light_crate_id", "heavy_crate_id", "record_movie"},
        "crate_push": {"time_s", "crate_id", "crate_mass_kg", "record_movie"},
        "wade_and_drift": {"record_movie", "observe_s", "wade_waypoints_xz", "release_from_xz", "release_bearing_deg", "log_yaw_deg", "require_rock_turn"},
        "raft_passage": {"record_movie", "observe_s", "raft_load", "raft_goal", "rider_mass_kg", "stance_across_m", "push_speed_mps"},
        "sail_passage": {"record_movie", "observe_s", "raft_goal", "rider_mass_kg", "stance_across_m", "push_speed_mps", "sail_plan", "sail_hoist", "sail_trim_deg"},
        "tack_to_berth": {"record_movie", "observe_s", "push_speed_mps", "helm_mode", "berth_xz", "headwind_mps", "current_mps", "rudder_commands"},
    }
    invalid = options.keys() - allowed[route]
    if invalid:
        raise Fault("invalid_params", tr("Invalid parameters for route"), route=route, fields=sorted(invalid))
    if route != "tack_to_berth" and options.get("observe_s", 0) > 25:
        raise Fault("invalid_params", tr("Maximum observation time is 25 seconds"), route=route)
    source_hash = state.content_hash(doc)
    if route == "crate_push":
        boxes = {entry["id"]: entry for entry in doc["entities"] if entry["kind"] == "crate"}
        chosen = options.get("crate_id", "cargo.trail_crate" if "cargo.trail_crate" in boxes else next(iter(boxes), ""))
        if chosen not in boxes:
            raise Fault("crate_missing", tr("Route requires cargo. Use add_crate."), id=chosen)
        options["crate_id"] = chosen
        if "crate_mass_kg" in options:
            boxes[chosen].setdefault("physics", {})["mass_kg"] = options["crate_mass_kg"]
    if route in ("freight_carry", "freight_voyage", "freight_balance", "freight_gust"):
        boxes = {e["id"]: e.get("physics", {}).get("mass_kg", state.CRATE_MASS_KG) for e in doc["entities"] if e["kind"] == "crate"}
        for field, default, eligible in (
            ("light_crate_id", "cargo.trail_crate", lambda m: m <= 24),
            ("heavy_crate_id", "cargo.freight_heavy", lambda m: m > 24),
        ):
            choices = [key for key, mass in boxes.items() if eligible(mass)]
            chosen = options.get(field, default if default in choices else next(iter(choices), ""))
            if chosen not in choices:
                raise Fault("crate_mass_mismatch", tr("Provide one portable crate and one heavier than 24 kg"), field=field, id=chosen)
            options[field] = chosen
    if route in ("freight_voyage", "freight_balance", "freight_gust"):
        trial = STEERING[{"freight_gust": "gust_trial", "freight_balance": "balance_trial", "freight_voyage": "freight_trial"}[route]]
        doc.setdefault("environment", {}).update(wind_direction_deg=trial["wind_to_deg"], wind_speed_mps=trial["wind_mps"])
        stream = next(e for e in doc["entities"] if e["id"] == "water.creek")
        stream.setdefault("water", {})["flow_speed_mps"] = trial["current_mps"]
    if route == "tack_to_berth":
        previous_end = 0.0
        for command in options.get("rudder_commands", []):
            start, duration = command["after_push_s"], command["duration_s"]
            if options.get("helm_mode") == "sail_only" or start < previous_end - 1e-9 or duration <= 0 or start + duration > 80:
                raise Fault("invalid_params", tr("Use sail steering. Order commands without overlap within 80 seconds."), route=route)
            previous_end = start + duration
        trial = STEERING["trial"]
        doc.setdefault("environment", {}).update(
            weather=trial["weather"],
            time_of_day_hours=trial["time_of_day_hours"],
            wind_direction_deg=trial["wind_to_deg"],
            wind_speed_mps=options.get("headwind_mps", trial["headwind_mps"]),
        )
        stream = next(e for e in doc["entities"] if e["id"] == "water.creek")
        stream.setdefault("water", {})["flow_speed_mps"] = options.get("current_mps", trial["current_mps"])
    if options.get("raft_goal") == "shore" and options.get("raft_load") == "empty":
        raise Fault("invalid_params", tr("An empty raft drifts freely. Landing needs a passenger."), route=route)
    if "sail_trim_deg" in options and options.get("sail_plan") != "fixed":
        raise Fault("invalid_params", tr("Sail angle requires sail_plan=fixed"), route=route)
    if options.get("sail_plan") == "furled" and options.get("sail_hoist", 0) != 0:
        raise Fault("invalid_params", tr("Lowered sail requires zero deployment"), route=route)
    encoder = movie_encoder() if options.get("record_movie") else None
    output = Path(params.get("output", workspace.ROOT / ".venus" / "playtests" / uuid.uuid4().hex)).expanduser().resolve()
    with staged_output(output) as stage:
        result, retries = run_native(
            stage,
            doc,
            "--playtest-station",
            [route, json.dumps(options, ensure_ascii=False)],
            "VENUS_PLAYTEST ",
            timeout_s=240,
        )
        if result.get("invalid_berth"):
            raise Fault(
                "invalid_berth",
                tr("Use shallow water on the north bank below the creek rock"),
                target_xz_m=result["target_xz_m"],
                water_depth_m=result["water_depth_m"],
            )
        result.update(
            scene=doc["id"],
            revision=doc["revision"],
            content_sha256=state.content_hash(doc),
            runtime_sha256=runtime_hash("playtest_station", route),
            lighting=state.light_settings(doc),
            route=route,
            retry_count=len(retries),
        )
        if route == "tack_to_berth" or cargo:
            result["source_scene_sha256"] = source_hash
        files = sorted(p.name for p in stage.glob("*.png"))
        if water or cargo:
            files.append("trajectory.json")
            if encoder and result["film"]["frames"]:
                film = result["film"]
                proc = subprocess.run(
                    [
                        encoder,
                        "-v",
                        "error",
                        "-framerate",
                        str(film["fps"]),
                        "-i",
                        str(stage / "frames/%05d.png"),
                        "-frames:v",
                        str(film["frames"]),
                        "-c:v",
                        "libx264",
                        "-crf",
                        "18",
                        "-pix_fmt",
                        "yuv420p",
                        "-movflags",
                        "+faststart",
                        str(stage / "bridge.mp4"),
                    ],
                    capture_output=True,
                    text=True,
                )
                if proc.returncode:
                    raise Fault("encoding_failed", tr("Bridge video encoding failed"), detail=proc.stderr[-1400:])
                shutil.rmtree(stage / "frames")
                files.append("bridge.mp4")
        result["sha256"] = hash_files(stage, files)
        (stage / "playtest.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if not result["ok"]:
        raise Fault("playtest_failed", tr("Route failed validation"), reason=result.get("reason"), report=str(output / "playtest.json"))
    result.update(report=str(output / "playtest.json"))
    if water or cargo:
        result.update(trajectory=str(output / "trajectory.json"), images={k: str(output / (k + ".png")) for k in result["photos"]})
        preview = {
            "raft_passage": "waterline",
            "sail_passage": "sail_view",
            "tack_to_berth": "tack_1",
            "crate_push": "deck_release",
            "freight_carry": "loaded_raft",
            "freight_voyage": "past_rock",
            "freight_balance": "departure_waterline",
            "freight_gust": "gust_onset",
        }.get(route, "footstep")
        result["preview_png"] = result["images"].get(preview, result["images"]["final"])
        if "bridge.mp4" in result["sha256"]:
            result["movie"] = str(output / "bridge.mp4")
    elif route == "surface_braking":
        result.update(preview_png=str(output / "stop.png"), images={k: str(output / (k + ".png")) for k in ("release", "stop")})
    else:
        result.update(
            lamp_off_png=str(output / "lamp_off.png"),
            lamp_on_png=str(output / "lamp_on.png"),
            preview_png=str(output / "lamp_on.png"),
            bridge_crossing_png=str(output / "bridge_crossing.png"),
            switch_views={
                camera: {mode: str(output / (prefix + "lamp_" + mode + ".png")) for mode in ("off", "on")}
                for camera, prefix in (
                    ("camera.spawn", "spawn_"),
                    ("camera.bridge", "bridge_"),
                    ("camera.bridge.station", "bridge_station_"),
                    ("camera.tower", ""),
                )
            },
        )
    return result


def _file_version(path):
    info = path.stat()
    return (path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@lru_cache(maxsize=2)
def _frame_manifest(version):
    meta = json.loads(version[0].read_text(encoding="utf-8"))
    if meta.get("format_version") not in (1, 2):
        raise Fault("capture_invalid", tr("Unsupported frame format"))
    if meta["format_version"] == 2 and state.digest(meta["entities"]) != meta["identity_sha256"]:
        raise Fault("capture_invalid", tr("Invalid frame identity table"))
    return meta


@lru_cache(maxsize=2)
def _frame_pixels(version, checksum, expected):
    blob = version[0].read_bytes()
    if hashlib.sha256(blob).hexdigest() != checksum:
        raise ValueError("checksum mismatch")
    if not (0 < expected <= 1920 * 1200 * PIXEL_V2.size):
        raise ValueError("pixel count beyond capture limits")
    decoder = zlib.decompressobj()
    pixels = decoder.decompress(blob, expected + 1)
    if not decoder.eof or decoder.unused_data or len(pixels) != expected:
        raise ValueError("pixel count mismatch")
    return pixels


def pick(params):
    folder = Path(params["frame"]).expanduser().resolve()
    if folder.name == "manifest.json":
        folder = folder.parent
    try:
        meta = _frame_manifest(_file_version(folder / "manifest.json"))
    except (OSError, ValueError) as err:
        raise Fault("frame_missing", tr("Cannot read saved frame"), frame=str(folder)) from err
    except (TypeError, KeyError, AttributeError) as err:
        raise Fault("capture_invalid", tr("Incomplete frame index")) from err
    x, y = params["x"], params["y"]
    try:
        if not (0 <= x < meta["width"] and 0 <= y < meta["height"]):
            raise Fault("pixel_out_of_bounds", tr("Pixel out of range"), x=x, y=y, width=meta["width"], height=meta["height"])
        wide = meta["format_version"] == 2
        pixel = PIXEL_V2 if wide else PIXEL
        source = "pixels.v2.zlib" if wide else "pixels.zlib"
        expected = meta["width"] * meta["height"] * pixel.size
        pixels = _frame_pixels(_file_version(folder / source), meta["sha256"][source], expected)
        code, depth, r, g, b = pixel.unpack_from(pixels, (y * meta["width"] + x) * pixel.size)
        entity = deepcopy(meta["entities"][str(code)]) if code else None
    except (OSError, ValueError, KeyError, TypeError, struct.error, zlib.error) as err:
        raise Fault("capture_invalid", tr("Damaged frame data"), reason=str(err)) from err
    return {
        "frame_id": meta["frame_id"],
        "revision": meta["revision"],
        "camera": meta["camera"]["id"],
        "pixel": [x, y],
        "rgb": "#{:02X}{:02X}{:02X}".format(r, g, b),
        "view_depth_m": (depth if wide else depth / 100) if code else None,
        "entity": entity,
    }
