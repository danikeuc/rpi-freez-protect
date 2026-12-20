#include "provisioning_store.h"

#include <cstring>
#include <initializer_list>

#if GEN4_MANAGED
#include <Preferences.h>
#endif

namespace gen4 {
bool valid_connectivity(const Connectivity& config) {
  if (!std::memchr(config.wifi_ssid, 0, sizeof(config.wifi_ssid)) ||
      !std::memchr(config.wifi_password, 0, sizeof(config.wifi_password))) return false;
  const size_t ssid_length = std::strlen(config.wifi_ssid);
  if (!ssid_length || ssid_length > 32) return false;
  for (size_t i = 0; i < ssid_length; ++i)
    if (static_cast<unsigned char>(config.wifi_ssid[i]) < 32 ||
        static_cast<unsigned char>(config.wifi_ssid[i]) == 127) return false;
  for (const char* p = config.wifi_password; *p; ++p)
    if (static_cast<unsigned char>(*p) < 32 || static_cast<unsigned char>(*p) == 127)
      return false;
  ManagerEndpoint endpoint{};
  if (!parse_manager_endpoint(config.manager, endpoint)) return false;
  PiStatusEndpoint service_endpoint{};
  if ((config.pi_status.url[0] || config.pi_status.token[0]) &&
      !parse_pi_status_endpoint(config.pi_status, service_endpoint)) return false;
  if (config.roon_bridge.url[0] &&
      !parse_roon_bridge_endpoint(config.roon_bridge, service_endpoint)) return false;
  if (config.light_status.url[0] || config.light_status.token[0])
    return parse_light_status_endpoint(config.light_status, service_endpoint);
  return true;
}

bool parse_private_http_base(const char* url, size_t capacity, PiStatusEndpoint& out) {
  if (!std::memchr(url, 0, capacity) || std::strncmp(url, "http://", 7) != 0) return false;
  const char* authority = url + 7;
  const char* colon = std::strchr(authority, ':');
  const size_t host_length = colon ? size_t(colon - authority) : std::strlen(authority);
  if (!host_length || host_length >= sizeof(out.host)) return false;
  PiStatusEndpoint next{};
  std::memcpy(next.host, authority, host_length);
  unsigned octet[4]{};
  const char* part = next.host;
  for (unsigned i = 0; i < 4; ++i) {
    if (*part < '0' || *part > '9') return false;
    if (*part == '0' && part[1] >= '0' && part[1] <= '9') return false;
    unsigned digits = 0;
    do {
      octet[i] = octet[i] * 10 + unsigned(*part++ - '0');
      if (++digits > 3 || octet[i] > 255) return false;
    } while (*part >= '0' && *part <= '9');
    if (i < 3 && *part++ != '.') return false;
  }
  if (*part || !(octet[0] == 10 ||
                 (octet[0] == 172 && octet[1] >= 16 && octet[1] <= 31) ||
                 (octet[0] == 192 && octet[1] == 168))) return false;
  if (colon) {
    const char* digit = colon + 1;
    unsigned port = 0, count = 0;
    do {
      if (*digit < '0' || *digit > '9' || ++count > 5) return false;
      port = port * 10 + unsigned(*digit++ - '0');
    } while (*digit);
    if (!port || port > 65535) return false;
    next.port = uint16_t(port);
  }
  out = next;
  return true;
}

bool parse_pi_status_endpoint(const PiStatusBinding& binding, PiStatusEndpoint& out) {
  if (!std::memchr(binding.token, 0, sizeof(binding.token)) ||
      !parse_private_http_base(binding.url, sizeof(binding.url), out)) return false;
  const size_t token_size = std::strlen(binding.token);
  if (token_size < 32 || token_size > 128) return false;
  for (size_t i = 0; i < token_size; ++i)
    if (binding.token[i] < '!' || binding.token[i] > '~') return false;
  return true;
}

bool parse_roon_bridge_endpoint(const RoonBridgeBinding& binding, PiStatusEndpoint& out) {
  return parse_private_http_base(binding.url, sizeof(binding.url), out);
}

bool parse_light_status_endpoint(const LightStatusBinding& binding, PiStatusEndpoint& out) {
  if (!std::memchr(binding.token, 0, sizeof(binding.token)) ||
      !parse_private_http_base(binding.url, sizeof(binding.url), out)) return false;
  const size_t length = std::strlen(binding.token);
  if (length < 32 || length > 512) return false;
  for (size_t i = 0; i < length; ++i)
    if (binding.token[i] < '!' || binding.token[i] > '~') return false;
  return true;
}

#if GEN4_MANAGED
namespace {
constexpr uint32_t kMagic = 0x474e3450;
// v4 adds an optional Light status binding. Older candidate records
// are not read as a differently sized structure.
constexpr uint32_t kVersion = 4;

uint32_t checksum(const ProvisioningRecord& record) {
  const uint8_t* bytes = reinterpret_cast<const uint8_t*>(&record);
  uint32_t value = 2166136261u;
  for (size_t i = 0; i < offsetof(ProvisioningRecord, checksum); ++i)
    value = (value ^ bytes[i]) * 16777619u;
  return value;
}

bool valid_record(const ProvisioningRecord& record) {
  return record.magic == kMagic && record.version == kVersion &&
         record.generation != 0 && record.checksum == checksum(record) &&
         valid_connectivity(record.config);
}

}  // namespace

bool load_provisioning(Connectivity& out) {
  Preferences preferences;
  if (!preferences.begin("gen4-managed", true)) return false;
  static ProvisioningRecord candidate;
  uint32_t generation = 0;
  bool ambiguous = false;
  for (const char* key : {"slot0", "slot1"}) {
    if (preferences.getBytesLength(key) != sizeof(candidate) ||
        preferences.getBytes(key, &candidate, sizeof(candidate)) != sizeof(candidate) ||
        !valid_record(candidate)) continue;
    if (candidate.generation > generation) {
      generation = candidate.generation;
      out = candidate.config;
    } else if (candidate.generation == generation &&
               std::memcmp(&candidate.config, &out, sizeof(out)) != 0) {
      ambiguous = true;
    }
  }
  candidate = {};
  preferences.end();
  if (ambiguous) out = {};
  return generation != 0 && !ambiguous;
}
#endif
}  // namespace gen4
