"""Phase 2.0 regression tests: hardware FIFO 16-bit SPI2 helper, RGB565 wire order,
state preservation/restoration, 20 MHz MBR clamping, error/timeout recovery, and fallback retention.
"""
import ctypes as c
from pathlib import Path
import random
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

_SIM_CPP = r"""
#define EXO_SPI2_SIM 1
#include "__HEADER__"
#include <vector>

static sx2::SpiRegs g_reg;
static sx2::FifoStats g_stats;
static std::vector<uint16_t> g_words;
static std::vector<uint32_t> g_live_cfg1;
static std::vector<uint32_t> g_live_cfg2;
static std::vector<uint32_t> g_live_cr1;
static std::vector<uint32_t> g_live_cr2;
static std::vector<uint32_t> g_live_ier;
static uint32_t g_now_us = 0;
static uint32_t g_step_us = 1;
static uint32_t g_stall_after_writes = 0xFFFFFFFFu;
static uint32_t g_err_after_writes = 0xFFFFFFFFu;
static uint32_t g_err_bits = 0;
static int g_hold_eot = 0;
static int g_stick_cstart = 0;
static uint32_t g_writes = 0;

static uint32_t sim_micros() {
  if (!g_stick_cstart && (g_reg.CR1 & sx2::kCr1Csusp) != 0u) {
    g_reg.CR1 &= ~(sx2::kCr1Cstart | sx2::kCr1Csusp);
    g_reg.SR |= sx2::kSrSusp;
  }
  uint32_t t = g_now_us;
  g_now_us += g_step_us;
  return t;
}

static void sim_tx16(sx2::SpiRegs *r, uint16_t px) {
  if (g_writes == 0) {
    g_live_cfg1.push_back(static_cast<uint32_t>(r->CFG1));
    g_live_cfg2.push_back(static_cast<uint32_t>(r->CFG2));
    g_live_cr1.push_back(static_cast<uint32_t>(r->CR1));
    g_live_cr2.push_back(static_cast<uint32_t>(r->CR2));
    g_live_ier.push_back(static_cast<uint32_t>(r->IER));
  }
  r->TXDR = px;
  g_words.push_back(px);
  ++g_writes;
  if (g_writes >= g_err_after_writes) {
    r->SR |= g_err_bits;
  }
  if (g_writes >= g_stall_after_writes) {
    r->SR &= ~sx2::kSrTxp;
  }
  if (r->CR2 > 0 && g_writes >= r->CR2 && !g_hold_eot) {
    r->SR |= (sx2::kSrEot | sx2::kSrTxc);
    r->CR1 &= ~sx2::kCr1Cstart;
  }
}

extern "C" {

void sim_reset(uint32_t cr1, uint32_t cfg1, uint32_t cfg2, uint32_t ier, uint32_t sr) {
  g_reg = sx2::SpiRegs{};
  g_reg.CR1 = cr1;
  g_reg.CFG1 = cfg1;
  g_reg.CFG2 = cfg2;
  g_reg.IER = ier;
  g_reg.SR = sr;
  g_stats = sx2::FifoStats{};
  g_words.clear();
  g_live_cfg1.clear();
  g_live_cfg2.clear();
  g_live_cr1.clear();
  g_live_cr2.clear();
  g_live_ier.clear();
  g_now_us = 0;
  g_step_us = 1;
  g_stall_after_writes = 0xFFFFFFFFu;
  g_err_after_writes = 0xFFFFFFFFu;
  g_err_bits = 0;
  g_hold_eot = 0;
  g_stick_cstart = 0;
  g_writes = 0;
}

void sim_set_cr2(uint32_t cr2) {
  g_reg.CR2 = cr2;
}

void sim_set_stick_cstart(int stick) {
  g_stick_cstart = stick;
}

void sim_set_faults(uint32_t step_us, uint32_t stall_after, uint32_t err_after, uint32_t err_bits, int hold_eot) {
  g_step_us = step_us;
  g_stall_after_writes = stall_after;
  g_err_after_writes = err_after;
  g_err_bits = err_bits;
  g_hold_eot = hold_eot;
}

int sim_run(const uint16_t *pixels, uint32_t px_count, int driver_ready) {
  return sx2::writePixels16Impl(&g_reg, pixels, px_count, driver_ready != 0, g_stats, sim_tx16, sim_micros) ? 1 : 0;
}

uint32_t sim_reg(int idx) {
  switch (idx) {
    case 0: return g_reg.CR1;
    case 1: return g_reg.CR2;
    case 2: return g_reg.CFG1;
    case 3: return g_reg.CFG2;
    case 4: return g_reg.IER;
    case 5: return g_reg.SR;
    case 6: return g_stats.bursts;
    case 7: return g_stats.pixels;
    case 8: return g_stats.fallbacks;
    case 9: return g_stats.lastFailStage;
    case 10: return g_live_cfg1.empty() ? 0u : g_live_cfg1[0];
    case 11: return g_live_cfg2.empty() ? 0u : g_live_cfg2[0];
    case 12: return g_live_cr1.empty() ? 0u : g_live_cr1[0];
    case 13: return g_live_cr2.empty() ? 0u : g_live_cr2[0];
    case 14: return g_live_ier.empty() ? 0u : g_live_ier[0];
    case 15: return static_cast<uint32_t>(g_words.size());
    case 16: return g_stats.failNotReady;
    case 17: return g_stats.failIrqConflict;
    case 18: return g_stats.failIdleTimeout;
    case 19: return g_stats.failInvalidCfg;
    case 20: return g_stats.failFifoStall;
    case 21: return g_stats.failPeriphErr;
    case 22: return g_stats.failEotTimeout;
    case 23: return g_stats.failRestore;
    case 24: return g_stats.firstFailReason;
    case 25: return g_stats.firstFailRegs.cr1;
    case 26: return g_stats.firstFailRegs.cr2;
    case 27: return g_stats.firstFailRegs.cfg1;
    case 28: return g_stats.firstFailRegs.cfg2;
    case 29: return g_stats.firstFailRegs.sr;
    case 30: return g_stats.firstFailRegs.ier;
    default: return 0u;
  }
}

void sim_copy_wire(uint8_t *out, uint32_t max_words) {
  uint32_t n = static_cast<uint32_t>(g_words.size());
  if (n > max_words) n = max_words;
  for (uint32_t i = 0; i < n; ++i) {
    out[2 * i] = static_cast<uint8_t>(g_words[i] >> 8);
    out[2 * i + 1] = static_cast<uint8_t>(g_words[i] & 0xFFu);
  }
}

}
"""


class Phase20Spi2FifoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        src = Path(cls.tmp.name) / "fifo_sim.cpp"
        so = Path(cls.tmp.name) / "fifo_sim.so"
        src.write_text(_SIM_CPP.replace("__HEADER__", str(ROOT / "unoq_sketch" / "exo_spi2_fifo.h")))
        subprocess.run(
            ["c++", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC", str(src), "-o", str(so)],
            check=True,
        )
        cls.sim = c.CDLL(str(so))
        cls.sim.sim_reset.argtypes = [c.c_uint32] * 5
        cls.sim.sim_set_cr2.argtypes = [c.c_uint32]
        cls.sim.sim_set_stick_cstart.argtypes = [c.c_int]
        cls.sim.sim_set_faults.argtypes = [c.c_uint32, c.c_uint32, c.c_uint32, c.c_uint32, c.c_int]
        cls.sim.sim_run.argtypes = [c.POINTER(c.c_uint16), c.c_uint32, c.c_int]
        cls.sim.sim_run.restype = c.c_int
        cls.sim.sim_reg.argtypes = [c.c_int]
        cls.sim.sim_reg.restype = c.c_uint32
        cls.sim.sim_copy_wire.argtypes = [c.c_char_p, c.c_uint32]

    def setUp(self):
        # Typical Zephyr idle state after tft.setAddrWindow() with SPI_HOLD_ON_CS
        self.cr1 = 0x1001  # SPE | SSI
        self.cfg1 = (2 << 28) | 7  # MBR=/8 (20 MHz), DSIZE=8-bit, FTHLV=1
        self.cfg2 = (1 << 31) | (1 << 26) | (1 << 22)  # AFCNTR | SSM | MASTER, FULL_DUPLEX, MSB
        self.ier = 0
        self.sr = (1 << 12) | (1 << 1)  # TXC | TXP
        self.sim.sim_reset(self.cr1, self.cfg1, self.cfg2, self.ier, self.sr)

    def test_16bit_rgb565_wire_order_matches_bswap16_exactly(self):
        rng = random.Random(20)
        pixels = [0xF800, 0x07E0, 0x001F, 0x0000, 0xFFFF, 0x1234, 0xABCD, 0x0421]
        pixels.extend(rng.randrange(0, 65536) for _ in range(5120 - len(pixels)))
        arr = (c.c_uint16 * len(pixels))(*pixels)
        ok = self.sim.sim_run(arr, len(pixels), 1)
        self.assertEqual(ok, 1)

        wire = c.create_string_buffer(len(pixels) * 2)
        self.sim.sim_copy_wire(wire, len(pixels))
        expected = b"".join(struct.pack(">H", p) for p in pixels)
        self.assertEqual(wire.raw, expected)

        # Verify live configuration used during transfer
        live_cfg1 = self.sim.sim_reg(10)
        live_cfg2 = self.sim.sim_reg(11)
        live_cr1 = self.sim.sim_reg(12)
        live_cr2 = self.sim.sim_reg(13)
        live_ier = self.sim.sim_reg(14)
        self.assertEqual((live_cfg1 >> 28) & 7, 2)  # 20 MHz preserved
        self.assertEqual(live_cfg1 & 0x1F, 15)      # 16-bit frames
        self.assertEqual((live_cfg1 >> 5) & 0xF, 3) # FTHLV = 4 data items
        self.assertEqual((live_cfg2 >> 17) & 3, 1)  # SIMPLEX_TX
        self.assertEqual(live_cr1 & 0x201, 0x201)   # SPE | CSTART
        self.assertEqual(live_cr2, 5120)
        self.assertEqual(live_ier, 0)

        # Verify exact Zephyr register restore after burst (safe for Adafruit ops)
        self.assertEqual(self.sim.sim_reg(0), self.cr1)
        self.assertEqual(self.sim.sim_reg(1), 0)
        self.assertEqual(self.sim.sim_reg(2), self.cfg1)
        self.assertEqual(self.sim.sim_reg(3), self.cfg2)
        self.assertEqual(self.sim.sim_reg(4), self.ier)
        self.assertEqual(self.sim.sim_reg(6), 1)
        self.assertEqual(self.sim.sim_reg(7), 5120)
        self.assertEqual(self.sim.sim_reg(8), 0)

    def test_mbr_clamped_to_20mhz_max_and_unaligned_count_uses_th1(self):
        # Even if caller passes MBR=1 (/4 = 40 MHz), FIFO helper clamps to >= /8 (20 MHz)
        fast_cfg1 = (1 << 28) | 7
        self.sim.sim_reset(self.cr1, fast_cfg1, self.cfg2, self.ier, self.sr)
        pixels = (c.c_uint16 * 5)(1, 2, 3, 4, 5)
        ok = self.sim.sim_run(pixels, 5, 1)
        self.assertEqual(ok, 1)
        live_cfg1 = self.sim.sim_reg(10)
        self.assertEqual((live_cfg1 >> 28) & 7, 2)
        self.assertEqual((live_cfg1 >> 5) & 0xF, 0)  # FTHLV = 1 item for non-multiple-of-4
        self.assertEqual(self.sim.sim_reg(2), fast_cfg1)

    def test_zephyr_hold_on_cs_cstart_with_tsize0_and_spe0_idle_succeed(self):
        # Phase 2.0 root cause: after setAddrWindow() with SPI_HOLD_ON_CS and fifo_enabled=0,
        # Zephyr leaves SPE=1, CSTART=1, CR2(TSIZE)=0, SR.TXC=1, IER=0.
        zephyr_cr1 = self.cr1 | (1 << 9)  # SPE | SSI | CSTART
        self.sim.sim_reset(zephyr_cr1, self.cfg1, self.cfg2, 0, self.sr)
        pixels = (c.c_uint16 * 8)(*range(100, 108))
        self.assertEqual(self.sim.sim_run(pixels, 8, 1), 1)
        self.assertEqual(self.sim.sim_reg(6), 1)
        self.assertEqual(self.sim.sim_reg(8), 0)
        self.assertEqual(self.sim.sim_reg(0), self.cr1)  # SPE=1, CSTART=0 restored cleanly
        self.assertEqual(self.sim.sim_reg(2), self.cfg1)
        self.assertEqual(self.sim.sim_reg(3), self.cfg2)

        # When SPE=0, STM32U5 hardware clears TXC=0; TXC must not be required when SPE=0.
        spe0_cr1 = self.cr1 & ~1
        spe0_sr = 1 << 1  # TXP only, TXC=0
        self.sim.sim_reset(spe0_cr1, self.cfg1, self.cfg2, 0, spe0_sr)
        self.assertEqual(self.sim.sim_run(pixels, 8, 1), 1)
        self.assertEqual(self.sim.sim_reg(0), spe0_cr1)
        self.assertEqual(self.sim.sim_reg(8), 0)

    def test_refuses_when_driver_unready_irq_active_or_wrong_mode(self):
        pixels = (c.c_uint16 * 4)(1, 2, 3, 4)
        self.assertEqual(self.sim.sim_run(pixels, 4, 0), 0)
        self.assertEqual(self.sim.sim_reg(9), 1)   # kFailNotReady
        self.assertEqual(self.sim.sim_reg(16), 1)  # failNotReady

        # Active Zephyr IER must abort before mutating any register and snapshot pre-mutation regs
        self.sim.sim_reset(self.cr1, self.cfg1, self.cfg2, 1 << 1, self.sr)
        self.assertEqual(self.sim.sim_run(pixels, 4, 1), 0)
        self.assertEqual(self.sim.sim_reg(9), 2)   # kFailIrqConflict
        self.assertEqual(self.sim.sim_reg(17), 1)  # failIrqConflict
        self.assertEqual(self.sim.sim_reg(24), 2)  # firstFailReason
        self.assertEqual(self.sim.sim_reg(25), self.cr1)
        self.assertEqual(self.sim.sim_reg(27), self.cfg1)
        self.assertEqual(self.sim.sim_reg(28), self.cfg2)
        self.assertEqual(self.sim.sim_reg(29), self.sr)
        self.assertEqual(self.sim.sim_reg(30), 1 << 1)

        # Bounded active transfer (CSTART=1 and CR2.TSIZE>0) must still time out cleanly
        self.sim.sim_reset(self.cr1 | (1 << 9), self.cfg1, self.cfg2, 0, self.sr)
        self.sim.sim_set_cr2(16)
        self.sim.sim_set_faults(1000, 0xFFFFFFFF, 0xFFFFFFFF, 0, 0)
        self.assertEqual(self.sim.sim_run(pixels, 4, 1), 0)
        self.assertEqual(self.sim.sim_reg(9), 3)   # kFailIdleTimeout
        self.assertEqual(self.sim.sim_reg(18), 1)  # failIdleTimeout
        self.assertEqual(self.sim.sim_reg(26), 16) # firstFailRegs.cr2 preserved

        # Slave mode or LSB-first must refuse cleanly
        self.sim.sim_reset(self.cr1, self.cfg1, self.cfg2 & ~(1 << 22), 0, self.sr)
        self.assertEqual(self.sim.sim_run(pixels, 4, 1), 0)
        self.assertEqual(self.sim.sim_reg(9), 4)   # kFailInvalidCfg
        self.assertEqual(self.sim.sim_reg(19), 1)  # failInvalidCfg

    def test_error_flag_txp_stall_eot_timeout_and_restore_failure(self):
        pixels = (c.c_uint16 * 16)(*range(16))

        # 1) TXP stall timeout
        self.sim.sim_reset(self.cr1, self.cfg1, self.cfg2, self.ier, self.sr)
        self.sim.sim_set_faults(1000, 4, 0xFFFFFFFF, 0, 0)
        self.assertEqual(self.sim.sim_run(pixels, 16, 1), 0)
        self.assertEqual(self.sim.sim_reg(9), 5)   # kFailFifoStall
        self.assertEqual(self.sim.sim_reg(20), 1)  # failFifoStall
        self.assertEqual(self.sim.sim_reg(2), self.cfg1)

        # 2) SPI error flag mid-burst (e.g. MODF): captured in firstFailRegs BEFORE restore clears IFCR
        self.sim.sim_reset(self.cr1, self.cfg1, self.cfg2, self.ier, self.sr)
        self.sim.sim_set_faults(1, 0xFFFFFFFF, 4, 1 << 9, 0)
        self.assertEqual(self.sim.sim_run(pixels, 16, 1), 0)
        self.assertEqual(self.sim.sim_reg(9), 6)   # kFailPeriphErr
        self.assertEqual(self.sim.sim_reg(21), 1)  # failPeriphErr
        self.assertTrue((self.sim.sim_reg(29) & (1 << 9)) != 0)  # MODF captured in firstFailRegs.sr
        self.assertEqual(self.sim.sim_reg(0), self.cr1)
        self.assertEqual(self.sim.sim_reg(2), self.cfg1)
        self.assertEqual(self.sim.sim_reg(3), self.cfg2)

        # 3) EOT timeout after all pixels fed
        self.sim.sim_reset(self.cr1, self.cfg1, self.cfg2, self.ier, self.sr)
        self.sim.sim_set_faults(2000, 0xFFFFFFFF, 0xFFFFFFFF, 0, 1)
        self.assertEqual(self.sim.sim_run(pixels, 16, 1), 0)
        self.assertEqual(self.sim.sim_reg(9), 7)   # kFailEotTimeout
        self.assertEqual(self.sim.sim_reg(22), 1)  # failEotTimeout
        self.assertEqual(self.sim.sim_reg(2), self.cfg1)
        self.assertEqual(self.sim.sim_reg(8), 1)

        # 4) Restore suspend timeout after EOT (stuck CSTART during restoreState)
        self.sim.sim_reset(self.cr1, self.cfg1, self.cfg2, self.ier, self.sr)
        self.sim.sim_set_faults(200, 0xFFFFFFFF, 0xFFFFFFFF, 0, 1)
        self.sim.sim_set_stick_cstart(1)
        self.assertEqual(self.sim.sim_run(pixels, 16, 1), 0)
        self.assertEqual(self.sim.sim_reg(9), 8)   # kFailRestore
        self.assertEqual(self.sim.sim_reg(22), 1)  # primary failEotTimeout still counted
        self.assertEqual(self.sim.sim_reg(23), 1)  # failRestore counted
        self.assertEqual(self.sim.sim_reg(8), 1)   # single fallback counted for the failed call

    def test_sketch_retains_selectable_phase18_fallback_and_full_repaint(self):
        sketch = (ROOT / "unoq_sketch" / "unoq_sketch.ino").read_text()
        self.assertIn('#include "exo_spi2_fifo.h"', sketch)
        self.assertIn("#if EXO_SPI2_FIFO", sketch)
        self.assertIn("__builtin_bswap16", sketch)
        self.assertIn("needFallbackRepaint", sketch)
        self.assertIn("paintAtlasFallback(", sketch)
        self.assertIn("tft.setAddrWindow(0, 26, 320, 159);", sketch)
        self.assertIn('\\"fifo_err\\"', sketch)
        self.assertIn('\\"fifo_fail\\"', sketch)
        self.assertIn('\\"spi2_fifo_bursts\\"', sketch)


if __name__ == "__main__":
    unittest.main()
