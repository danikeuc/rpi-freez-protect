#pragma once

#include <cstddef>
#include <cstdint>
#include "manager_contract.h"

namespace gen4 {

struct PiStatusBinding {
  char url[96]{};
  char token[129]{};
};

struct RoonBridgeBinding {
  char url[96]{};
};

struct LightStatusBinding {
  char url[96]{};
  char token[513]{};
};

struct PiStatusEndpoint {
  char host[64]{};
  uint16_t port = 80;
};

struct Connectivity {
  char wifi_ssid[33]{};
  char wifi_password[65]{};
  ManagerConnection manager{};
  PiStatusBinding pi_status{};
  RoonBridgeBinding roon_bridge{};
  LightStatusBinding light_status{};
};

struct ProvisioningRecord {
  uint32_t magic = 0;
  uint32_t version = 0;
  uint32_t generation = 0;
  Connectivity config{};
  uint32_t checksum = 0;
};

bool valid_connectivity(const Connectivity& config);
bool parse_pi_status_endpoint(const PiStatusBinding& binding, PiStatusEndpoint& out);
bool parse_roon_bridge_endpoint(const RoonBridgeBinding& binding, PiStatusEndpoint& out);
bool parse_light_status_endpoint(const LightStatusBinding& binding, PiStatusEndpoint& out);
#if GEN4_MANAGED
bool load_provisioning(Connectivity& out);
#endif

}  // namespace gen4
