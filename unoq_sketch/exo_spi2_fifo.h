#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#ifndef EXO_SPI2_FIFO
#define EXO_SPI2_FIFO 1
#endif

#if !defined(EXO_SPI2_SIM) && defined(ARDUINO_ARCH_ZEPHYR)
#include <Arduino.h>
#include <stm32u5xx_ll_spi.h>
#include <zephyr/device.h>
#endif

namespace sx2 {

enum FailReason : uint8_t {
  kFailNone = 0,
  kFailNotReady = 1,
  kFailIrqConflict = 2,
  kFailIdleTimeout = 3,
  kFailInvalidCfg = 4,
  kFailFifoStall = 5,
  kFailPeriphErr = 6,
  kFailEotTimeout = 7,
  kFailRestore = 8,
};

struct RegSnapshot {
  uint32_t cr1 = 0;
  uint32_t cr2 = 0;
  uint32_t cfg1 = 0;
  uint32_t cfg2 = 0;
  uint32_t sr = 0;
  uint32_t ier = 0;
};

struct FifoStats {
  uint32_t bursts = 0;
  uint32_t pixels = 0;
  uint32_t fallbacks = 0;
  uint32_t lastErrorFlags = 0;
  uint8_t lastFailStage = 0; // FailReason code
  uint32_t failNotReady = 0;
  uint32_t failIrqConflict = 0;
  uint32_t failIdleTimeout = 0;
  uint32_t failInvalidCfg = 0;
  uint32_t failFifoStall = 0;
  uint32_t failPeriphErr = 0;
  uint32_t failEotTimeout = 0;
  uint32_t failRestore = 0;
  bool hasFirstFail = false;
  uint8_t firstFailReason = 0;
  RegSnapshot firstFailRegs{};
};

#if defined(EXO_SPI2_SIM) || !defined(ARDUINO_ARCH_ZEPHYR)
// Minimal STM32U585 register definitions for host C++ verification.
struct SpiRegs {
  volatile uint32_t CR1;
  volatile uint32_t CR2;
  volatile uint32_t CFG1;
  volatile uint32_t CFG2;
  volatile uint32_t IER;
  volatile uint32_t SR;
  volatile uint32_t IFCR;
  uint32_t RESERVED0;
  volatile uint32_t TXDR;
  uint32_t RESERVED1[3];
  volatile uint32_t RXDR;
};

constexpr uint32_t kCr1Spe = (1UL << 0);
constexpr uint32_t kCr1Cstart = (1UL << 9);
constexpr uint32_t kCr1Csusp = (1UL << 10);

constexpr uint32_t kCfg1DsizePos = 0UL;
constexpr uint32_t kCfg1DsizeMsk = (0x1FUL << 0);
constexpr uint32_t kCfg1Dsize16 = (15UL << 0);
constexpr uint32_t kCfg1FthlvMsk = (0xFUL << 5);
constexpr uint32_t kCfg1Fthlv1 = (0UL << 5);
constexpr uint32_t kCfg1Fthlv4 = (3UL << 5);
constexpr uint32_t kCfg1Rxdmaen = (1UL << 14);
constexpr uint32_t kCfg1Txdmaen = (1UL << 15);
constexpr uint32_t kCfg1MbrPos = 28UL;
constexpr uint32_t kCfg1MbrMsk = (0x7UL << 28);

constexpr uint32_t kCfg2CommMsk = (0x3UL << 17);
constexpr uint32_t kCfg2SimplexTx = (1UL << 17);
constexpr uint32_t kCfg2SpMsk = (0x7UL << 19);
constexpr uint32_t kCfg2Master = (1UL << 22);
constexpr uint32_t kCfg2Lsbfrst = (1UL << 23);

constexpr uint32_t kIerActiveMask = (1UL << 0) | (1UL << 1) | (1UL << 2) | (1UL << 3);

constexpr uint32_t kSrTxp = (1UL << 1);
constexpr uint32_t kSrEot = (1UL << 3);
constexpr uint32_t kSrUdr = (1UL << 5);
constexpr uint32_t kSrOvr = (1UL << 6);
constexpr uint32_t kSrCrce = (1UL << 7);
constexpr uint32_t kSrTifre = (1UL << 8);
constexpr uint32_t kSrModf = (1UL << 9);
constexpr uint32_t kSrSusp = (1UL << 11);
constexpr uint32_t kSrTxc = (1UL << 12);

constexpr uint32_t kAllClearFlags =
    (1UL << 3) | (1UL << 4) | (1UL << 5) | (1UL << 6) | (1UL << 7) | (1UL << 8) | (1UL << 9) | (1UL << 11);
#else
using SpiRegs = SPI_TypeDef;

constexpr uint32_t kCr1Spe = SPI_CR1_SPE;
constexpr uint32_t kCr1Cstart = SPI_CR1_CSTART;
constexpr uint32_t kCr1Csusp = SPI_CR1_CSUSP;

constexpr uint32_t kCfg1DsizePos = SPI_CFG1_DSIZE_Pos;
constexpr uint32_t kCfg1DsizeMsk = SPI_CFG1_DSIZE_Msk;
constexpr uint32_t kCfg1Dsize16 = LL_SPI_DATAWIDTH_16BIT;
constexpr uint32_t kCfg1FthlvMsk = SPI_CFG1_FTHLV_Msk;
constexpr uint32_t kCfg1Fthlv1 = LL_SPI_FIFO_TH_01DATA;
constexpr uint32_t kCfg1Fthlv4 = LL_SPI_FIFO_TH_04DATA;
constexpr uint32_t kCfg1Rxdmaen = SPI_CFG1_RXDMAEN;
constexpr uint32_t kCfg1Txdmaen = SPI_CFG1_TXDMAEN;
constexpr uint32_t kCfg1MbrPos = SPI_CFG1_MBR_Pos;
constexpr uint32_t kCfg1MbrMsk = SPI_CFG1_MBR_Msk;

constexpr uint32_t kCfg2CommMsk = SPI_CFG2_COMM_Msk;
constexpr uint32_t kCfg2SimplexTx = LL_SPI_SIMPLEX_TX;
constexpr uint32_t kCfg2SpMsk = SPI_CFG2_SP_Msk;
constexpr uint32_t kCfg2Master = SPI_CFG2_MASTER;
constexpr uint32_t kCfg2Lsbfrst = SPI_CFG2_LSBFRST;

constexpr uint32_t kIerActiveMask = SPI_IER_RXPIE | SPI_IER_TXPIE | SPI_IER_DXPIE | SPI_IER_EOTIE;

constexpr uint32_t kSrTxp = SPI_SR_TXP;
constexpr uint32_t kSrEot = SPI_SR_EOT;
constexpr uint32_t kSrUdr = SPI_SR_UDR;
constexpr uint32_t kSrOvr = SPI_SR_OVR;
constexpr uint32_t kSrCrce = SPI_SR_CRCE;
constexpr uint32_t kSrTifre = SPI_SR_TIFRE;
constexpr uint32_t kSrModf = SPI_SR_MODF;
constexpr uint32_t kSrSusp = SPI_SR_SUSP;
constexpr uint32_t kSrTxc = SPI_SR_TXC;

constexpr uint32_t kAllClearFlags =
    SPI_IFCR_EOTC | SPI_IFCR_TXTFC | SPI_IFCR_UDRC | SPI_IFCR_OVRC |
    SPI_IFCR_CRCEC | SPI_IFCR_TIFREC | SPI_IFCR_MODFC | SPI_IFCR_SUSPC;
#endif

constexpr uint32_t kErrMask = kSrUdr | kSrOvr | kSrCrce | kSrTifre | kSrModf;
constexpr uint32_t kMinMbrDiv8 = 2u; // 160 MHz / 8 = 20 MHz ceiling (never faster)
constexpr uint32_t kIdleTimeoutUs = 2000u;
constexpr uint32_t kCtlTimeoutUs = 500u;
constexpr uint32_t kSuspTimeoutUs = 1000u;
constexpr uint32_t kStallTimeoutUs = 5000u;
constexpr uint32_t kMaxBurstTimeoutUs = 40000u;
constexpr size_t kMaxBurstPixels = 65280u; // 320 * 204 (<= 65535 TSIZE max and /4 aligned for FTHLV=4)

struct StateSnapshot {
  uint32_t cr1;
  uint32_t cr2;
  uint32_t cfg1;
  uint32_t cfg2;
  uint32_t ier;
};

template <typename MicrosFn>
inline bool waitFlagClear(volatile const uint32_t *reg, uint32_t mask, uint32_t timeoutUs, MicrosFn nowUs) {
  uint32_t start = nowUs();
  while ((*reg & mask) != 0u) {
    if (uint32_t(nowUs() - start) > timeoutUs) return false;
  }
  return true;
}

template <typename MicrosFn>
inline bool waitFlagSet(volatile const uint32_t *reg, uint32_t mask, uint32_t timeoutUs, MicrosFn nowUs) {
  uint32_t start = nowUs();
  while ((*reg & mask) != mask) {
    if (uint32_t(nowUs() - start) > timeoutUs) return false;
  }
  return true;
}

inline void countFailReason(FifoStats &stats, uint8_t reason) {
  switch (reason) {
    case kFailNotReady: ++stats.failNotReady; break;
    case kFailIrqConflict: ++stats.failIrqConflict; break;
    case kFailIdleTimeout: ++stats.failIdleTimeout; break;
    case kFailInvalidCfg: ++stats.failInvalidCfg; break;
    case kFailFifoStall: ++stats.failFifoStall; break;
    case kFailPeriphErr: ++stats.failPeriphErr; break;
    case kFailEotTimeout: ++stats.failEotTimeout; break;
    case kFailRestore: ++stats.failRestore; break;
    default: break;
  }
}

template <typename RegT>
inline void recordFailure(const RegT *reg, FifoStats &stats, uint8_t reason) {
  if (!stats.hasFirstFail) {
    stats.hasFirstFail = true;
    stats.firstFailReason = reason;
    if (reg != nullptr) {
      stats.firstFailRegs = RegSnapshot{reg->CR1, reg->CR2, reg->CFG1, reg->CFG2, reg->SR, reg->IER};
    }
  }
  stats.lastFailStage = reason;
  ++stats.fallbacks;
  countFailReason(stats, reason);
}

template <typename RegT, typename MicrosFn>
inline bool suspendIfStarted(RegT *reg, MicrosFn nowUs) {
  if ((reg->CR1 & kCr1Cstart) != 0u) {
    reg->CR1 |= kCr1Csusp;
    uint32_t t0 = nowUs();
    while (((reg->CR1 & kCr1Cstart) != 0u) && ((reg->SR & kSrSusp) == 0u)) {
      if (uint32_t(nowUs() - t0) > kSuspTimeoutUs) {
        reg->IFCR = kAllClearFlags;
        return false;
      }
    }
    reg->IFCR = kAllClearFlags;
  }
  return true;
}

template <typename RegT, typename MicrosFn>
inline bool restoreState(RegT *reg, const StateSnapshot &saved, MicrosFn nowUs) {
  bool ok = suspendIfStarted(reg, nowUs);
  reg->CR1 &= ~kCr1Spe;
  if (!waitFlagClear(&reg->CR1, kCr1Spe, kCtlTimeoutUs, nowUs)) ok = false;
  reg->IER = 0u;
  reg->IFCR = kAllClearFlags;
  reg->CFG1 = saved.cfg1;
  reg->CFG2 = saved.cfg2;
  reg->CR2 = 0u;
  reg->IFCR = kAllClearFlags;
  reg->IER = saved.ier;
  reg->CR1 = saved.cr1 & ~(kCr1Spe | kCr1Cstart | kCr1Csusp);
  if (saved.cr1 & kCr1Spe) {
    reg->CR1 |= kCr1Spe;
    if (!waitFlagSet(&reg->CR1, kCr1Spe, kCtlTimeoutUs, nowUs)) ok = false;
  }
  return ok;
}

template <typename RegT, typename Tx16Fn, typename MicrosFn>
inline bool writePixels16Impl(RegT *reg, const uint16_t *pixels, size_t pxCount,
                              bool driverReady, FifoStats &stats,
                              Tx16Fn writeTx16, MicrosFn nowUs) {
  if (!reg || !driverReady || !pixels || pxCount == 0u || pxCount > 65535u) {
    recordFailure(reg, stats, kFailNotReady);
    return false;
  }

  // Verify Zephyr spi_stm32 driver has no active transfer interrupts pending.
  if ((reg->IER & kIerActiveMask) != 0u) {
    recordFailure(reg, stats, kFailIrqConflict);
    return false;
  }

  // TXC is reset when SPE == 0 and is only meaningful while SPE == 1.
  // With Zephyr SPI_HOLD_ON_CS + fifo_enabled == 0 (CR2.TSIZE == 0), Zephyr leaves
  // SPE == 1 and CSTART == 1 after spi_transceive; wait only for TXC == 1 then suspend.
  if ((reg->CR1 & kCr1Spe) != 0u) {
    if ((reg->CR1 & kCr1Cstart) != 0u) {
      const bool boundedTsize = (reg->CR2 != 0u);
      uint32_t t0 = nowUs();
      while (((reg->SR & kSrTxc) == 0u) ||
             (boundedTsize && ((reg->CR1 & kCr1Cstart) != 0u))) {
        if (uint32_t(nowUs() - t0) > kIdleTimeoutUs) {
          recordFailure(reg, stats, kFailIdleTimeout);
          return false;
        }
      }
    } else if ((reg->SR & kSrTxc) == 0u) {
      if (!waitFlagSet(&reg->SR, kSrTxc, kIdleTimeoutUs, nowUs)) {
        recordFailure(reg, stats, kFailIdleTimeout);
        return false;
      }
    }
  } else if ((reg->CR1 & kCr1Cstart) != 0u) {
    recordFailure(reg, stats, kFailIdleTimeout);
    return false;
  }

  const StateSnapshot saved{reg->CR1, reg->CR2, reg->CFG1, reg->CFG2, reg->IER};

  // Must already be Motorola SPI master MSB-first (as configured by Adafruit/Zephyr).
  if ((saved.cfg2 & kCfg2Master) == 0u || (saved.cfg2 & kCfg2Lsbfrst) != 0u ||
      (saved.cfg2 & kCfg2SpMsk) != 0u) {
    recordFailure(reg, stats, kFailInvalidCfg);
    return false;
  }

  // Clamp SPI2 baud divider >= /8 (never exceed 20 MHz @ 160 MHz APB1).
  uint32_t mbr = (saved.cfg1 & kCfg1MbrMsk) >> kCfg1MbrPos;
  if (mbr < kMinMbrDiv8) mbr = kMinMbrDiv8;
  const uint32_t fthlv = ((pxCount & 3u) == 0u) ? kCfg1Fthlv4 : kCfg1Fthlv1;
  const uint32_t newCfg1 =
      (saved.cfg1 & ~(kCfg1DsizeMsk | kCfg1FthlvMsk | kCfg1Rxdmaen | kCfg1Txdmaen | kCfg1MbrMsk)) |
      (mbr << kCfg1MbrPos) | kCfg1Dsize16 | fthlv;
  const uint32_t newCfg2 = (saved.cfg2 & ~kCfg2CommMsk) | kCfg2SimplexTx;

  reg->IER = 0u;
  if (!suspendIfStarted(reg, nowUs)) {
    recordFailure(reg, stats, kFailIdleTimeout);
    if (!restoreState(reg, saved, nowUs)) {
      countFailReason(stats, kFailRestore);
      stats.lastFailStage = kFailRestore;
    }
    return false;
  }
  reg->CR1 &= ~kCr1Spe;
  if (!waitFlagClear(&reg->CR1, kCr1Spe, kCtlTimeoutUs, nowUs)) {
    recordFailure(reg, stats, kFailIdleTimeout);
    if (!restoreState(reg, saved, nowUs)) {
      countFailReason(stats, kFailRestore);
      stats.lastFailStage = kFailRestore;
    }
    return false;
  }

  reg->IFCR = kAllClearFlags;
  reg->CFG1 = newCfg1;
  reg->CFG2 = newCfg2;
  reg->CR2 = static_cast<uint32_t>(pxCount);

  reg->CR1 |= kCr1Spe;
  if (!waitFlagSet(&reg->CR1, kCr1Spe, kCtlTimeoutUs, nowUs)) {
    recordFailure(reg, stats, kFailInvalidCfg);
    if (!restoreState(reg, saved, nowUs)) {
      countFailReason(stats, kFailRestore);
      stats.lastFailStage = kFailRestore;
    }
    return false;
  }

  const uint32_t startUs = nowUs();
  uint32_t lastProgressUs = startUs;
  const uint32_t burstTimeoutUs = (pxCount * 4u > kMaxBurstTimeoutUs) ? uint32_t(pxCount * 4u) : kMaxBurstTimeoutUs;
  size_t sent = 0u;

  reg->CR1 |= kCr1Cstart;
  while (sent < pxCount) {
    const uint32_t sr = reg->SR;
    if ((sr & kErrMask) != 0u) {
      stats.lastErrorFlags = sr;
      recordFailure(reg, stats, kFailPeriphErr);
      if (!restoreState(reg, saved, nowUs)) {
        countFailReason(stats, kFailRestore);
        stats.lastFailStage = kFailRestore;
      }
      return false;
    }
    if ((sr & kSrTxp) != 0u) {
      lastProgressUs = nowUs();
      if (fthlv == kCfg1Fthlv4 && (pxCount - sent) >= 4u) {
        writeTx16(reg, pixels[sent++]);
        writeTx16(reg, pixels[sent++]);
        writeTx16(reg, pixels[sent++]);
        writeTx16(reg, pixels[sent++]);
      } else {
        writeTx16(reg, pixels[sent++]);
      }
    } else {
      const uint32_t now = nowUs();
      if (uint32_t(now - lastProgressUs) > kStallTimeoutUs ||
          uint32_t(now - startUs) > burstTimeoutUs) {
        stats.lastErrorFlags = sr;
        recordFailure(reg, stats, kFailFifoStall);
        if (!restoreState(reg, saved, nowUs)) {
          countFailReason(stats, kFailRestore);
          stats.lastFailStage = kFailRestore;
        }
        return false;
      }
    }
  }

  while ((reg->SR & (kSrEot | kSrTxc)) != (kSrEot | kSrTxc)) {
    const uint32_t sr = reg->SR;
    if ((sr & kErrMask) != 0u) {
      stats.lastErrorFlags = sr;
      recordFailure(reg, stats, kFailPeriphErr);
      if (!restoreState(reg, saved, nowUs)) {
        countFailReason(stats, kFailRestore);
        stats.lastFailStage = kFailRestore;
      }
      return false;
    }
    if (uint32_t(nowUs() - startUs) > burstTimeoutUs) {
      stats.lastErrorFlags = sr;
      recordFailure(reg, stats, kFailEotTimeout);
      if (!restoreState(reg, saved, nowUs)) {
        countFailReason(stats, kFailRestore);
        stats.lastFailStage = kFailRestore;
      }
      return false;
    }
  }

  if (!restoreState(reg, saved, nowUs)) {
    recordFailure(reg, stats, kFailRestore);
    return false;
  }
  ++stats.bursts;
  stats.pixels += static_cast<uint32_t>(pxCount);
  stats.lastFailStage = 0;
  return true;
}

template <typename RegT, typename Tx16Fn, typename MicrosFn>
inline bool writeContiguous16Impl(RegT *reg, const uint16_t *pixels, size_t totalPx,
                                  bool driverReady, FifoStats &stats,
                                  Tx16Fn writeTx16, MicrosFn nowUs,
                                  size_t maxBurstPx = kMaxBurstPixels) {
  if (!reg || !driverReady || !pixels || totalPx == 0u || maxBurstPx == 0u || maxBurstPx > 65535u) {
    recordFailure(reg, stats, kFailNotReady);
    return false;
  }
  const uint16_t *ptr = pixels;
  size_t remaining = totalPx;
  while (remaining > 0u) {
    const size_t chunk = (remaining > maxBurstPx) ? maxBurstPx : remaining;
    if (!writePixels16Impl(reg, ptr, chunk, driverReady, stats, writeTx16, nowUs)) {
      return false;
    }
    ptr += chunk;
    remaining -= chunk;
  }
  return true;
}

template <typename RegT, typename Tx16Fn, typename MicrosFn>
inline bool writeRegion16Impl(RegT *reg, const uint16_t *pixels, size_t stride,
                              size_t width, size_t rows, uint16_t *scratch,
                              size_t scratchPixels, bool driverReady, FifoStats &stats,
                              Tx16Fn writeTx16, MicrosFn nowUs,
                              size_t maxBurstPx = kMaxBurstPixels) {
  if (!reg || !driverReady || !pixels || width == 0u || rows == 0u ||
      stride < width || maxBurstPx == 0u || maxBurstPx > 65535u ||
      rows > (static_cast<size_t>(-1) / stride)) {
    recordFailure(reg, stats, kFailNotReady);
    return false;
  }
  if (stride == width) {
    return writeContiguous16Impl(reg, pixels, width * rows, driverReady, stats,
                                 writeTx16, nowUs, maxBurstPx);
  }
  if (scratch != nullptr && scratchPixels >= width) {
    const size_t maxBatchPx = (scratchPixels < maxBurstPx) ? scratchPixels : maxBurstPx;
    const size_t rowsPerBatch = maxBatchPx / width;
    size_t row = 0u;
    while (row < rows) {
      const size_t avail = rows - row;
      const size_t batchRows = (avail < rowsPerBatch) ? avail : rowsPerBatch;
      const uint16_t *src = pixels + row * stride;
      for (size_t r = 0u; r < batchRows; ++r) {
        memcpy(scratch + r * width, src + r * stride, width * sizeof(uint16_t));
      }
      if (!writePixels16Impl(reg, scratch, batchRows * width, driverReady, stats, writeTx16, nowUs)) {
        return false;
      }
      row += batchRows;
    }
    return true;
  }
  for (size_t r = 0u; r < rows; ++r) {
    if (!writeContiguous16Impl(reg, pixels + r * stride, width, driverReady, stats,
                               writeTx16, nowUs, maxBurstPx)) {
      return false;
    }
  }
  return true;
}

#if !defined(EXO_SPI2_SIM) && defined(ARDUINO_ARCH_ZEPHYR)
inline const struct device *spi2Device() {
#if DT_NODE_EXISTS(DT_NODELABEL(arduino_spi))
  return DEVICE_DT_GET(DT_NODELABEL(arduino_spi));
#else
  return nullptr;
#endif
}

inline void writeTx16Hw(SpiRegs *reg, uint16_t px) {
  LL_SPI_TransmitData16(reg, px);
}

inline uint32_t nowMicrosHw() {
  return micros();
}

inline bool writePixels16(const uint16_t *pixels, size_t pxCount, FifoStats &stats) {
  const struct device *dev = spi2Device();
  const bool ready = (dev != nullptr) && device_is_ready(dev);
  return writePixels16Impl(SPI2, pixels, pxCount, ready, stats, writeTx16Hw, nowMicrosHw);
}

inline bool writeRegion16(const uint16_t *pixels, size_t stride, size_t width, size_t rows,
                          uint16_t *scratch, size_t scratchPixels, FifoStats &stats) {
  const struct device *dev = spi2Device();
  const bool ready = (dev != nullptr) && device_is_ready(dev);
  return writeRegion16Impl(SPI2, pixels, stride, width, rows, scratch, scratchPixels,
                           ready, stats, writeTx16Hw, nowMicrosHw);
}
#endif

} // namespace sx2
