#pragma once
#include <stdint.h>
#include <string.h>

namespace sx_stable {
// Tagged count preserves the three-argument RPC and legacy counts 1..8.
inline bool splitCount(int encoded, unsigned &tag, int &count) {
  if (encoded <= 0) return false;
  tag = unsigned(encoded) >> 4;
  count = encoded & 15;
  return count > 0 && count <= 8;
}
inline bool nmea(const char *line) {
  if (*line++ != '$') return false;
  unsigned crc = 0;
  while (*line && *line != '*') crc ^= uint8_t(*line++);
  const char hex[] = "0123456789ABCDEF";
  return *line == '*' && line[1] == hex[crc >> 4] && line[2] == hex[crc & 15] && !line[3];
}
inline const char *gpsState(uint32_t now, uint32_t last, bool received, bool fix, uint32_t fixed) {
  return !received || now-last > 5000 ? "NO_DEVICE_DATA" :
         fix && now-fixed <= 5000 ? "VALID_FIX" : "NO_FIX";
}
inline bool freshMag(uint32_t now, uint32_t last, bool sampling, uint32_t valid) {
  return sampling && valid && now-last <= 500;
}
}
