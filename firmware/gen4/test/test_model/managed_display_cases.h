#pragma once

#include <vector>
#include "device_identity.h"
#include "hub_endpoint.h"
#include "hub_clock.h"
#include "managed_display.h"
#include "managed_wifi_retry.h"
#include "tap_gesture.h"

namespace managed_cases {
const char* profile = R"({"schema_version":2,"revision":7,"lease_seconds":120,"room":"Fixture","features":["roon","freeze","light"],"action_features":[],"roon_zone_id":"alpha","blocked":{},"roon_zone_ids":["alpha","beta"],"roon_zone_labels":["A","B"]})";
const char* light = R"({"capability":"independent_light_v1","revision":2,"mode":"AUTO","desired_on":false,"health":"OK","reason":"fixture","remaining_seconds":0,"manual_remaining_seconds":0,"observed_at":"2026-01-01T00:00:00Z"})";

Connectivity fixture_binding() {
  Connectivity b;
  std::strcpy(b.manager.url, "https://10.0.0.1:8443");
  std::strcpy(b.manager.ca_pem, "-----BEGIN CERTIFICATE-----\nfixture\n-----END CERTIFICATE-----");
  std::strcpy(b.manager.credential, "synthetic-manager");
  std::strcpy(b.pi_status.url, "https://10.0.0.2:8444");
  std::strcpy(b.pi_status.token, observation_cases::token.c_str());
  std::strcpy(b.light_status.url, "http://10.0.0.3");
  std::strcpy(b.light_status.token, "synthetic-light-0123456789012345");
  std::strcpy(b.roon_bridge.url, "http://10.0.0.4");
  return b;
}

struct Call {
  Destination destination;
  std::string host;
  unsigned port;
  std::string request;
};

struct RecordingIo : ManagedIo {
  uint32_t tick = 100;
  bool connected = true;
  std::string assigned = profile;
  std::string freeze = observation_cases::fields;
  std::string last_id, replay_id;
  uint32_t word = 0, budget = 5000, report_delay = 0;
  uint32_t random_word() override { return ++word; }
  std::string lighting = light;
  std::vector<Call> calls;
  bool lose_link_after_status = false;
  uint32_t status_delay = 0;
  bool fail_report = false;
  uint32_t now() const override { return tick; }
  bool live() const override { return connected; }
  bool exchange(Destination dest, const char* host, uint16_t port, const char* request,
                char* body, size_t capacity, size_t& length) override {
    calls.push_back({dest, host, port, request});
    const std::string line = calls.back().request.substr(0, calls.back().request.find("\r\n"));
    std::string reply;
    if (line == "GET /v1/devices/self/profile HTTP/1.0") reply = assigned;
    else if (line == "GET /api/v1/display/observation HTTP/1.0") {
      const std::string prefix = "\r\nX-Gen4-Request: ";
      const size_t start = calls.back().request.find(prefix);
      if (dest != Destination::HubTls || start == std::string::npos) return false;
      last_id = calls.back().request.substr(start + prefix.size(), 16);
      reply = observation_cases::frame(freeze, replay_id.empty() ? last_id : replay_id, 0, budget);
      tick += status_delay;
      if (lose_link_after_status) connected = false;
    } else if (line == "GET /api/v1/lights/status HTTP/1.0") reply = lighting;
    else if (line == "GET /now_playing?zone_id=beta&battery_charging=1 HTTP/1.0")
      reply = R"({"zone_id":"beta","line1":"Artist","line2":"Title","is_playing":true})";
    else if (line == "POST /v1/devices/self/capabilities HTTP/1.0") {
      tick += report_delay;
      if (fail_report) return false;
      reply = "{}";
    } else return false;
    if (reply.size() >= capacity) return false;
    length = reply.size();
    std::memcpy(body, reply.c_str(), length + 1);
    return true;
  }
};

void managed_touch_selects_only_status_and_reports_are_exact() {
  ManagedDisplay app;
  RecordingIo io;
  auto binding = fixture_binding();
  app.poll(binding, 1, 0, io);
  TEST_ASSERT_TRUE(app.snapshot().lease.fetched_this_boot);
  Page page = Page::Freeze;
  uint8_t zone = 0;
  TapGesture tap;
  const auto press = [&](int x, int y) {
    int selected_x, selected_y;
    tap.update(TouchState::kReleased, 0, 0, io.tick++, selected_x, selected_y);
    tap.update(TouchState::kPressed, x, y, io.tick++, selected_x, selected_y);
    TEST_ASSERT_TRUE(tap.update(TouchState::kReleased, 0, 0, io.tick++, selected_x, selected_y));
    select_managed_view(app.snapshot().lease, io.tick, selected_x, selected_y, page, zone);
  };
  press(70, 212);  // Former shower region.
  TEST_ASSERT_EQUAL_INT(int(Page::Freeze), int(page));
  press(100, 286);
  TEST_ASSERT_EQUAL_INT(int(Page::Roon), int(page));
  press(130, 190);
  TEST_ASSERT_EQUAL(1, zone);
  TEST_ASSERT_EQUAL(6, io.calls.size());
  for (const auto& c : io.calls) {
    const bool manager = c.host == "10.0.0.1";
    const bool hub = c.host == "10.0.0.2";
    TEST_ASSERT_TRUE(c.destination == (manager ? Destination::ManagerTls :
                                     hub ? Destination::HubTls : Destination::LocalHttp));
    TEST_ASSERT_EQUAL(manager ? 8443 : hub ? 8444 : 80, c.port);
    TEST_ASSERT_EQUAL(hub, c.request.find("X-Gen4-Token: ") != std::string::npos);
    TEST_ASSERT_EQUAL(manager, c.request.find("Bearer synthetic-manager\r\n") != std::string::npos);
  }
  for (unsigned index : {2u, 4u}) {
    const std::string& request = io.calls[index].request;
    const std::string body = std::string("{\"feature\":\"") + (index == 2 ? "freeze" : "light") +
        "\",\"status_ready\":true,\"observed_age_ms\":0}";
    const std::string expected = "POST /v1/devices/self/capabilities HTTP/1.0\r\n"
        "Host: 10.0.0.1:8443\r\nAuthorization: Bearer synthetic-manager\r\n"
        "Content-Type: application/json\r\nContent-Length: " + std::to_string(body.size()) +
        "\r\nAccept: application/json\r\nConnection: close\r\n\r\n" + body;
    TEST_ASSERT_EQUAL_STRING(expected.c_str(), request.c_str());
  }
  io.calls.clear();
  app.poll(binding, 1, zone, io);
  TEST_ASSERT_EQUAL(3, io.calls.size());
  TEST_ASSERT_TRUE(app.snapshot().freeze_valid && app.snapshot().light_valid && app.snapshot().roon_valid);
  TEST_ASSERT_EQUAL_STRING("beta", app.snapshot().zone);
  io.freeze = R"({"mode":"weather_assisted","command":"SUPPLY","remaining_seconds":1800,"state":"TIMED_SHOWER","reason":"fixture","action":"CLOSE_NOW","action_enabled":false})";
  app.poll(binding, 1, zone, io);
  TEST_ASSERT_TRUE(app.snapshot().freeze_valid);
  TEST_ASSERT_EQUAL(1800, app.snapshot().freeze.remaining_seconds);
}

void managed_rejects_bad_profiles_rollback_and_old_link() {
  for (const auto& bad : {std::string("{}"), std::string(profile) + "{}",
           std::string(profile).replace(
           std::string(profile).find("\"action_features\":[]"), 20, "\"action_features\":[\"freeze\"]"),
           std::string(profile).replace(std::string(profile).find("\"revision\":7"), 12, "\"revision\":6")}) {
    ManagedDisplay app;
    RecordingIo io;
    auto binding = fixture_binding();
    app.poll(binding, 1, 1, io);
    io.assigned = bad;
    io.tick += 15000;
    io.calls.clear();
    app.poll(binding, 1, 1, io);
    TEST_ASSERT_EQUAL(1, io.calls.size());
    TEST_ASSERT_FALSE(app.snapshot().lease.fetched_this_boot);
    Page page = Page::Light;
    uint8_t zone = 0;
    select_managed_view(app.snapshot().lease, io.tick, 95, 286, page, zone);
    TEST_ASSERT_EQUAL_INT(int(Page::Light), int(page));
    io.calls.clear();
    app.poll(binding, 1, 1, io);
    TEST_ASSERT_TRUE(io.calls.empty());
    io.assigned = profile;
    app.poll(binding, 2, 1, io);
    TEST_ASSERT_TRUE(app.snapshot().lease.fetched_this_boot);
    TEST_ASSERT_TRUE(!io.calls.empty());
    TEST_ASSERT_TRUE(io.calls.front().request.find("GET /v1/devices/self/profile ") == 0);
  }
}

void managed_failed_or_stale_observation_never_replays_a_report() {
  ManagedDisplay app;
  RecordingIo io;
  auto binding = fixture_binding();
  binding.light_status = {};
  binding.roon_bridge = {};
  io.fail_report = true;
  app.poll(binding, 1, 0, io);
  TEST_ASSERT_EQUAL(3, io.calls.size());
  io.calls.clear();
  io.freeze = "{}";
  io.tick += 31000;
  app.poll(binding, 2, 0, io);
  TEST_ASSERT_EQUAL(2, io.calls.size());
  TEST_ASSERT_FALSE(app.snapshot().freeze_valid);
  io.calls.clear();
  io.freeze = observation_cases::fields;
  io.status_delay = 3000;
  app.poll(binding, 2, 0, io);
  TEST_ASSERT_EQUAL(1, io.calls.size());
  io.calls.clear();
  io.status_delay = 0;
  io.lose_link_after_status = true;
  app.poll(binding, 2, 0, io);
  TEST_ASSERT_EQUAL(1, io.calls.size());
  TEST_ASSERT_FALSE(app.snapshot().freeze_valid);
  io.calls.clear();
  app.poll(binding, 2, 0, io);
  TEST_ASSERT_TRUE(io.calls.empty());
  io.connected = true;
  io.assigned = "{}";
  app.poll(binding, 3, 0, io);
  TEST_ASSERT_EQUAL(1, io.calls.size());
  TEST_ASSERT_FALSE(app.snapshot().lease.fetched_this_boot);
}

void managed_freeze_expires_in_transit_or_before_handoff() {
  RecordingIo io;
  ManagedDisplay app;
  auto binding = fixture_binding();
  binding.light_status = {};
  binding.roon_bridge = {};
  io.budget = 9;
  io.status_delay = 9;
  app.poll(binding, 1, 0, io);
  TEST_ASSERT_FALSE(app.snapshot().freeze_valid);
  TEST_ASSERT_EQUAL(2, io.calls.size());  // Profile and Freeze only.
  io.replay_id = io.last_id;
  io.status_delay = 0;
  io.calls.clear();
  app.poll(binding, 2, 0, io);
  TEST_ASSERT_TRUE(io.last_id != io.replay_id);
  TEST_ASSERT_FALSE(app.snapshot().freeze_valid);
  TEST_ASSERT_EQUAL(2, io.calls.size());
  io.replay_id.clear();
  io.report_delay = 9;
  io.calls.clear();
  app.poll(binding, 2, 0, io);
  TEST_ASSERT_EQUAL(2, io.calls.size());  // Fresh at report start, expired at queue handoff.
  TEST_ASSERT_FALSE(app.snapshot().freeze_valid);
  std::strcpy(binding.pi_status.token, "synthetic-legacy-freeze-0123456789");
  io.calls.clear();
  app.poll(binding, 2, 0, io);
  TEST_ASSERT_TRUE(io.calls.empty());
  TEST_ASSERT_FALSE(app.snapshot().freeze_valid);
}

void managed_bad_bindings_and_blocked_features() {
  ManagedDisplay app;
  RecordingIo io;
  auto binding = fixture_binding();
  std::strcpy(binding.manager.url, "http://10.0.0.1:8443");
  app.poll(binding, 1, 0, io);
  TEST_ASSERT_TRUE(io.calls.empty());
  binding = fixture_binding();
  io.assigned = R"({"schema_version":1,"revision":1,"lease_seconds":120,"room":"Fixture","features":[],"action_features":[],"roon_zone_id":null,"blocked":{"light":"NOT_READY"}})";
  app.poll(binding, 1, 0, io);
  TEST_ASSERT_EQUAL(3, io.calls.size());  // Profile, status read and readiness report.
  TEST_ASSERT_EQUAL_INT(int(Page::None), int(managed_page_after_change(Page::Light, app.snapshot().lease.profile)));
  std::strcpy(binding.light_status.url, "http://10.0.0.1:8443/other");
  io.calls.clear();
  app.poll(binding, 1, 0, io);
  TEST_ASSERT_TRUE(io.calls.empty());
}

void hub_requires_private_https_and_never_uses_legacy_binding() {
  HubEndpoint endpoint;
  TEST_ASSERT_TRUE(parse_hub_endpoint("https://172.31.0.5", endpoint));
  TEST_ASSERT_EQUAL(443, endpoint.port);
  TEST_ASSERT_TRUE(parse_hub_endpoint("https://192.168.10.1:8444", endpoint));
  TEST_ASSERT_EQUAL_STRING("192.168.10.1", endpoint.host);
  TEST_ASSERT_EQUAL(8444, endpoint.port);
  for (const char* url : {"http://10.0.0.2", "https://10.0.00.2", "https://172.32.0.1",
       "https://127.0.0.1", "https://10.0.0.2:0", "https://10.0.0.2:65536",
       "https://10.0.0.2/path", "https://10.0.0.2?x", "https://user@10.0.0.2",
       "https://hub", "https://10.0.0.2:443\r\nX: 1"}) {
    TEST_ASSERT_FALSE(parse_hub_endpoint(url, endpoint));
  }
  auto binding = fixture_binding();
  std::strcpy(binding.wifi_ssid, "fixture");
  TEST_ASSERT_TRUE(valid_connectivity(binding));
  std::strcpy(binding.pi_status.url, "http://10.0.0.2");
  TEST_ASSERT_TRUE(valid_connectivity(binding));  // Keep the other v4 assignments.
  ManagedDisplay app;
  RecordingIo io;
  app.poll(binding, 1, 0, io);
  TEST_ASSERT_FALSE(app.snapshot().freeze_valid);
  TEST_ASSERT_TRUE(app.snapshot().light_valid);
  for (const auto& c : io.calls) {
    TEST_ASSERT_TRUE(c.host != "10.0.0.2");
    TEST_ASSERT_TRUE(c.request.find("X-Gen4-") == std::string::npos);
  }
}

void hub_time_requires_a_recent_consistent_sync() {
  HubClock clock;
  const int64_t utc = 1800000000;
  TEST_ASSERT_FALSE(clock.ready(utc, 1));
  clock.sync(0, 1);
  TEST_ASSERT_FALSE(clock.ready(0, 1));
  clock.sync(utc, 10);
  TEST_ASSERT_TRUE(clock.ready(utc + 1, 11));
  TEST_ASSERT_FALSE(clock.ready(utc + 100, 11));
  TEST_ASSERT_FALSE(clock.ready(utc - 10, 11));
  TEST_ASSERT_FALSE(clock.ready(utc, 9));
  TEST_ASSERT_FALSE(clock.ready(utc + 7200, 7210));
  clock.sync(utc + 7200, 7210);
  TEST_ASSERT_TRUE(clock.ready(utc + 7200, 7210));
  clock.sync(utc - 3600, 7211);
  TEST_ASSERT_FALSE(clock.ready(utc - 3600, 7211));
}

void managed_identity_lease_and_wifi_retry_wrap() {
  char id[13];
  format_efuse_mac(0x060504030201ULL, id);
  TEST_ASSERT_EQUAL_STRING("010203040506", id);
  ManagedWifiRetry retry;
  const uint32_t start = UINT32_MAX - 1000;
  TEST_ASSERT_FALSE(retry.due(start, false));
  TEST_ASSERT_FALSE(retry.due(start + 29999u, false));
  TEST_ASSERT_TRUE(retry.due(start + 30000u, false));
  TEST_ASSERT_FALSE(retry.due(start + 30001u, true));
  TEST_ASSERT_FALSE(retry.due(start + 30002u, false));
  ManagedProfile parsed;
  ManagedLease lease;
  TEST_ASSERT_TRUE(parse_managed_profile(profile, std::strlen(profile), parsed));
  TEST_ASSERT_TRUE(accept_managed_profile(lease, parsed, start));
  observe_managed_time(lease, start + 120000u);
  TEST_ASSERT_FALSE(managed_status_enabled(lease, kFeatureFreeze, start));
  TEST_ASSERT_FALSE(lease.fetched_this_boot);
}
}  // namespace managed_cases
