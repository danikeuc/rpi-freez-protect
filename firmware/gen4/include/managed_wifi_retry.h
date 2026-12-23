#pragma once

#include <stdint.h>

namespace gen4 {

// Wi-Fi's automatic reconnect can leave a managed display disconnected after
// an extended outage. Retry only the already configured station connection;
// the next authenticated profile fetch revalidates the display lease.
class ManagedWifiRetry {
 public:
  bool due(uint32_t now_ms, bool connected) {
    if (connected) {
      disconnected_ = false;
      return false;
    }
    if (!disconnected_) {
      disconnected_ = true;
      last_attempt_ms_ = now_ms;
      return false;
    }
    if (uint32_t(now_ms - last_attempt_ms_) < 30000u) return false;
    last_attempt_ms_ = now_ms;
    return true;
  }

 private:
  uint32_t last_attempt_ms_ = 0;
  bool disconnected_ = false;
};

}  // namespace gen4
