#pragma once
#include <cstdint>

namespace gen4 {
// Seconds since boot come from esp_timer, independent of SNTP wall-clock steps.
// Require a sync this boot. A clock step cannot establish a new baseline.
class HubClock {
 public:
  bool ready(int64_t utc, int64_t uptime) const {
    return synced_ && uptime >= at_ && uptime - at_ < 7200 && consistent(utc, uptime);
  }
  void sync(int64_t utc, int64_t uptime) {
    if (uptime < 0 || utc < 1767225600LL || utc >= 4102444800LL ||
        (at_ >= 0 && (uptime < at_ || !consistent(utc, uptime)))) {
      synced_ = false;
      return;
    }
    at_ = uptime;
    utc_ = utc;
    synced_ = true;
  }
 private:
  bool consistent(int64_t utc, int64_t uptime) const {
    const int64_t expected = utc_ + (uptime - at_);
    return utc >= expected - 2 && utc <= expected + 2;
  }
  int64_t at_ = -1, utc_ = 0;
  bool synced_ = false;
};
}  // namespace gen4
