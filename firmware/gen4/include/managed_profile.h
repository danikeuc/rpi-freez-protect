#pragma once

#include <cstddef>
#include <cstdint>
#include "feature_profile.h"

namespace gen4 {

struct ManagedProfile {
  char room[33]{};
  char roon_zone_id[97]{};
  char roon_zone_ids[2][97]{};
  char roon_zone_labels[2][21]{};
  uint8_t roon_zone_count = 0;
  uint8_t features = 0;
  uint8_t blocked_features = 0;
  uint64_t revision = 0;
  uint32_t lease_ms = 0;
};

struct ManagedLease {
  ManagedProfile profile{};
  uint32_t verified_ms = 0;
  bool fetched_this_boot = false;
  bool enrolled = false;
};

bool parse_managed_profile(const char* json, size_t length, ManagedProfile& out);
bool newer_managed_profile(const ManagedProfile& current, const ManagedProfile& incoming);
bool profile_fresh(const ManagedProfile& profile, uint32_t verified_ms,
                   uint32_t now_ms, bool fetched_this_boot);
void observe_managed_time(ManagedLease& lease, uint32_t now_ms);
bool managed_status_enabled(const ManagedLease& lease, uint8_t feature, uint32_t now_ms);
bool managed_roon_status_zone(const ManagedLease& lease, uint32_t now_ms,
                              char* out, size_t capacity, uint8_t selected_index = 0);
bool accept_managed_profile(ManagedLease& lease, const ManagedProfile& incoming,
                            uint32_t verified_ms);
void invalidate_managed_lease(ManagedLease& lease);
void reject_managed_identity(ManagedLease& lease);
Page managed_page_after_change(Page current, const ManagedProfile& profile);
}  // namespace gen4
