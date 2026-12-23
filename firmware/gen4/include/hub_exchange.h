#pragma once

#include <cstdio>
#include "http_exchange.h"
#include "model.h"
#include "observation.h"

namespace gen4 {
// Ordinary builds cannot express a write. Action::None is the periodic status read.
template<class Io>
bool hub_exchange(Io& io, Action action, const char* authority, const char* token,
                  char* body, size_t capacity, size_t& length, uint32_t& started,
                  const char* request_id = nullptr) {
  char request[512];
#if GEN4_TEST_HUB
  const char* line = "GET /api/v1/display/status HTTP/1.0\r\n";
  const char* extra = "";
  if (action == Action::Start) line = "POST /api/v1/display/actions/timed-shower HTTP/1.0\r\n";
  else if (action == Action::Drain) line = "POST /api/v1/display/actions/drain HTTP/1.0\r\n";
  else if (action != Action::None) return false;
  if (action != Action::None) extra = "Content-Length: 0\r\n";
  const int count = std::snprintf(request, sizeof(request),
      "%sHost: %s\r\nX-Display-Token: %s\r\nAccept: application/json\r\nConnection: close\r\n%s\r\n",
      line, authority, token, extra);
  return count > 0 && size_t(count) < sizeof(request) &&
         http_exchange(io, request, body, capacity, length, started);
#else
  return action == Action::None &&
         build_observation_request(authority, token, request_id, request, sizeof(request)) &&
         http_exchange(io, request, body, capacity, length, started, true);
#endif
}
}  // namespace gen4
