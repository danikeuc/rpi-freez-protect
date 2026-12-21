#if !GEN4_MANAGED || !GEN4_TOUCH || GEN4_TEST_HUB || GEN4_OFFLINE_BENCH || GEN4_NETWORK_BENCH
#error Managed display requires the dedicated status-only CT target
#endif

#include <Arduino.h>
#include <WiFi.h>
#include "managed_transport.h"
#include <gfx4desp32_gen4_ESP32_28CT.h>
#include <atomic>
#include <cstring>
#include "device_identity.h"
#include "managed_display.h"
#include "managed_wifi_retry.h"
#include "tap_gesture.h"

namespace {
using namespace gen4;
gfx4desp32_gen4_ESP32_28CT display;
TouchReader<TwoWire> touch(Wire);
uint8_t touch_address = 0;
TapGesture tap;
Connectivity binding;
ManagedDisplay session;
DisplaySnapshot shown;
std::atomic<uint32_t> generation{0};
std::atomic<uint8_t> selected_zone{0};
Page page = Page::None;
QueueHandle_t snapshots = nullptr;
bool configured = false;
bool worker_ready = false;

void worker(void*) {
  for (;;) {
    const uint32_t link = generation.load();
    BoundTransport io(generation, link, binding.manager.ca_pem);
    session.poll(binding, link, selected_zone.load(), io);
    xQueueOverwrite(snapshots, &session.snapshot());
    vTaskDelay(pdMS_TO_TICKS(1000));
  }
}

void text(int x, int y, const char* value, int size = 1) {
  display.TextSize(size);
  display.TextColor(0xFFFF, 0x0841);
  display.MoveTo(x, y);
  display.print(value);
}

bool online_lease(uint32_t now) {
  return WiFi.status() == WL_CONNECTED && shown.generation == generation.load() &&
         profile_fresh(shown.lease.profile, shown.lease.verified_ms, now,
                       shown.lease.fetched_this_boot);
}

void render(uint32_t now) {
  const ManagedProfile& profile = shown.lease.profile;
  display.Cls(0x0841);
  text(12, 12, profile.room[0] ? profile.room : "GEN4", 2);
  text(12, 44, "SAMO PRIKAZ");
  if (!configured || !worker_ready || !online_lease(now)) {
    text(12, 88, !configured ? "NI NASTAVLJEN" : !worker_ready ? "NAPAKA ZAGONA" :
         WiFi.status() != WL_CONNECTED ? "NI POVEZAVE" : "PROFIL NI SVEZ");
    char identity[13];
    format_efuse_mac(ESP.getEfuseMac(), identity);
    text(12, 120, identity);
    return;
  }
  char line[48];
  snprintf(line, sizeof(line), "PROFIL: %llu", static_cast<unsigned long long>(profile.revision));
  text(12, 64, line);
  const char* unavailable = "STANJE NI NA VOLJO";
  if (page == Page::Freeze) {
    now = millis();
    if (shown.freeze_valid && online_lease(now) && hub_time::ready() &&
        observation_fresh(shown.freeze, shown.freeze_ms, now)) {
      text(12, 100, shown.freeze.command == Command::Drain ? "UKAZ: DRAIN" : "UKAZ: SUPPLY", 2);
      int seconds = shown.freeze.remaining_seconds - int((now - shown.freeze_ms) / 1000);
      snprintf(line, sizeof(line), "Preostalo %d s", seconds > 0 ? seconds : 0);
      text(12, 134, line);
    } else text(12, 100, unavailable);
    text(12, 228, "Polozaj ventilov ni merjen.");
  } else if (page == Page::Light) {
    if (shown.light_valid && uint32_t(now - shown.light_ms) < kStaleMs) {
      text(12, 100, shown.light.desired_on ? "ZAHTEVA: ON" : "ZAHTEVA: OFF", 2);
      text(12, 134, shown.light.health);
    } else text(12, 100, unavailable);
  } else if (page == Page::Roon) {
    const char* zone = profile.roon_zone_count ? profile.roon_zone_ids[selected_zone.load()] :
                                                 profile.roon_zone_id;
    if (shown.roon_valid && std::strcmp(zone, shown.zone) == 0 &&
        uint32_t(now - shown.roon_ms) < kStaleMs) {
      text(12, 100, shown.roon.line1);
      text(12, 128, shown.roon.line2);
      text(12, 155, shown.roon.playing ? "PREDVAJA" : "USTAVLJENO");
    } else text(12, 100, unavailable);
    for (unsigned i = 0; i < profile.roon_zone_count; ++i)
      text(12 + i * 110, 186, profile.roon_zone_labels[i]);
  } else text(12, 100, profile.blocked_features ? "STORITVE NISO PRIPRAVLJENE" : "NI AKTIVNIH STRANI");

  int left = 12;
  for (Page next : {Page::Light, Page::Roon, Page::Freeze}) {
    if (managed_page_after_change(next, profile) != next) continue;
    display.RectangleFilled(left, 274, left + 66, 310, next == page ? 0x032C : 0x124A);
    text(left + 6, 286, next == Page::Light ? "LUC" : next == Page::Roon ? "ROON" : "TUS");
    left += 72;
  }
}
}  // namespace

void setup() {
  display.begin();
  display.Orientation(PORTRAIT);
  display.Font(1);
  display.BacklightOn(true);
  display.touch_Set(TOUCH_ENABLE);
  Wire.setTimeOut(20);
  if (display.t_controller == 0) touch_address = 0x38;
  else for (uint8_t address : {uint8_t(0x5d), uint8_t(0x14)}) {
    Wire.beginTransmission(address);
    if (Wire.endTransmission() == 0) { touch_address = address; break; }
  }
  configured = load_provisioning(binding);
  if (configured) {
    WiFi.persistent(false);
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(true);
    WiFi.onEvent([](WiFiEvent_t event, WiFiEventInfo_t) {
      if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) ++generation;
    });
    WiFi.begin(binding.wifi_ssid, binding.wifi_password);
    hub_time::begin();
    snapshots = xQueueCreate(1, sizeof(DisplaySnapshot));
    worker_ready = snapshots && xTaskCreate(worker, "managed-status", 16384, nullptr, 1, nullptr) == pdPASS;
  }
  render(millis());
}

void loop() {
  static ManagedWifiRetry retry;
  static uint32_t last_render = 0;
  if (configured && retry.due(millis(), WiFi.status() == WL_CONNECTED)) WiFi.reconnect();
  const auto previous_revision = shown.lease.profile.revision;
  const auto previous_link = shown.generation;
  bool changed = worker_ready && xQueueReceive(snapshots, &shown, 0) == pdTRUE;
  if (changed && (previous_revision != shown.lease.profile.revision || previous_link != shown.generation)) {
    tap = TapGesture{};
    selected_zone = 0;
  }
  const uint32_t now = millis();
  observe_managed_time(shown.lease, now);
  if (shown.freeze_valid &&
      (!online_lease(now) || !hub_time::ready() ||
       !observation_fresh(shown.freeze, shown.freeze_ms, now))) {
    shown.freeze_valid = false;
    changed = true;
  }
  page = managed_page_after_change(page, shown.lease.profile);
  if (online_lease(now)) {
    const TouchSample sample = touch.read(display.t_controller, touch_address);
    int x, y;
    if (tap.update(sample.state, sample.x, sample.y, now, x, y)) {
      uint8_t index = selected_zone.load();
      select_managed_view(shown.lease, now, x, y, page, index);
      selected_zone = index;
      changed = true;
    }
  } else tap = TapGesture{};
  if (changed || uint32_t(now - last_render) >= 1000) {
    render(now);
    last_render = now;
  }
  delay(10);
}
