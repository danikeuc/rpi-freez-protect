#pragma once

#include "model.h"
#include <cstdio>
#include <cstring>

namespace gen4 {
inline bool observation_hex(const char* value, size_t count) {
  if (!value || std::strlen(value) != count) return false;
  for (size_t i = 0; i < count; ++i)
    if (!(value[i] >= '0' && value[i] <= '9') &&
        !(value[i] >= 'a' && value[i] <= 'f')) return false;
  return true;
}

inline bool observation_token(const char* token) {
  return token && std::strncmp(token, "g4r_", 4) == 0 && observation_hex(token + 4, 64);
}

template<class RandomWord>
void observation_request_id(RandomWord random_word, char (&id)[17]) {
  const uint32_t first = random_word();
  const uint32_t second = random_word();
  std::snprintf(id, sizeof(id), "%08lx%08lx", (unsigned long)first, (unsigned long)second);
}

bool build_observation_request(const char* authority, const char* token, const char* request_id,
                               char* out, size_t capacity);
bool parse_observation(const char* body, size_t length, const char* request_id, Status& out);

inline bool observation_fresh(const Status& status, uint32_t started_ms, uint32_t now_ms) {
  return status.command != Command::Unknown && !status.may_start &&
         status.decision_age_ms < 45000 && status.valid_for_ms <= 5000 &&
         status.valid_for_ms <= 45000 - status.decision_age_ms &&
         uint32_t(now_ms - started_ms) < status.valid_for_ms;
}
}  // namespace gen4
