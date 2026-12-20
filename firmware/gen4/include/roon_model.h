#pragma once

#include <cstddef>

namespace gen4 {

struct RoonNowPlaying {
  char line1[81]{};
  char line2[81]{};
  bool playing = false;
};

bool valid_roon_zone_id(const char* id);
bool parse_roon_now_playing(const char* json, size_t length,
                            const char* expected_zone, RoonNowPlaying& out);
}  // namespace gen4
