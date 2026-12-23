#pragma once

#include <cstdint>
#include "managed_profile.h"

namespace gen4 {

struct ManagerConnection {
  char url[96]{};
  char credential[129]{};
  char ca_pem[2049]{};
};

struct ManagerEndpoint {
  char host[64]{};
  uint16_t port = 443;
};

bool parse_manager_endpoint(const ManagerConnection& connection, ManagerEndpoint& out);
bool build_manager_freeze_report(const ManagerConnection& connection,
                                 const ManagerEndpoint& endpoint, uint32_t observed_age_ms,
                                 char* target, size_t capacity);
bool build_manager_light_report(const ManagerConnection& connection,
                                const ManagerEndpoint& endpoint, uint32_t observed_age_ms,
                                char* target, size_t capacity);
}  // namespace gen4
