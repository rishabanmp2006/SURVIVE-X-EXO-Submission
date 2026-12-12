#!/usr/bin/env python3
"""Phase 1.5A offline framebuffer compression feasibility benchmark.

Reuses the EXO Render Core (exo_render + lroc-1024.gray + atlas.vert/atlas.frag)
when EGL/GLES is available on the host, or falls back to an exact C99 software
equivalent of atlas.vert/atlas.frag for offline desktop evaluation.
Also evaluates a clearly labeled SYNTHETIC ODYSSEY terrain workload.

NOTE: Encode/decode timings are measured on the test host (desktop/CPU) and are
NOT claimed as MCU decoding performance.
"""
from __future__ import annotations

import ctypes as c
import json
import math
import os
from pathlib import Path
import platform
from statistics import mean, median
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from exo_render import Renderer, texture

BENCH_DIR = Path(__file__).resolve().parent
C_SRC = BENCH_DIR / "phase15a_codecs.c"
SO_PATH = Path("/tmp/phase15a_codecs.so")
OUT_JSON = BENCH_DIR / "phase15a_results.json"

RESOLUTIONS = [(120, 90), (160, 120), (200, 150), (240, 180), (320, 240)]
BAUDS = [115200, 921600, 2000000, 4000000]
ARDUINO_RAM_LIMIT = 262144
ARDUINO_FLASH_LIMIT = 786432


def compile_codecs() -> c.CDLL:
    cmd = [
        "cc", "-O3", "-shared", "-fPIC",
        "-I/opt/homebrew/opt/lz4/include",
        "-L/opt/homebrew/opt/lz4/lib",
        str(C_SRC), "-llz4", "-lm", "-o", str(SO_PATH),
    ]
    subprocess.run(cmd, check=True)
    lib = c.CDLL(str(SO_PATH))
    lib.render_atlas_sw.argtypes = [
        c.c_int, c.c_int, c.c_char_p,
        c.c_float, c.c_float, c.c_float, c.c_float, c.c_float, c.c_float,
        c.POINTER(c.c_uint16),
    ]
    lib.render_odyssey_synthetic_sw.argtypes = [
        c.c_int, c.c_int, c.c_char_p,
        c.c_float, c.c_float, c.c_float, c.c_float,
        c.POINTER(c.c_uint16),
    ]
    lib.rle16_encode.argtypes = [c.POINTER(c.c_uint16), c.c_size_t, c.POINTER(c.c_uint8)]
    lib.rle16_encode.restype = c.c_size_t
    lib.rle16_decode.argtypes = [c.POINTER(c.c_uint8), c.c_size_t, c.POINTER(c.c_uint16), c.c_size_t]
    lib.rle16_decode.restype = c.c_size_t
    lib.packbits_encode.argtypes = [c.POINTER(c.c_uint8), c.c_size_t, c.POINTER(c.c_uint8)]
    lib.packbits_encode.restype = c.c_size_t
    lib.packbits_decode.argtypes = [c.POINTER(c.c_uint8), c.c_size_t, c.POINTER(c.c_uint8), c.c_size_t]
    lib.packbits_decode.restype = c.c_size_t
    lib.lz4_encode_block.argtypes = [c.POINTER(c.c_uint8), c.c_int, c.POINTER(c.c_uint8), c.c_int]
    lib.lz4_encode_block.restype = c.c_int
    lib.lz4_decode_block.argtypes = [c.POINTER(c.c_uint8), c.c_int, c.POINTER(c.c_uint8), c.c_int]
    lib.lz4_decode_block.restype = c.c_int
    lib.xor_buffers.argtypes = [c.POINTER(c.c_uint8), c.POINTER(c.c_uint8), c.POINTER(c.c_uint8), c.c_size_t]
    lib.dirty_tiles_encode.argtypes = [c.c_int, c.c_int, c.POINTER(c.c_uint16), c.POINTER(c.c_uint16), c.POINTER(c.c_uint8), c.c_int]
    lib.dirty_tiles_encode.restype = c.c_size_t
    lib.dirty_tiles_decode.argtypes = [c.c_int, c.c_int, c.POINTER(c.c_uint8), c.POINTER(c.c_uint16)]
    lib.dirty_tiles_decode.restype = c.c_size_t
    lib.indexed_gray_encode.argtypes = [c.POINTER(c.c_uint16), c.c_size_t, c.POINTER(c.c_uint8)]
    lib.indexed_gray_decode.argtypes = [c.POINTER(c.c_uint8), c.c_size_t, c.POINTER(c.c_uint16)]
    lib.rgb565_quality.argtypes = [c.POINTER(c.c_uint16), c.POINTER(c.c_uint16), c.c_size_t, c.POINTER(c.c_double), c.POINTER(c.c_double), c.POINTER(c.c_int)]
    return lib


def p95(values):
    s = sorted(values)
    idx = min(len(s) - 1, int(math.ceil(0.95 * len(s))) - 1)
    return s[idx]


def summarize(sizes, enc_ms, dec_ms, psnrs=None, rmses=None, max_errs=None):
    out = {
        "mean_bytes": round(mean(sizes), 1),
        "median_bytes": round(median(sizes), 1),
        "p95_bytes": round(p95(sizes), 1),
        "worst_bytes": max(sizes),
        "host_encode_ms_mean": round(mean(enc_ms), 4),
        "host_decode_ms_mean": round(mean(dec_ms), 4),
    }
    if psnrs:
        out["psnr_db_mean"] = round(mean(psnrs), 2)
        out["rmse_mean"] = round(mean(rmses), 2)
        out["max_channel_err"] = max(max_errs)
    return out


def generate_atlas_frames(lib, gray_bytes, w, h):
    """Generate representative ATLAS workloads using exo_render or exact SW shader."""
    workloads = {
        "stationary": [(15.0, 10.0, 0.9, 35.0) for _ in range(10)],
        "slow_rotation": [(15.0 + i * 2.0, 10.0, 0.9, 35.0) for i in range(12)],
        "rapid_rotation": [(15.0 + i * 15.0, 10.0, 0.9, 35.0) for i in range(12)],
        "zoom": [(15.0, 10.0, 0.8 + i * 0.12, 35.0) for i in range(10)],
        "illumination": [(15.0, 10.0, 0.9, 10.0 + i * 12.0) for i in range(10)],
    }

    gl_lib = os.getenv("EXO_TEST_GL")
    renderer = None
    backend = "sw_exact_atlas_shader"
    try:
        renderer = Renderer(w, h, library=gl_lib)
        backend = "exo_render_egl"
    except Exception:
        renderer = None

    frames_by_workload = {}
    try:
        for name, views in workloads.items():
            frames = []
            for east, lat, zoom, sun in views:
                if renderer is not None:
                    raw, _ = renderer.render(east=east, latitude=lat, zoom=zoom, sun_east=sun, site_east=23.4, site_latitude=0.67)
                    buf = (c.c_uint16 * (w * h)).from_buffer_copy(raw)
                else:
                    buf = (c.c_uint16 * (w * h))()
                    lib.render_atlas_sw(w, h, gray_bytes, east, lat, zoom, sun, 23.4, 0.67, buf)
                frames.append(buf)
            frames_by_workload[name] = frames
    finally:
        if renderer is not None:
            renderer.close()

    # SYNTHETIC ODYSSEY TERRAIN WORKLOAD (explicitly labeled synthetic)
    odyssey_frames = []
    for i in range(12):
        buf = (c.c_uint16 * (w * h))()
        lib.render_odyssey_synthetic_sw(w, h, gray_bytes, 120.0 + i * 3.5, 80.0 + i * 2.0, 15.0 + i * 4.0, 0.95, buf)
        odyssey_frames.append(buf)
    frames_by_workload["synthetic_odyssey_terrain"] = odyssey_frames
    return backend, frames_by_workload


def benchmark_resolution(lib, gray_bytes, w, h):
    pixels = w * h
    raw_bytes = pixels * 2
    backend, workloads = generate_atlas_frames(lib, gray_bytes, w, h)

    enc_buf = (c.c_uint8 * (raw_bytes * 2 + 4096))()
    dec_buf = (c.c_uint16 * pixels)()
    xor_buf = (c.c_uint8 * raw_bytes)()
    gray_idx_buf = (c.c_uint8 * pixels)()

    results = {}
    for wname, frames in workloads.items():
        stats = {
            "raw_rgb565": ([], [], []),
            "rle16": ([], [], []),
            "packbits": ([], [], []),
            "lz4": ([], [], []),
            "xor_lz4": ([], [], []),
            "xor_rle16": ([], [], []),
            "dirty_tiles_raw": ([], [], []),
            "dirty_tiles_lz4": ([], [], []),
            "indexed_gray": ([], [], [], [], [], []),
            "indexed_gray_lz4": ([], [], [], [], [], []),
        }
        prev = None
        for idx, curr in enumerate(frames):
            curr_u8 = c.cast(curr, c.POINTER(c.c_uint8))

            # Uncompressed
            stats["raw_rgb565"][0].append(raw_bytes)
            stats["raw_rgb565"][1].append(0.0)
            stats["raw_rgb565"][2].append(0.0)

            # RGB565 RLE
            t0 = time.perf_counter()
            n_rle = lib.rle16_encode(curr, pixels, enc_buf)
            t1 = time.perf_counter()
            lib.rle16_decode(enc_buf, n_rle, dec_buf, pixels)
            t2 = time.perf_counter()
            stats["rle16"][0].append(n_rle)
            stats["rle16"][1].append((t1 - t0) * 1000)
            stats["rle16"][2].append((t2 - t1) * 1000)

            # PackBits
            t0 = time.perf_counter()
            n_pb = lib.packbits_encode(curr_u8, raw_bytes, enc_buf)
            t1 = time.perf_counter()
            lib.packbits_decode(enc_buf, n_pb, c.cast(dec_buf, c.POINTER(c.c_uint8)), raw_bytes)
            t2 = time.perf_counter()
            stats["packbits"][0].append(n_pb)
            stats["packbits"][1].append((t1 - t0) * 1000)
            stats["packbits"][2].append((t2 - t1) * 1000)

            # LZ4 block
            t0 = time.perf_counter()
            n_lz4 = lib.lz4_encode_block(curr_u8, raw_bytes, enc_buf, raw_bytes * 2)
            t1 = time.perf_counter()
            lib.lz4_decode_block(enc_buf, n_lz4, c.cast(dec_buf, c.POINTER(c.c_uint8)), raw_bytes)
            t2 = time.perf_counter()
            stats["lz4"][0].append(n_lz4)
            stats["lz4"][1].append((t1 - t0) * 1000)
            stats["lz4"][2].append((t2 - t1) * 1000)

            # Delta codecs (frame 0 uses zero baseline)
            base = prev if prev is not None else (c.c_uint16 * pixels)()
            base_u8 = c.cast(base, c.POINTER(c.c_uint8))

            # XOR + LZ4
            t0 = time.perf_counter()
            lib.xor_buffers(base_u8, curr_u8, xor_buf, raw_bytes)
            n_xlz = lib.lz4_encode_block(xor_buf, raw_bytes, enc_buf, raw_bytes * 2)
            t1 = time.perf_counter()
            lib.lz4_decode_block(enc_buf, n_xlz, xor_buf, raw_bytes)
            lib.xor_buffers(base_u8, xor_buf, c.cast(dec_buf, c.POINTER(c.c_uint8)), raw_bytes)
            t2 = time.perf_counter()
            stats["xor_lz4"][0].append(n_xlz)
            stats["xor_lz4"][1].append((t1 - t0) * 1000)
            stats["xor_lz4"][2].append((t2 - t1) * 1000)

            # XOR + RLE16
            t0 = time.perf_counter()
            lib.xor_buffers(base_u8, curr_u8, xor_buf, raw_bytes)
            n_xrle = lib.rle16_encode(c.cast(xor_buf, c.POINTER(c.c_uint16)), pixels, enc_buf)
            t1 = time.perf_counter()
            lib.rle16_decode(enc_buf, n_xrle, c.cast(xor_buf, c.POINTER(c.c_uint16)), pixels)
            lib.xor_buffers(base_u8, xor_buf, c.cast(dec_buf, c.POINTER(c.c_uint8)), raw_bytes)
            t2 = time.perf_counter()
            stats["xor_rle16"][0].append(n_xrle)
            stats["xor_rle16"][1].append((t1 - t0) * 1000)
            stats["xor_rle16"][2].append((t2 - t1) * 1000)

            # Dirty tiles (raw & LZ4)
            c.memmove(dec_buf, base, raw_bytes)
            t0 = time.perf_counter()
            n_dtr = lib.dirty_tiles_encode(w, h, base, curr, enc_buf, 0)
            t1 = time.perf_counter()
            lib.dirty_tiles_decode(w, h, enc_buf, dec_buf)
            t2 = time.perf_counter()
            stats["dirty_tiles_raw"][0].append(n_dtr)
            stats["dirty_tiles_raw"][1].append((t1 - t0) * 1000)
            stats["dirty_tiles_raw"][2].append((t2 - t1) * 1000)

            c.memmove(dec_buf, base, raw_bytes)
            t0 = time.perf_counter()
            n_dtl = lib.dirty_tiles_encode(w, h, base, curr, enc_buf, 1)
            t1 = time.perf_counter()
            lib.dirty_tiles_decode(w, h, enc_buf, dec_buf)
            t2 = time.perf_counter()
            stats["dirty_tiles_lz4"][0].append(n_dtl)
            stats["dirty_tiles_lz4"][1].append((t1 - t0) * 1000)
            stats["dirty_tiles_lz4"][2].append((t2 - t1) * 1000)

            # Indexed grayscale (8-bit + amber escape) and + LZ4
            t0 = time.perf_counter()
            lib.indexed_gray_encode(curr, pixels, gray_idx_buf)
            t1 = time.perf_counter()
            lib.indexed_gray_decode(gray_idx_buf, pixels, dec_buf)
            t2 = time.perf_counter()
            psnr, rmse, merr = c.c_double(), c.c_double(), c.c_int()
            lib.rgb565_quality(curr, dec_buf, pixels, c.byref(psnr), c.byref(rmse), c.byref(merr))
            stats["indexed_gray"][0].append(pixels)
            stats["indexed_gray"][1].append((t1 - t0) * 1000)
            stats["indexed_gray"][2].append((t2 - t1) * 1000)
            stats["indexed_gray"][3].append(psnr.value)
            stats["indexed_gray"][4].append(rmse.value)
            stats["indexed_gray"][5].append(merr.value)

            t0 = time.perf_counter()
            lib.indexed_gray_encode(curr, pixels, gray_idx_buf)
            n_iglz = lib.lz4_encode_block(gray_idx_buf, pixels, enc_buf, raw_bytes)
            t1 = time.perf_counter()
            lib.lz4_decode_block(enc_buf, n_iglz, gray_idx_buf, pixels)
            lib.indexed_gray_decode(gray_idx_buf, pixels, dec_buf)
            t2 = time.perf_counter()
            stats["indexed_gray_lz4"][0].append(n_iglz)
            stats["indexed_gray_lz4"][1].append((t1 - t0) * 1000)
            stats["indexed_gray_lz4"][2].append((t2 - t1) * 1000)
            stats["indexed_gray_lz4"][3].append(psnr.value)
            stats["indexed_gray_lz4"][4].append(rmse.value)
            stats["indexed_gray_lz4"][5].append(merr.value)

            prev = curr

        results[wname] = {
            k: summarize(*v) if len(v) == 3 else summarize(v[0], v[1], v[2], v[3], v[4], v[5])
            for k, v in stats.items()
        }
    return backend, results


def uart_throughput_table():
    # 8N1 = 10 bits/byte. Assume 8% MessagePack/header/CRC/flow-control framing overhead (0.92 efficiency).
    table = {}
    for baud in BAUDS:
        raw_bps = baud / 10.0
        eff_bps = raw_bps * 0.92
        table[str(baud)] = {
            "raw_bytes_per_sec": round(raw_bps, 1),
            "effective_bytes_per_sec_92pct": round(eff_bps, 1),
        }
    return table


def main():
    lib = compile_codecs()
    gray_bytes = texture(ROOT / "data/lunar/lroc-1024.gray")
    report = {
        "host_platform": platform.platform(),
        "note": "Host encode/decode timings are desktop measurements, NOT MCU decoding performance.",
        "arduino_limits": {"ram_bytes": ARDUINO_RAM_LIMIT, "flash_bytes": ARDUINO_FLASH_LIMIT},
        "uart_8n1_model": uart_throughput_table(),
        "resolutions": {},
    }
    for w, h in RESOLUTIONS:
        backend, res = benchmark_resolution(lib, gray_bytes, w, h)
        report["render_backend"] = backend
        report["resolutions"][f"{w}x{h}"] = res

    OUT_JSON.write_text(json.dumps(report, indent=2))
    print(f"Wrote {OUT_JSON} (backend={report['render_backend']})")
    for res_key in ("120x90", "160x120", "240x180", "320x240"):
        r = report["resolutions"][res_key]
        print(f"\n=== {res_key} (raw={r['slow_rotation']['raw_rgb565']['mean_bytes']} B) ===")
        for wname in ("stationary", "slow_rotation", "rapid_rotation", "synthetic_odyssey_terrain"):
            w = r[wname]
            print(
                f"  {wname:26s}: "
                f"rle16={w['rle16']['mean_bytes']:.0f}B, "
                f"lz4={w['lz4']['mean_bytes']:.0f}B, "
                f"xor+lz4={w['xor_lz4']['mean_bytes']:.0f}B, "
                f"tiles+lz4={w['dirty_tiles_lz4']['mean_bytes']:.0f}B, "
                f"gray+lz4={w['indexed_gray_lz4']['mean_bytes']:.0f}B "
                f"(PSNR={w['indexed_gray_lz4']['psnr_db_mean']}dB)"
            )


if __name__ == "__main__":
    main()
