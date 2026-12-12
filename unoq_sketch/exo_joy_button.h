#pragma once
#include <stdint.h>

namespace sx_input {

struct JoyButtonState {
  uint32_t lowSinceMs = 0;
  bool active = false;
  bool longFired = false;
};

enum class JoyButtonEvent : uint8_t {
  None = 0,
  Select = 1,
  Home = 2,
  StuckFault = 3,
};

inline void resetJoyButton(JoyButtonState &st) {
  st.lowSinceMs = 0;
  st.active = false;
  st.longFired = false;
}

inline JoyButtonEvent stepJoyButton(JoyButtonState &st, bool isLow, uint32_t nowMs, bool canEmit) {
  if (isLow) {
    if (!st.active) {
      st.active = true;
      st.lowSinceMs = nowMs;
      st.longFired = false;
    }
    const uint32_t heldMs = static_cast<uint32_t>(nowMs - st.lowSinceMs);
    if (heldMs >= 5000u) {
      resetJoyButton(st);
      return JoyButtonEvent::StuckFault;
    }
    if (!st.longFired && heldMs >= 1000u && canEmit) {
      st.longFired = true;
      return JoyButtonEvent::Home;
    }
    return JoyButtonEvent::None;
  }

  if (st.active) {
    const uint32_t heldMs = static_cast<uint32_t>(nowMs - st.lowSinceMs);
    if (!st.longFired && heldMs >= 30u) {
      if (!canEmit) {
        return JoyButtonEvent::None;
      }
      resetJoyButton(st);
      return JoyButtonEvent::Select;
    }
    resetJoyButton(st);
  }
  return JoyButtonEvent::None;
}

} // namespace sx_input
