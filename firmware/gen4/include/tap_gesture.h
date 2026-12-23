#pragma once

#include <cstdint>
#include "touch_sample.h"

namespace gen4 {

class TapGesture {
 public:
  bool update(TouchState state, int x, int y, uint32_t now_ms,
              int& tapped_x, int& tapped_y);
 private:
  bool armed_ = false;
  bool pressing_ = false;
  int start_x_ = 0;
  int start_y_ = 0;
  uint32_t start_ms_ = 0;
  uint32_t last_sample_ms_ = 0;
};

}  // namespace gen4
