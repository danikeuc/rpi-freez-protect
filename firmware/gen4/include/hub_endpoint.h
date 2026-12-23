#pragma once
#include <cstdint>
#include <cstring>

namespace gen4 {
struct HubEndpoint {
  char host[64]{};
  uint16_t port = 443;
};

inline bool private_address(const char* part, unsigned char (&bytes)[4]) {
  if (!part) return false;
  for (unsigned i = 0; i < 4; ++i) {
    if (*part < '0' || *part > '9') return false;
    if (*part == '0' && part[1] >= '0' && part[1] <= '9') return false;
    unsigned value = 0, digits = 0;
    do {
      value = value * 10 + unsigned(*part++ - '0');
      if (++digits > 3 || value > 255) return false;
    } while (*part >= '0' && *part <= '9');
    bytes[i] = static_cast<unsigned char>(value);
    if (i < 3 && *part++ != '.') return false;
  }
  return !*part && (bytes[0] == 10 ||
                     (bytes[0] == 172 && bytes[1] >= 16 && bytes[1] <= 31) ||
                     (bytes[0] == 192 && bytes[1] == 168));
}

inline bool private_authority(const char* authority, uint16_t default_port, HubEndpoint& out) {
  const char* colon = std::strchr(authority, ':');
  const size_t count = colon ? size_t(colon - authority) : std::strlen(authority);
  if (!count || count >= sizeof(out.host)) return false;
  HubEndpoint next{};
  next.port = default_port;
  std::memcpy(next.host, authority, count);
  unsigned char address[4];
  if (!private_address(next.host, address)) return false;
  if (colon) {
    const char* digit = colon + 1;
    unsigned port = 0, digits = 0;
    do {
      if (*digit < '0' || *digit > '9' || ++digits > 5) return false;
      port = port * 10 + unsigned(*digit++ - '0');
    } while (*digit);
    if (!port || port > 65535) return false;
    next.port = uint16_t(port);
  }
  out = next;
  return true;
}

inline bool parse_hub_endpoint(const char* url, HubEndpoint& out) {
  return url && std::strncmp(url, "https://", 8) == 0 &&
         private_authority(url + 8, 443, out);
}
}  // namespace gen4
