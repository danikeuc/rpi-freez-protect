#include "manager_contract.h"

#include <cctype>
#include <cstdio>
#include <cstring>

namespace gen4 {
namespace {
bool private_ipv4(const char* text) {
  unsigned octets[4]{};
  const char* p = text;
  for (unsigned i = 0; i < 4; ++i) {
    if (*p < '0' || *p > '9') return false;
    if (*p == '0' && p[1] >= '0' && p[1] <= '9') return false;
    unsigned value = 0;
    unsigned digits = 0;
    do {
      value = value * 10 + unsigned(*p++ - '0');
      if (value > 255 || ++digits > 3) return false;
    } while (*p >= '0' && *p <= '9');
    octets[i] = value;
    if (i < 3 && *p++ != '.') return false;
  }
  return *p == '\0' &&
         (octets[0] == 10 || (octets[0] == 172 && octets[1] >= 16 && octets[1] <= 31) ||
          (octets[0] == 192 && octets[1] == 168));
}
}  // namespace

bool parse_manager_endpoint(const ManagerConnection& connection, ManagerEndpoint& out) {
  if (!std::memchr(connection.url, 0, sizeof(connection.url)) ||
      !std::memchr(connection.credential, 0, sizeof(connection.credential)) ||
      !std::memchr(connection.ca_pem, 0, sizeof(connection.ca_pem))) return false;
  const char* url = connection.url;
  if (std::strncmp(url, "https://", 8) != 0) return false;
  const char* authority = url + 8;
  const char* colon = std::strchr(authority, ':');
  const size_t host_length = colon ? size_t(colon - authority) : std::strlen(authority);
  if (!host_length || host_length >= sizeof(out.host)) return false;
  ManagerEndpoint next{};
  std::memcpy(next.host, authority, host_length);
  if (!private_ipv4(next.host)) return false;
  if (colon) {
    const char* p = colon + 1;
    unsigned port = 0;
    unsigned digits = 0;
    do {
      if (*p < '0' || *p > '9' || ++digits > 5) return false;
      port = port * 10 + unsigned(*p++ - '0');
    } while (*p);
    if (!port || port > 65535) return false;
    next.port = uint16_t(port);
  }
  const size_t credential_size = std::strlen(connection.credential);
  if (!credential_size) return false;
  for (size_t i = 0; i < credential_size; ++i)
    if (connection.credential[i] < '!' || connection.credential[i] > '~') return false;
  const char* ca = connection.ca_pem;
  if (std::strncmp(ca, "-----BEGIN CERTIFICATE-----\n", 28) != 0 ||
      !std::strstr(ca, "-----END CERTIFICATE-----")) return false;
  out = next;
  return true;
}

namespace {
bool build_manager_status_report(const char* feature, const ManagerConnection& connection,
                                 const ManagerEndpoint& endpoint, uint32_t observed_age_ms,
                                 char* target, size_t capacity) {
  ManagerEndpoint bound{};
  if (!target || !capacity || observed_age_ms >= 5000 ||
      !std::memchr(endpoint.host, 0, sizeof(endpoint.host)) ||
      !parse_manager_endpoint(connection, bound) ||
      std::strcmp(endpoint.host, bound.host) != 0 || endpoint.port != bound.port)
    return false;
  char body[96]{};
  const int body_size = std::snprintf(body, sizeof(body),
      "{\"feature\":\"%s\",\"status_ready\":true,\"observed_age_ms\":%lu}",
      feature, static_cast<unsigned long>(observed_age_ms));
  if (body_size <= 0 || size_t(body_size) >= sizeof(body)) return false;
  const int size = std::snprintf(target, capacity,
      "POST /v1/devices/self/capabilities HTTP/1.0\r\n"
      "Host: %s:%u\r\nAuthorization: Bearer %s\r\n"
      "Content-Type: application/json\r\nContent-Length: %u\r\n"
      "Accept: application/json\r\nConnection: close\r\n\r\n%s",
      bound.host, unsigned(bound.port), connection.credential,
      unsigned(body_size), body);
  if (size <= 0 || size_t(size) >= capacity) {
    std::memset(target, 0, capacity);
    return false;
  }
  return true;
}
}  // namespace

bool build_manager_freeze_report(const ManagerConnection& connection,
                                 const ManagerEndpoint& endpoint, uint32_t observed_age_ms,
                                 char* target, size_t capacity) {
  return build_manager_status_report("freeze", connection, endpoint,
                                     observed_age_ms, target, capacity);
}

bool build_manager_light_report(const ManagerConnection& connection,
                                const ManagerEndpoint& endpoint, uint32_t observed_age_ms,
                                char* target, size_t capacity) {
  return build_manager_status_report("light", connection, endpoint,
                                     observed_age_ms, target, capacity);
}

}  // namespace gen4
