#include "tap_gesture.h"

namespace gen4 {

bool TapGesture::update(TouchState state, int x, int y, uint32_t now_ms,
                        int& tapped_x, int& tapped_y) {
  if (state == TouchState::kInvalid) {
    armed_ = false;
    pressing_ = false;
    return false;
  }
  if (state == TouchState::kWaiting) {
    if (pressing_ && uint32_t(now_ms - last_sample_ms_) > 100) {
      armed_ = false;
      pressing_ = false;
    }
    return false;
  }
  if (state == TouchState::kReleased) {
    const bool tap = pressing_ && armed_ &&
        uint32_t(now_ms - start_ms_) <= 800 &&
        uint32_t(now_ms - last_sample_ms_) <= 100;
    pressing_ = false;
    armed_ = true;
    if (tap) {
      tapped_x = start_x_;
      tapped_y = start_y_;
    }
    return tap;
  }
  if (!armed_) return false;
  if (!pressing_) {
    pressing_ = true;
    start_x_ = x;
    start_y_ = y;
    start_ms_ = now_ms;
  } else if (x < start_x_ - 16 || x > start_x_ + 16 ||
             y < start_y_ - 16 || y > start_y_ + 16 ||
             uint32_t(now_ms - last_sample_ms_) > 100) {
    armed_ = false;
    pressing_ = false;
    return false;
  }
  last_sample_ms_ = now_ms;
  return false;
}

}  // namespace gen4
