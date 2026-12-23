#pragma once
#include <Arduino.h>
#include <WiFi.h>
#include <NetworkClient.h>
#include <esp_sntp.h>
#include <esp_timer.h>
#include <lwip/sockets.h>
#include <atomic>
#include <cerrno>
#include "hub_clock.h"
#include "hub_tls.h"
#if __has_include("hub_trust.h")
#include "hub_trust.h"
#else
#include "hub_trust.example.h"
#endif

namespace gen4 {
// Included only by the selected firmware entry point. Synchronization is
// independent of the UI and never blocks the networking task.
namespace hub_time {
static portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;
static HubClock clock;

inline int64_t uptime() { return esp_timer_get_time() / 1000000; }
inline void synced(struct timeval* tv) {
  const int64_t at = uptime();
  portENTER_CRITICAL(&lock);
  clock.sync(tv ? tv->tv_sec : 0, at);
  portEXIT_CRITICAL(&lock);
}
inline bool ready() {
  portENTER_CRITICAL(&lock);
  const HubClock copy = clock;
  portEXIT_CRITICAL(&lock);
  return copy.ready(time(nullptr), uptime());
}
inline void begin() {
  unsigned char ip[4];
  if (!private_address(GEN4_TIME_SERVER, ip)) return;
  esp_sntp_set_time_sync_notification_cb(synced);
  configTime(0, 0, GEN4_TIME_SERVER);
}
}  // namespace hub_time

class HubWire {
 public:
  HubWire(const char* host, uint16_t port, const std::atomic<uint32_t>& generation, uint32_t link)
      : host_(host), port_(port), generation_(generation), link_(link) {}
  bool valid() const {
    return generation_.load() == link_ && WiFi.status() == WL_CONNECTED && hub_time::ready();
  }
  bool connect(uint32_t timeout) {
    IPAddress address;
    return valid() && address.fromString(host_) &&
           client_.connect(address, port_, int32_t(timeout)) == 1 && valid();
  }
  int write(const unsigned char* data, size_t size) {
    const int n = ::send(client_.fd(), data, size, MSG_DONTWAIT);
    return n < 0 ? pending_or_error() : n;
  }
  int receive(unsigned char* data, size_t size) {
    const int n = ::recv(client_.fd(), data, size, MSG_DONTWAIT);
    return n < 0 ? pending_or_error() : n;
  }
  uint32_t now() { return millis(); }
  time_t utc() { return time(nullptr); }
  void idle() { vTaskDelay(1); }
  void stop() { client_.stop(); }
 private:
  NetworkClient client_;
  const char* host_;
  uint16_t port_;
  const std::atomic<uint32_t>& generation_;
  uint32_t link_;
  static int pending_or_error() {
    return errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR ? -1 : -2;
  }
};
}  // namespace gen4
