#include "provisioning_store.h"
#include "observation.h"

#include <cstring>
#include <initializer_list>

#if GEN4_MANAGED
#include <Preferences.h>
#endif

namespace gen4 {
namespace {
bool parse_private_http_base(const char* url, size_t capacity, PiStatusEndpoint& out) {
  return std::memchr(url, 0, capacity) && std::strncmp(url, "http://", 7) == 0 &&
         private_authority(url + 7, 80, out);
}

// Preserve the newest v4 record and its other assignments even when its old
// Pi binding is unusable. Only parse_pi_status_endpoint can authorize a poll.
bool legacy_pi_record(const PiStatusBinding& binding) {
  PiStatusEndpoint ignored{};
  if (!std::memchr(binding.token, 0, sizeof(binding.token)) ||
      !parse_private_http_base(binding.url, sizeof(binding.url), ignored)) return false;
  if (std::strlen(binding.token) < 32) return false;
  for (const char* p = binding.token; *p; ++p)
    if (*p < '!' || *p > '~') return false;
  return true;
}
}  // namespace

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
      !parse_pi_status_endpoint(config.pi_status, service_endpoint) &&
      !legacy_pi_record(config.pi_status)) return false;
  if (config.roon_bridge.url[0] &&
      !parse_roon_bridge_endpoint(config.roon_bridge, service_endpoint)) return false;
  if (config.light_status.url[0] || config.light_status.token[0])
    return parse_light_status_endpoint(config.light_status, service_endpoint);
  return true;
}

bool parse_pi_status_endpoint(const PiStatusBinding& binding, PiStatusEndpoint& out) {
  return std::memchr(binding.url, 0, sizeof(binding.url)) &&
         std::memchr(binding.token, 0, sizeof(binding.token)) &&
         observation_token(binding.token) && parse_hub_endpoint(binding.url, out);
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
