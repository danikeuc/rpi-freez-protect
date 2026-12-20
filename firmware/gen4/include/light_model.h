#pragma once

#include <cstddef>
#include <cstdint>

namespace gen4 {

enum class LightMode { Auto, ManualOn, ManualOff };
struct LightStatus {
  bool valid = false;
  uint64_t revision = 0;
  LightMode mode = LightMode::Auto;
  bool desired_on = false;
  int8_t gpio_on = -1;  // -1 means no electrical readback.
  char health[12]{};
  char reason[65]{};
  uint32_t remaining_seconds = 0;
  uint32_t manual_remaining_seconds = 0;
};

bool parse_light_status(const char* json, size_t length, LightStatus& out);
}  // namespace gen4
