#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <lz4.h>

static inline uint16_t pack_rgb565(uint8_t r, uint8_t g, uint8_t b) {
    return (uint16_t)(((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3));
}

static inline void unpack_rgb565(uint16_t p, uint8_t *r, uint8_t *g, uint8_t *b) {
    uint8_t r5 = (p >> 11) & 0x1F;
    uint8_t g6 = (p >> 5) & 0x3F;
    uint8_t b5 = p & 0x1F;
    *r = (r5 << 3) | (r5 >> 2);
    *g = (g6 << 2) | (g6 >> 4);
    *b = (b5 << 3) | (b5 >> 2);
}

/* Exact software equivalent of atlas.vert + atlas.frag over lroc-1024.gray */
void render_atlas_sw(int w, int h, const uint8_t *gray,
                     float east_deg, float lat_deg, float zoom,
                     float sun_east_deg, float site_east_deg, float site_lat_deg,
                     uint16_t *out_rgb565) {
    const float deg2rad = 3.14159265358979323846f / 180.0f;
    float cam_lon = east_deg * deg2rad;
    float cam_lat = lat_deg * deg2rad;
    float sun_lon = sun_east_deg * deg2rad;
    float site_lon = site_east_deg * deg2rad;
    float site_lat = site_lat_deg * deg2rad;

    float c_lat = cosf(cam_lat), s_lat = sinf(cam_lat);
    float sx = sinf(sun_lon), sy = 0.0f, sz = cosf(sun_lon);
    float sl = 1.0f / sqrtf(sx*sx + sy*sy + sz*sz);
    sx *= sl; sy *= sl; sz *= sl;

    float site_x = sinf(site_lon) * cosf(site_lat);
    float site_y = sinf(site_lat);
    float site_z = cosf(site_lon) * cosf(site_lat);

    float aspect = (float)w / (float)h;
    float inv_z = 1.0f / zoom;

    for (int py = 0; py < h; ++py) {
        float ny = (1.0f - 2.0f * ((py + 0.5f) / (float)h)) * inv_z;
        for (int px = 0; px < w; ++px) {
            float nx = (2.0f * ((px + 0.5f) / (float)w) - 1.0f) * aspect * inv_z;
            float r2 = nx * nx + ny * ny;
            if (r2 > 1.0f) {
                out_rgb565[py * w + px] = 0;
                continue;
            }
            float pz = sqrtf(1.0f - r2);
            /* Inverse camera rotation: p = (nx, ny, pz) */
            float world_y = c_lat * ny + s_lat * pz;
            float z_rot = -s_lat * ny + c_lat * pz;
            float world_x = nx * cosf(cam_lon) + z_rot * sinf(cam_lon);
            float world_z = -nx * sinf(cam_lon) + z_rot * cosf(cam_lon);

            float lat = asinf(fmaxf(-1.0f, fminf(1.0f, world_y)));
            float lon = atan2f(world_x, world_z);

            float u = lon / (2.0f * 3.14159265358979323846f) + 0.5f;
            float v = 0.5f - lat / 3.14159265358979323846f;
            int tx = ((int)(u * 1024.0f)) & 1023;
            int ty = (int)(v * 511.0f);
            if (ty < 0) ty = 0;
            if (ty > 511) ty = 511;

            float albedo = gray[ty * 1024 + tx] / 255.0f;
            float light = world_x * sx + world_y * sy + world_z * sz;
            if (light < 0.0f) light = 0.0f;
            float val = albedo * (0.12f + 1.38f * sqrtf(light));
            if (val > 1.0f) val = 1.0f;

            float dx = world_x - site_x;
            float dy = world_y - site_y;
            float dz = world_z - site_z;
            float d = sqrtf(dx*dx + dy*dy + dz*dz);
            float dist = fabsf(d - 0.028f);
            float marker = 0.0f;
            if (dist < 0.010f) {
                float t = (dist - 0.005f) / 0.005f;
                if (t < 0.0f) t = 0.0f;
                if (t > 1.0f) t = 1.0f;
                marker = 1.0f - (t * t * (3.0f - 2.0f * t));
            }
            float rf = val * (1.0f - marker) + 1.0f * marker;
            float gf = val * (1.0f - marker) + 0.68f * marker;
            float bf = val * (1.0f - marker) + 0.19f * marker;
            out_rgb565[py * w + px] = pack_rgb565((uint8_t)(rf * 255.0f),
                                                   (uint8_t)(gf * 255.0f),
                                                   (uint8_t)(bf * 255.0f));
        }
    }
}

/* SYNTHETIC ODYSSEY TERRAIN WORKLOAD: heightfield raycast over lroc-1024.gray */
void render_odyssey_synthetic_sw(int w, int h, const uint8_t *gray,
                                 float cam_x, float cam_z, float yaw_deg,
                                 float sun_elev, uint16_t *out_rgb565) {
    float yaw = yaw_deg * (3.14159265358979323846f / 180.0f);
    float cy = cosf(yaw), sy = sinf(yaw);
    int horizon = (int)(h * 0.34f);

    for (int px = 0; px < w; ++px) {
        float sx = ((px + 0.5f) / (float)w - 0.5f) * 1.1f;
        float dir_x = sy + sx * cy;
        float dir_z = cy - sx * sy;
        int prev_y = h;

        for (int py = 0; py < horizon; ++py) {
            out_rgb565[py * w + px] = pack_rgb565(6, 7, 11);
        }

        for (int step = 1; step <= 96; ++step) {
            float dist = 4.0f + step * 1.8f;
            float wx = cam_x + dir_x * dist;
            float wz = cam_z + dir_z * dist;
            int tx = ((int)floorf(wx * 2.0f)) & 1023;
            int tz = ((int)floorf(wz * 2.0f)) & 511;
            uint8_t hval = gray[tz * 1024 + tx];
            float elev = (hval / 255.0f) * 28.0f;
            int screen_y = (int)(horizon + (36.0f - elev) / dist * (h * 1.6f));
            if (screen_y < horizon) screen_y = horizon;
            if (screen_y < prev_y) {
                uint8_t h_right = gray[tz * 1024 + ((tx + 1) & 1023)];
                float slope = (float)((int)h_right - (int)hval) * 0.02f;
                float shade = fmaxf(0.15f, fminf(1.0f, sun_elev * 0.85f + slope));
                float fog = fmaxf(0.25f, 1.0f - step / 115.0f);
                uint8_t lum = (uint8_t)(hval * shade * fog);
                uint16_t col = pack_rgb565(lum, (uint8_t)(lum * 0.96f), (uint8_t)(lum * 0.90f));
                for (int y = screen_y; y < prev_y && y < h; ++y) {
                    out_rgb565[y * w + px] = col;
                }
                prev_y = screen_y;
                if (prev_y <= horizon) break;
            }
        }
        for (int y = horizon; y < prev_y && y < h; ++y) {
            out_rgb565[y * w + px] = pack_rgb565(18, 17, 16);
        }
    }
}

/* 1. RGB565 16-bit RLE: [ctrl_byte][payload].
 * ctrl < 128: literal run of (ctrl + 1) uint16_t pixels.
 * ctrl >= 128: repeat run of (ctrl - 128 + 2) copies of next uint16_t pixel. */
size_t rle16_encode(const uint16_t *in, size_t pixels, uint8_t *out) {
    size_t i = 0, o = 0;
    while (i < pixels) {
        size_t run = 1;
        while (i + run < pixels && run < 129 && in[i + run] == in[i]) {
            ++run;
        }
        if (run >= 2) {
            out[o++] = (uint8_t)(128 + (run - 2));
            out[o++] = (uint8_t)(in[i] & 0xFF);
            out[o++] = (uint8_t)(in[i] >> 8);
            i += run;
        } else {
            size_t lit = 1;
            while (i + lit < pixels && lit < 128) {
                if (i + lit + 1 < pixels && in[i + lit] == in[i + lit + 1]) break;
                ++lit;
            }
            out[o++] = (uint8_t)(lit - 1);
            memcpy(out + o, in + i, lit * 2);
            o += lit * 2;
            i += lit;
        }
    }
    return o;
}

size_t rle16_decode(const uint8_t *in, size_t in_bytes, uint16_t *out, size_t max_pixels) {
    size_t p = 0, o = 0;
    while (p < in_bytes && o < max_pixels) {
        uint8_t ctrl = in[p++];
        if (ctrl >= 128) {
            size_t count = (ctrl - 128) + 2;
            uint16_t val = (uint16_t)in[p] | ((uint16_t)in[p + 1] << 8);
            p += 2;
            for (size_t k = 0; k < count && o < max_pixels; ++k) out[o++] = val;
        } else {
            size_t count = ctrl + 1;
            memcpy(out + o, in + p, count * 2);
            p += count * 2;
            o += count;
        }
    }
    return o;
}

/* 2. Standard byte PackBits */
size_t packbits_encode(const uint8_t *in, size_t len, uint8_t *out) {
    size_t i = 0, o = 0;
    while (i < len) {
        size_t run = 1;
        while (i + run < len && run < 128 && in[i + run] == in[i]) ++run;
        if (run >= 3) {
            out[o++] = (uint8_t)(257 - run);
            out[o++] = in[i];
            i += run;
        } else {
            size_t lit = 0;
            while (i + lit < len && lit < 128) {
                if (i + lit + 2 < len && in[i + lit] == in[i + lit + 1] && in[i + lit] == in[i + lit + 2]) break;
                ++lit;
            }
            if (lit == 0) lit = 1;
            out[o++] = (uint8_t)(lit - 1);
            memcpy(out + o, in + i, lit);
            o += lit;
            i += lit;
        }
    }
    return o;
}

size_t packbits_decode(const uint8_t *in, size_t in_len, uint8_t *out, size_t max_out) {
    size_t p = 0, o = 0;
    while (p < in_len && o < max_out) {
        int8_t n = (int8_t)in[p++];
        if (n >= 0) {
            size_t count = (size_t)n + 1;
            memcpy(out + o, in + p, count);
            p += count;
            o += count;
        } else if (n != -128) {
            size_t count = (size_t)(1 - n);
            uint8_t v = in[p++];
            memset(out + o, v, count);
            o += count;
        }
    }
    return o;
}

/* 3. LZ4 block wrapper */
int lz4_encode_block(const uint8_t *in, int len, uint8_t *out, int max_out) {
    return LZ4_compress_default((const char *)in, (char *)out, len, max_out);
}

int lz4_decode_block(const uint8_t *in, int in_len, uint8_t *out, int orig_len) {
    return LZ4_decompress_safe((const char *)in, (char *)out, in_len, orig_len);
}

/* 4. XOR delta helper */
void xor_buffers(const uint8_t *a, const uint8_t *b, uint8_t *out, size_t len) {
    for (size_t i = 0; i < len; ++i) out[i] = a[i] ^ b[i];
}

/* 5. Dirty-tile encoder (16x16 tiles): [uint16 tile_count] + {uint8 tx, uint8 ty, uint16 payload_len, lz4_bytes...} */
size_t dirty_tiles_encode(int w, int h, const uint16_t *prev, const uint16_t *curr,
                          uint8_t *out, int compress_tiles) {
    int tx_count = (w + 15) / 16;
    int ty_count = (h + 15) / 16;
    size_t o = 2;
    uint16_t dirty = 0;
    uint16_t tile_buf[256];
    uint8_t lz_buf[600];

    for (int ty = 0; ty < ty_count; ++ty) {
        int y0 = ty * 16;
        int th = (y0 + 16 <= h) ? 16 : (h - y0);
        for (int tx = 0; tx < tx_count; ++tx) {
            int x0 = tx * 16;
            int tw = (x0 + 16 <= w) ? 16 : (w - x0);
            int changed = 0;
            for (int r = 0; r < th; ++r) {
                const uint16_t *pr = prev + (y0 + r) * w + x0;
                const uint16_t *cr = curr + (y0 + r) * w + x0;
                if (memcmp(pr, cr, (size_t)tw * 2) != 0) changed = 1;
                memcpy(tile_buf + r * tw, cr, (size_t)tw * 2);
            }
            if (!changed) continue;
            ++dirty;
            int raw_len = tw * th * 2;
            out[o++] = (uint8_t)tx;
            out[o++] = (uint8_t)ty;
            if (compress_tiles) {
                int c_len = LZ4_compress_default((const char *)tile_buf, (char *)lz_buf, raw_len, sizeof(lz_buf));
                if (c_len > 0 && c_len < raw_len) {
                    out[o++] = (uint8_t)(c_len & 0xFF);
                    out[o++] = (uint8_t)((c_len >> 8) | 0x80);
                    memcpy(out + o, lz_buf, (size_t)c_len);
                    o += (size_t)c_len;
                    continue;
                }
            }
            out[o++] = (uint8_t)(raw_len & 0xFF);
            out[o++] = (uint8_t)(raw_len >> 8);
            memcpy(out + o, tile_buf, (size_t)raw_len);
            o += (size_t)raw_len;
        }
    }
    out[0] = (uint8_t)(dirty & 0xFF);
    out[1] = (uint8_t)(dirty >> 8);
    return o;
}

size_t dirty_tiles_decode(int w, int h, const uint8_t *in, uint16_t *fb) {
    uint16_t dirty = (uint16_t)in[0] | ((uint16_t)in[1] << 8);
    size_t p = 2;
    uint16_t tile_buf[256];
    for (uint16_t k = 0; k < dirty; ++k) {
        int tx = in[p++];
        int ty = in[p++];
        uint16_t hdr = (uint16_t)in[p] | ((uint16_t)in[p + 1] << 8);
        p += 2;
        int is_lz4 = (hdr & 0x8000) != 0;
        int plen = hdr & 0x7FFF;
        int x0 = tx * 16, y0 = ty * 16;
        int tw = (x0 + 16 <= w) ? 16 : (w - x0);
        int th = (y0 + 16 <= h) ? 16 : (h - y0);
        if (is_lz4) {
            LZ4_decompress_safe((const char *)(in + p), (char *)tile_buf, plen, tw * th * 2);
        } else {
            memcpy(tile_buf, in + p, (size_t)plen);
        }
        p += (size_t)plen;
        for (int r = 0; r < th; ++r) {
            memcpy(fb + (y0 + r) * w + x0, tile_buf + r * tw, (size_t)tw * 2);
        }
    }
    return p;
}

/* 6. Indexed grayscale (8-bit luminance + 256-entry RGB565 LUT; index 255 reserved for amber marker) */
void indexed_gray_encode(const uint16_t *in, size_t pixels, uint8_t *out) {
    for (size_t i = 0; i < pixels; ++i) {
        uint8_t r, g, b;
        unpack_rgb565(in[i], &r, &g, &b);
        if ((int)r - (int)b > 48 && r > 120) {
            out[i] = 255;
        } else {
            uint8_t y = (uint8_t)((77 * r + 150 * g + 29 * b) >> 8);
            out[i] = (y == 255) ? 254 : y;
        }
    }
}

void indexed_gray_decode(const uint8_t *in, size_t pixels, uint16_t *out) {
    uint16_t amber = pack_rgb565(255, 173, 48);
    for (size_t i = 0; i < pixels; ++i) {
        uint8_t v = in[i];
        out[i] = (v == 255) ? amber : pack_rgb565(v, v, v);
    }
}

/* Visual quality metrics between two RGB565 buffers */
void rgb565_quality(const uint16_t *ref, const uint16_t *test, size_t pixels,
                    double *psnr_out, double *rmse_out, int *max_err_out) {
    double mse = 0.0;
    int max_err = 0;
    for (size_t i = 0; i < pixels; ++i) {
        uint8_t r1, g1, b1, r2, g2, b2;
        unpack_rgb565(ref[i], &r1, &g1, &b1);
        unpack_rgb565(test[i], &r2, &g2, &b2);
        int dr = abs((int)r1 - (int)r2);
        int dg = abs((int)g1 - (int)g2);
        int db = abs((int)b1 - (int)b2);
        if (dr > max_err) max_err = dr;
        if (dg > max_err) max_err = dg;
        if (db > max_err) max_err = db;
        mse += (double)(dr * dr + dg * dg + db * db);
    }
    mse /= (double)(pixels * 3);
    *rmse_out = sqrt(mse);
    *max_err_out = max_err;
    *psnr_out = (mse <= 1e-12) ? 99.99 : (10.0 * log10((255.0 * 255.0) / mse));
}
