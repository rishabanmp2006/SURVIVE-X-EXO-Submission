"""Phase 2.1 regression tests: system-wide FIFO UI acceleration, strided regions,
>65535 CR2 chunking (320x240 wallpaper), clipping, source preservation, and full-region fallback repaint.
"""
import ctypes as c
from pathlib import Path
import random
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

_SIM21_CPP = r"""
#define EXO_SPI2_SIM 1
#include "__HEADER__"
#include <vector>

static sx2::SpiRegs g_reg;
static sx2::FifoStats g_stats;
static std::vector<uint16_t> g_words;
static std::vector<uint32_t> g_burst_cr2;
static std::vector<const uint16_t*> g_burst_ptrs;
static uint32_t g_now_us = 0;
static uint32_t g_err_after_total_writes = 0xFFFFFFFFu;
static uint32_t g_err_bits = 0;
static uint32_t g_writes = 0;
static uint32_t g_burst_writes = 0;
static const uint16_t *g_last_ptr = nullptr;

static uint32_t sim_micros() {
  if ((g_reg.CR1 & sx2::kCr1Csusp) != 0u) {
    g_reg.CR1 &= ~(sx2::kCr1Cstart | sx2::kCr1Csusp);
    g_reg.SR |= sx2::kSrSusp;
  }
  return g_now_us++;
}

static void sim_tx16(sx2::SpiRegs *r, uint16_t px) {
  if (g_burst_writes == 0) {
    g_burst_cr2.push_back(static_cast<uint32_t>(r->CR2));
  }
  r->TXDR = px;
  g_words.push_back(px);
  ++g_writes;
  ++g_burst_writes;
  if (g_writes >= g_err_after_total_writes) {
    r->SR |= g_err_bits;
  }
  if (r->CR2 > 0 && g_burst_writes >= r->CR2) {
    r->SR |= (sx2::kSrEot | sx2::kSrTxc);
    r->CR1 &= ~sx2::kCr1Cstart;
    g_burst_writes = 0;
  }
}

extern "C" {

void sim21_reset(uint32_t err_after_total, uint32_t err_bits) {
  g_reg = sx2::SpiRegs{};
  g_reg.CR1 = 0x1201u; // SPE | SSI | CSTART (Zephyr SPI_HOLD_ON_CS)
  g_reg.CFG1 = (2u << 28) | 7u;
  g_reg.CFG2 = (1u << 31) | (1u << 26) | (1u << 22);
  g_reg.IER = 0u;
  g_reg.SR = (1u << 12) | (1u << 1); // TXC | TXP
  g_stats = sx2::FifoStats{};
  g_words.clear();
  g_burst_cr2.clear();
  g_burst_ptrs.clear();
  g_now_us = 0;
  g_err_after_total_writes = err_after_total;
  g_err_bits = err_bits;
  g_writes = 0;
  g_burst_writes = 0;
  g_last_ptr = nullptr;
}

int sim21_run_region(const uint16_t *pixels, uint32_t stride, uint32_t width, uint32_t rows,
                     uint16_t *scratch, uint32_t scratch_px, int ready) {
  return sx2::writeRegion16Impl(&g_reg, pixels, stride, width, rows,
                                scratch, scratch_px, ready != 0, g_stats,
                                sim_tx16, sim_micros) ? 1 : 0;
}

int sim21_run_contig_custom_max(const uint16_t *pixels, uint32_t total_px, uint32_t max_burst) {
  return sx2::writeContiguous16Impl(&g_reg, pixels, total_px, true, g_stats,
                                    sim_tx16, sim_micros, max_burst) ? 1 : 0;
}

uint32_t sim21_stat(int idx) {
  switch (idx) {
    case 0: return g_stats.bursts;
    case 1: return g_stats.pixels;
    case 2: return g_stats.fallbacks;
    case 3: return g_stats.failNotReady;
    case 4: return g_stats.failPeriphErr;
    case 5: return static_cast<uint32_t>(g_burst_cr2.size());
    case 6: return static_cast<uint32_t>(g_words.size());
    case 7: return g_reg.CR1;
    case 8: return g_reg.CFG1;
    case 9: return g_reg.CFG2;
    case 10: return g_reg.IER;
    default: return 0u;
  }
}

uint32_t sim21_burst_size(uint32_t idx) {
  return (idx < g_burst_cr2.size()) ? g_burst_cr2[idx] : 0u;
}

void sim21_copy_wire(uint8_t *out, uint32_t max_words) {
  uint32_t n = static_cast<uint32_t>(g_words.size());
  if (n > max_words) n = max_words;
  for (uint32_t i = 0; i < n; ++i) {
    out[2 * i] = static_cast<uint8_t>(g_words[i] >> 8);
    out[2 * i + 1] = static_cast<uint8_t>(g_words[i] & 0xFFu);
  }
}

}
"""


class Phase21UiFifoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        src = Path(cls.tmp.name) / "fifo21_sim.cpp"
        so = Path(cls.tmp.name) / "fifo21_sim.so"
        src.write_text(_SIM21_CPP.replace("__HEADER__", str(ROOT / "unoq_sketch" / "exo_spi2_fifo.h")))
        subprocess.run(
            ["c++", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC", str(src), "-o", str(so)],
            check=True,
        )
        cls.sim = c.CDLL(str(so))
        cls.sim.sim21_reset.argtypes = [c.c_uint32, c.c_uint32]
        cls.sim.sim21_run_region.argtypes = [
            c.POINTER(c.c_uint16), c.c_uint32, c.c_uint32, c.c_uint32,
            c.POINTER(c.c_uint16), c.c_uint32, c.c_int,
        ]
        cls.sim.sim21_run_region.restype = c.c_int
        cls.sim.sim21_run_contig_custom_max.argtypes = [c.POINTER(c.c_uint16), c.c_uint32, c.c_uint32]
        cls.sim.sim21_run_contig_custom_max.restype = c.c_int
        cls.sim.sim21_stat.argtypes = [c.c_int]
        cls.sim.sim21_stat.restype = c.c_uint32
        cls.sim.sim21_burst_size.argtypes = [c.c_uint32]
        cls.sim.sim21_burst_size.restype = c.c_uint32
        cls.sim.sim21_copy_wire.argtypes = [c.c_char_p, c.c_uint32]

    def setUp(self):
        self.sim.sim21_reset(0xFFFFFFFF, 0)

    def test_contiguous_320x240_wallpaper_splits_above_65535_and_preserves_source(self):
        rng = random.Random(21)
        px = [rng.randrange(0, 65536) for _ in range(320 * 240)]
        src = (c.c_uint16 * len(px))(*px)
        snapshot = bytes(src)

        # Pass NULL scratch to verify zero-copy path is taken whenever stride == width
        ok = self.sim.sim21_run_region(src, 320, 320, 240, None, 0, 1)
        self.assertEqual(ok, 1)
        self.assertEqual(bytes(src), snapshot)  # Source buffer preserved byte-for-byte

        self.assertEqual(self.sim.sim21_stat(0), 2)          # 2 bursts
        self.assertEqual(self.sim.sim21_stat(1), 320 * 240)  # 76,800 pixels
        self.assertEqual(self.sim.sim21_stat(2), 0)          # 0 fallbacks
        self.assertEqual(self.sim.sim21_burst_size(0), 65280)
        self.assertEqual(self.sim.sim21_burst_size(1), 11520)

        wire = c.create_string_buffer(len(px) * 2)
        self.sim.sim21_copy_wire(wire, len(px))
        expected = struct.pack(f">{len(px)}H", *px)
        self.assertEqual(wire.raw, expected)

        # Boundary: 65535 fits in 1 burst; 65536 splits cleanly into 2 bursts
        self.sim.sim21_reset(0xFFFFFFFF, 0)
        buf65k = (c.c_uint16 * 65536)(*[0x1234] * 65536)
        self.assertEqual(self.sim.sim21_run_contig_custom_max(buf65k, 65535, 65535), 1)
        self.assertEqual(self.sim.sim21_stat(0), 1)
        self.assertEqual(self.sim.sim21_burst_size(0), 65535)

        self.sim.sim21_reset(0xFFFFFFFF, 0)
        self.assertEqual(self.sim.sim21_run_contig_custom_max(buf65k, 65536, 65535), 1)
        self.assertEqual(self.sim.sim21_stat(0), 2)
        self.assertEqual(self.sim.sim21_burst_size(0), 65535)
        self.assertEqual(self.sim.sim21_burst_size(1), 1)

    def test_strided_69x69_dial_and_partial_band_use_bounded_scratch_without_mutating_source(self):
        # 81x81 dial buffer with clipped inner 69x69 region at (6, 6), stride = 81
        dial = [((y * 81 + x) * 257) & 0xFFFF for y in range(81) for x in range(81)]
        src = (c.c_uint16 * len(dial))(*dial)
        snapshot = bytes(src)
        scratch = (c.c_uint16 * 2560)()

        sub_ptr = c.cast(c.addressof(src) + (6 * 81 + 6) * 2, c.POINTER(c.c_uint16))
        ok = self.sim.sim21_run_region(sub_ptr, 81, 69, 69, scratch, 2560, 1)
        self.assertEqual(ok, 1)
        self.assertEqual(bytes(src), snapshot)
        self.assertEqual(self.sim.sim21_stat(0), 2)         # 37*69 + 32*69
        self.assertEqual(self.sim.sim21_stat(1), 69 * 69)
        self.assertEqual(self.sim.sim21_burst_size(0), 37 * 69)
        self.assertEqual(self.sim.sim21_burst_size(1), 32 * 69)

        wire = c.create_string_buffer(69 * 69 * 2)
        self.sim.sim21_copy_wire(wire, 69 * 69)
        expected_px = [dial[(6 + r) * 81 + (6 + k)] for r in range(69) for k in range(69)]
        self.assertEqual(wire.raw, struct.pack(f">{len(expected_px)}H", *expected_px))

        # Clipped DELTA band: width=120 at x=40 inside 320x16 band
        self.sim.sim21_reset(0xFFFFFFFF, 0)
        band = [((y << 9) | x) & 0xFFFF for y in range(16) for x in range(320)]
        band_buf = (c.c_uint16 * len(band))(*band)
        band_snap = bytes(band_buf)
        band_sub = c.cast(c.addressof(band_buf) + 40 * 2, c.POINTER(c.c_uint16))
        self.assertEqual(self.sim.sim21_run_region(band_sub, 320, 120, 16, scratch, 2560, 1), 1)
        self.assertEqual(bytes(band_buf), band_snap)
        self.assertEqual(self.sim.sim21_stat(0), 1)  # Fits in 1 burst (1920 <= 2560)
        self.assertEqual(self.sim.sim21_stat(1), 120 * 16)
        wire2 = c.create_string_buffer(120 * 16 * 2)
        self.sim.sim21_copy_wire(wire2, 120 * 16)
        exp2 = [band[r * 320 + 40 + k] for r in range(16) for k in range(120)]
        self.assertEqual(wire2.raw, struct.pack(f">{len(exp2)}H", *exp2))

    def test_row_wise_accelerated_path_when_width_exceeds_scratch(self):
        rect = [((r * 120 + k) * 37) & 0xFFFF for r in range(4) for k in range(120)]
        src = (c.c_uint16 * len(rect))(*rect)
        tiny_scratch = (c.c_uint16 * 64)()  # Smaller than width=100
        ok = self.sim.sim21_run_region(src, 120, 100, 4, tiny_scratch, 64, 1)
        self.assertEqual(ok, 1)
        self.assertEqual(self.sim.sim21_stat(0), 4)    # 4 row bursts
        self.assertEqual(self.sim.sim21_stat(1), 400)
        wire = c.create_string_buffer(400 * 2)
        self.sim.sim21_copy_wire(wire, 400)
        exp = [rect[r * 120 + k] for r in range(4) for k in range(100)]
        self.assertEqual(wire.raw, struct.pack(f">{len(exp)}H", *exp))

    def test_invalid_stride_zero_dims_and_mid_region_failure_restore(self):
        buf = (c.c_uint16 * 32)(*range(32))
        self.assertEqual(self.sim.sim21_run_region(buf, 8, 10, 2, None, 0, 1), 0)  # stride < width
        self.assertEqual(self.sim.sim21_stat(3), 1)
        self.assertEqual(self.sim.sim21_run_region(buf, 8, 0, 2, None, 0, 1), 0)   # width == 0
        self.assertEqual(self.sim.sim21_stat(3), 2)

        # Mid-region failure on chunk 2 of 320x240 restores SPI2 state & reports failure
        self.sim.sim21_reset(66000, 1 << 9)  # MODF inside 2nd burst
        big = (c.c_uint16 * (320 * 240))(*([0x55AA] * (320 * 240)))
        self.assertEqual(self.sim.sim21_run_region(big, 320, 320, 240, None, 0, 1), 0)
        self.assertEqual(self.sim.sim21_stat(0), 1)       # chunk 1 succeeded
        self.assertEqual(self.sim.sim21_stat(2), 1)       # 1 fallback recorded
        self.assertEqual(self.sim.sim21_stat(4), 1)       # failPeriphErr
        self.assertEqual(self.sim.sim21_stat(7), 0x1001)  # SPE=1, CSTART=0 restored
        self.assertEqual(self.sim.sim21_stat(8), (2 << 28) | 7)

    def test_sketch_transfer_region_has_bounds_window_reset_and_ui_telemetry(self):
        sketch = (ROOT / "unoq_sketch" / "unoq_sketch.ino").read_text()
        fn_start = sketch.index("void transferRegion(")
        fn_end = sketch.index("void animateDial(")
        body = sketch[fn_start:fn_end]
        self.assertIn("x + width > 320 || y + rows > 240", body)
        self.assertIn("sx2::writeRegion16(", body)
        # Fallback resets CS and exact address window before legacy repaint
        self.assertGreater(body.count("tft.setAddrWindow(x, y, width, rows);"), 1)
        self.assertIn("tft.endWrite();\n    tft.startWrite();\n    tft.setAddrWindow(x, y, width, rows);", body)
        self.assertIn("transferPixelRows(SPI, pixels, stride, width, rows, wire);", body)

        self.assertIn("uiFullLastUs", sketch)
        self.assertIn("uiPartLastUs", sketch)
        self.assertIn("uiBootLastUs", sketch)
        self.assertIn('Bridge.provide_safe("sx_ui_telemetry", onUiTelemetry);', sketch)


if __name__ == "__main__":
    unittest.main()
