#include "managed_display.h"

#include <cstdio>
#include <initializer_list>
#include <cstring>

namespace gen4 {
namespace {
bool fits(int size, size_t capacity) { return size > 0 && size_t(size) < capacity; }
}

void ManagedDisplay::report(const ManagerConnection& manager, const ManagerEndpoint& endpoint,
                            uint8_t feature, uint32_t observed, ReportTimer& timer, ManagedIo& io) {
  const uint32_t now = io.now();
  const uint32_t age = now - observed;
  if (!io.live() || !managed_status_enabled(view_.lease, feature, now) || age >= 3000 ||
      (timer.attempted && uint32_t(now - timer.at) < 30000)) return;
  char request[512]{};
  if (feature == kFeatureFreeze) {
    if (!view_.freeze_valid || !observation_fresh(view_.freeze, observed, now) ||
        !build_manager_freeze_report(manager, endpoint, age, request, sizeof(request))) return;
  } else if (feature == kFeatureLight) {
    if (!build_manager_light_report(manager, endpoint, age, request, sizeof(request))) return;
  } else return;
  timer.attempted = true;
  timer.at = now;
  char reply[256];
  size_t length = 0;
  io.exchange(Destination::ManagerTls, endpoint.host, endpoint.port, request, reply, sizeof(reply), length);
}

void ManagedDisplay::poll(const Connectivity& binding, uint32_t generation,
                          uint8_t zone_index, ManagedIo& io) {
  ManagedLease& lease = view_.lease;
  if (!io.live() || view_.generation != generation) {
    invalidate_managed_lease(lease);
    attempted_ = false;
  }
  view_.generation = generation;
  view_.freeze_valid = view_.light_valid = view_.roon_valid = false;
  observe_managed_time(lease, io.now());
  if (!io.live()) return;
  ManagerEndpoint manager{};
  if (!parse_manager_endpoint(binding.manager, manager)) {
    reject_managed_identity(lease);
    return;
  }

  char request[896];
  char body[4097];
  size_t length = 0;
  const uint32_t now = io.now();
  if (!attempted_ || uint32_t(now - profile_attempt_ms_) >= 15000) {
    attempted_ = true;
    profile_attempt_ms_ = now;
    const int size = std::snprintf(request, sizeof(request),
        "GET /v1/devices/self/profile HTTP/1.0\r\nHost: %s:%u\r\nAuthorization: Bearer %s\r\n"
        "Accept: application/json\r\nConnection: close\r\n\r\n",
        manager.host, unsigned(manager.port), binding.manager.credential);
    ManagedProfile profile{};
    if (!fits(size, sizeof(request)) ||
        !io.exchange(Destination::ManagerTls, manager.host, manager.port, request, body, 2049, length) ||
        !io.live() || !parse_managed_profile(body, length, profile) ||
        !accept_managed_profile(lease, profile, now)) {
      invalidate_managed_lease(lease);
      return;
    }
  }

  PiStatusEndpoint service{};
  if (io.live() && managed_status_enabled(lease, kFeatureFreeze, io.now()) &&
      parse_pi_status_endpoint(binding.pi_status, service)) {
    char authority[72], id[17];
    const int size = std::snprintf(authority, sizeof(authority), "%s:%u",
                                   service.host, unsigned(service.port));
    observation_request_id([&io]() { return io.random_word(); }, id);
    view_.freeze_ms = io.now();
    view_.freeze_valid = fits(size, sizeof(authority)) &&
        build_observation_request(authority, binding.pi_status.token, id, request, sizeof(request)) &&
        io.exchange(Destination::HubTls, service.host, service.port, request, body, sizeof(body), length) &&
        io.live() && parse_observation(body, length, id, view_.freeze) &&
        observation_fresh(view_.freeze, view_.freeze_ms, io.now());
    if (view_.freeze_valid)
      report(binding.manager, manager, kFeatureFreeze, view_.freeze_ms, freeze_timer_, io);
  }
  if (io.live() && managed_status_enabled(lease, kFeatureLight, io.now()) &&
      parse_light_status_endpoint(binding.light_status, service)) {
    const int size = std::snprintf(request, sizeof(request),
        "GET /api/v1/lights/status HTTP/1.0\r\nHost: %s:%u\r\nAuthorization: Bearer %s\r\n"
        "Accept: application/json\r\nConnection: close\r\n\r\n",
        service.host, unsigned(service.port), binding.light_status.token);
    view_.light_ms = io.now();
    view_.light_valid = fits(size, sizeof(request)) &&
        io.exchange(Destination::LocalHttp, service.host, service.port, request, body, sizeof(body), length) &&
        io.live() && parse_light_status(body, length, view_.light);
    if (view_.light_valid)
      report(binding.manager, manager, kFeatureLight, view_.light_ms, light_timer_, io);
  }
  if (io.live() && managed_roon_status_zone(lease, io.now(), view_.zone, sizeof(view_.zone),
                                            lease.profile.roon_zone_count ? zone_index : 0) &&
      parse_roon_bridge_endpoint(binding.roon_bridge, service)) {
    const int size = std::snprintf(request, sizeof(request),
        "GET /now_playing?zone_id=%s&battery_charging=1 HTTP/1.0\r\nHost: %s:%u\r\n"
        "Accept: application/json\r\nConnection: close\r\n\r\n",
        view_.zone, service.host, unsigned(service.port));
    view_.roon_ms = io.now();
    view_.roon_valid = fits(size, sizeof(request)) &&
        io.exchange(Destination::LocalHttp, service.host, service.port, request, body, sizeof(body), length) &&
        io.live() && parse_roon_now_playing(body, length, view_.zone, view_.roon);
  }
  const uint32_t finished = io.now();
  view_.freeze_valid = view_.freeze_valid && io.live() &&
      managed_status_enabled(lease, kFeatureFreeze, finished) &&
      observation_fresh(view_.freeze, view_.freeze_ms, finished);
}

void select_managed_view(const ManagedLease& lease, uint32_t now, int x, int y,
                         Page& page, uint8_t& zone_index) {
  if (!profile_fresh(lease.profile, lease.verified_ms, now, lease.fetched_this_boot)) return;
  if (y >= 274 && y <= 310) {
    int left = 12;
    for (Page next : {Page::Light, Page::Roon, Page::Freeze}) {
      if (managed_page_after_change(next, lease.profile) != next) continue;
      if (x >= left && x <= left + 66) page = next;
      left += 72;
    }
  } else if (page == Page::Roon && lease.profile.roon_zone_count == 2 &&
             y >= 181 && y <= 201) {
    if (x >= 12 && x <= 117) zone_index = 0;
    if (x >= 122 && x <= 227) zone_index = 1;
  }
}
}  // namespace gen4
