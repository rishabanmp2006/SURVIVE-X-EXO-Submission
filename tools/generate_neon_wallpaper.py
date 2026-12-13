#!/usr/bin/env python3
"""Generate precomputed 320x240 Lunar Horizon & Earthrise RGB565 wallpaper for MCU Flash and Python."""
import base64
import math
import zlib
from pathlib import Path
from PIL import Image

W, H = 320, 240


def lerp(a, b, t):
    return a + (b - a) * max(0.0, min(1.0, t))


def lerp_rgb(c1, c2, t):
    return (
        lerp(c1[0], c2[0], t),
        lerp(c1[1], c2[1], t),
        lerp(c1[2], c2[2], t),
    )


def ridge_height(x, anchors):
    for (x0, y0), (x1, y1) in zip(anchors, anchors[1:]):
        if x0 <= x <= x1:
            t = (x - x0) / max(1, x1 - x0)
            return y0 + (y1 - y0) * t
    return anchors[-1][1]


def _fbm(x, y):
    """Lightweight deterministic 2D multi-octave swirl for clouds and continents."""
    v = (
        0.55 * math.sin(x * 0.21 + math.cos(y * 0.17) * 1.3)
        + 0.30 * math.cos(y * 0.31 - x * 0.14 + 0.8)
        + 0.15 * math.sin((x + y) * 0.43)
    )
    return 0.5 + 0.5 * max(-1.0, min(1.0, v))


def build_wallpaper():
    # Approved Lunar Amber & Deep Space palette
    deep_space = (8, 9, 13)         # #08090D
    upper_void = (11, 14, 24)       # subtle orbital twilight
    horizon_glow = (38, 28, 19)     # subtle amber dust near lunar horizon
    amber = (255, 181, 71)          # #FFB547
    gold = (255, 216, 138)          # #FFD88A
    star_white = (245, 242, 234)    # #F5F2EA
    muted_regolith = (124, 114, 102)
    dark_regolith = (24, 21, 18)    # #181512
    panel_regolith = (37, 33, 28)   # #25211C

    far_ridge = [
        (0, 144), (24, 132), (52, 138), (78, 122), (108, 134),
        (138, 128), (168, 140), (200, 132), (232, 142), (268, 126),
        (298, 136), (319, 132),
    ]
    mid_ridge = [
        (0, 162), (32, 150), (66, 160), (96, 144), (130, 158),
        (164, 149), (196, 162), (228, 154), (262, 146), (294, 158), (319, 153),
    ]
    near_ridge = [
        (0, 186), (44, 178), (92, 188), (142, 180), (194, 190),
        (246, 180), (292, 187), (319, 183),
    ]

    craters = [
        (56, 206, 26, 7),
        (158, 218, 34, 9),
        (264, 204, 22, 6),
        (106, 228, 16, 4),
    ]

    stars = {}
    seed = 20261205
    for i in range(68):
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        sx = seed % W
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        sy = 3 + (seed % 126)
        bright = 0.45 + 0.55 * ((i % 5) / 4.0)
        stars[(sx, sy)] = bright

    earth_cx, earth_cy, earth_r = 224, 62, 31
    lx, ly, lz = -0.58, -0.45, 0.68

    bayer = ((0, 2), (3, 1))
    rgb_bytes = bytearray(W * H * 3)
    rgb565_words = []

    for y in range(H):
        if y < 92:
            sky = lerp_rgb(deep_space, upper_void, y / 92.0)
        else:
            sky = lerp_rgb(upper_void, horizon_glow, min(1.0, (y - 92) / 56.0))

        for x in range(W):
            col = sky

            mw = math.exp(-(((y - (110 - x * 0.25)) / 24.0) ** 2))
            if mw > 0.05:
                col = lerp_rgb(col, (22, 24, 34), mw * 0.45)

            dx = (x - earth_cx) / float(earth_r)
            dy = (y - earth_cy) / float(earth_r)
            r2 = dx * dx + dy * dy
            dist_px = math.hypot(x - earth_cx, y - earth_cy)

            if dist_px <= earth_r + 10:
                if r2 <= 1.0:
                    nz = math.sqrt(max(0.0, 1.0 - r2))
                    ndotl = max(0.0, dx * lx + dy * ly + nz * lz)
                    rim = (1.0 - nz) ** 2.6
                    lon = math.atan2(dx, nz)
                    lat = math.asin(max(-1.0, min(1.0, dy)))

                    land_n = _fbm(lon * 5.2 + 1.4, lat * 5.0 - 0.6)
                    cloud_n = _fbm(lon * 8.4 - 2.1 + math.sin(lat * 4.0) * 0.9, lat * 9.5 + 1.1)

                    ocean = (24, 92, 176)
                    deep_ocean = (14, 52, 118)
                    ice_t = max(0.0, min(1.0, (abs(lat) - 0.62) / 0.35))
                    land = lerp_rgb((96, 134, 92), (195, 198, 204), ice_t)
                    surf = lerp_rgb(deep_ocean, ocean, 0.5 + 0.5 * land_n)
                    if land_n > 0.56:
                        surf = lerp_rgb(surf, land, min(1.0, (land_n - 0.56) * 2.8))
                    if cloud_n > 0.54:
                        surf = lerp_rgb(surf, (238, 244, 252), min(0.92, (cloud_n - 0.54) * 2.3))

                    lit = min(1.0, ndotl * 1.25)
                    night_col = (7, 10, 18)
                    col = lerp_rgb(night_col, surf, lit)
                    atmo_col = (102, 184, 255)
                    col = lerp_rgb(col, atmo_col, rim * (0.20 + 0.70 * lit))
                else:
                    halo = max(0.0, 1.0 - (dist_px - earth_r) / 10.0)
                    sun_side = max(0.0, min(1.0, 0.55 - 0.45 * dx - 0.35 * dy))
                    col = lerp_rgb(col, (76, 152, 232), (halo ** 2.2) * 0.42 * sun_side)
            elif (x, y) in stars:
                b = stars[(x, y)]
                scol = star_white if (x + y) % 4 else gold
                col = lerp_rgb(col, scol, b)

            fy = ridge_height(x, far_ridge) + math.sin(x * 0.13) * 1.4
            my = ridge_height(x, mid_ridge) + math.cos(x * 0.09) * 1.8
            ny = ridge_height(x, near_ridge) + math.sin(x * 0.07 + 1.0) * 1.5

            if y >= fy:
                depth = min(1.0, (y - fy) / 28.0)
                col = lerp_rgb((66, 56, 46), panel_regolith, depth)
                if y - fy < 1.3:
                    col = lerp_rgb(col, gold, 0.48)
            if y >= my:
                depth = min(1.0, (y - my) / 34.0)
                col = lerp_rgb((48, 41, 34), dark_regolith, depth)
                if y - my < 1.4:
                    col = lerp_rgb(col, amber, 0.55)
            if y >= ny:
                depth = min(1.0, (y - ny) / 52.0)
                col = lerp_rgb((34, 30, 26), deep_space, depth)
                if y - ny < 1.3:
                    col = lerp_rgb(col, muted_regolith, 0.55)
                for ccx, ccy, crx, cry in craters:
                    cd = ((x - ccx) / float(crx)) ** 2 + ((y - ccy) / float(cry)) ** 2
                    if 0.72 <= cd <= 1.08:
                        if y > ccy:
                            col = lerp_rgb(col, amber, 0.22 * (1.0 - abs(cd - 0.9) * 3.0))
                        else:
                            col = lerp_rgb(col, deep_space, 0.55)
                    elif cd < 0.72:
                        col = lerp_rgb(col, (12, 11, 13), 0.35)

            d = (bayer[y & 1][x & 1] - 1.5) * 1.2
            r = max(0, min(255, int(round(col[0] + d))))
            g = max(0, min(255, int(round(col[1] + d * 0.8))))
            b = max(0, min(255, int(round(col[2] + d))))

            idx = (y * W + x) * 3
            rgb_bytes[idx] = r
            rgb_bytes[idx + 1] = g
            rgb_bytes[idx + 2] = b
            rgb565_words.append(((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3))

    return bytes(rgb_bytes), rgb565_words


def main():
    root = Path(__file__).resolve().parent.parent
    rgb_bytes, rgb565_words = build_wallpaper()

    preview_dir = root / "docs" / "screenshots" / "stage02"
    preview_dir.mkdir(parents=True, exist_ok=True)
    img = Image.frombytes("RGB", (W, H), rgb_bytes)
    img.save(preview_dir / "00_lunar_earthrise_wallpaper.png")

    comp_rgb = base64.b85encode(zlib.compress(rgb_bytes, level=9)).decode("ascii")
    py_lines = [
        '"""Precomputed 320x240 Lunar Horizon & Earthrise wallpaper asset (cached in memory)."""',
        "import base64",
        "import zlib",
        "",
        "WIDTH = 320",
        "HEIGHT = 240",
        "WALLPAPER_WIDTH = WIDTH",
        "WALLPAPER_HEIGHT = HEIGHT",
        f"_COMPRESSED_RGB = {comp_rgb!r}",
        "_RGB_CACHE = None",
        "_ROW_BYTES_CACHE = None",
        "",
        "",
        "def get_rgb_bytes() -> bytes:",
        "    global _RGB_CACHE",
        "    if _RGB_CACHE is None:",
        "        _RGB_CACHE = zlib.decompress(base64.b85decode(_COMPRESSED_RGB))",
        "    return _RGB_CACHE",
        "",
        "",
        "def get_row_slices() -> list[bytes]:",
        "    global _ROW_BYTES_CACHE",
        "    if _ROW_BYTES_CACHE is None:",
        "        raw = get_rgb_bytes()",
        "        stride = WIDTH * 3",
        "        _ROW_BYTES_CACHE = [raw[y * stride:(y + 1) * stride] for y in range(HEIGHT)]",
        "    return _ROW_BYTES_CACHE",
        "",
    ]
    (root / "neon_wallpaper.py").write_text("\n".join(py_lines))

    h_lines = [
        "#pragma once",
        "#include <stdint.h>",
        "",
        "// Precomputed 320x240 Lunar Horizon & Earthrise RGB565 wallpaper stored in MCU Flash (153,600 B).",
        "static const uint16_t neonWallpaper[320 * 240] = {",
    ]
    for i in range(0, len(rgb565_words), 16):
        chunk = ",".join(f"0x{w:04X}" for w in rgb565_words[i:i + 16])
        h_lines.append(f"  {chunk},")
    h_lines.append("};")
    (root / "unoq_sketch" / "neon_wallpaper.h").write_text("\n".join(h_lines) + "\n")

    print(
        f"Generated neon_wallpaper.py ({len(comp_rgb)} b85 chars) and "
        f"unoq_sketch/neon_wallpaper.h ({len(rgb565_words) * 2} bytes RGB565)"
    )


if __name__ == "__main__":
    main()
