#pragma once

#include <Arduino.h>
#include <WiFi.h>
#include <NetworkClientSecure.h>
#include <atomic>
#include <esp_random.h>
#include "managed_display.h"

namespace gen4 {
class SessionSocket {
 public:
  SessionSocket(NetworkClient& client, const char* host, uint16_t port,
                const std::atomic<uint32_t>& generation, uint32_t link)
      : client_(client), host_(host), port_(port), generation_(generation), link_(link) {}
  bool live() const { return generation_.load() == link_ && WiFi.status() == WL_CONNECTED; }
  bool connect(uint32_t timeout) {
    return live() && client_.connect(host_, port_, int32_t(timeout)) == 1 && live();
  }
  int send(const char* data, size_t size) {
    if (!live()) return -2;
    const size_t count = client_.write(reinterpret_cast<const uint8_t*>(data), size);
    return count ? int(count) : client_.connected() ? -1 : -2;
  }
  int read() {
    if (!live()) return -2;
    if (client_.available() <= 0) return client_.connected() ? -1 : -2;
    return client_.read();
  }
  uint32_t now() { return millis(); }
  void idle() { vTaskDelay(1); }
  void stop() { client_.stop(); }
 private:
  NetworkClient& client_;
  const char* host_;
  uint16_t port_;
  const std::atomic<uint32_t>& generation_;
  uint32_t link_;
};

class BoundTransport : public ManagedIo {
 public:
  BoundTransport(const std::atomic<uint32_t>& generation, uint32_t link, const char* ca)
      : generation_(generation), link_(link), ca_(ca) {}
  uint32_t now() const override { return millis(); }
  uint32_t random_word() override { return esp_random(); }
  bool live() const override { return link_ == generation_.load() && WiFi.status() == WL_CONNECTED; }
  bool exchange(bool tls, const char* host, uint16_t port, const char* request,
                char* body, size_t capacity, size_t& length, bool observation) override {
    uint32_t started;
    if (tls) {
      NetworkClientSecure client;
      client.setCACert(ca_);
      client.setHandshakeTimeout(1);
      client.setTimeout(1000);
      SessionSocket socket(client, host, port, generation_, link_);
      return http_exchange(socket, request, body, capacity, length, started) && live();
    }
    NetworkClient client;
    client.setTimeout(1000);
    SessionSocket socket(client, host, port, generation_, link_);
    return http_exchange(socket, request, body, capacity, length, started, observation) && live();
  }
 private:
  const std::atomic<uint32_t>& generation_;
  uint32_t link_;
  const char* ca_;
};

}  // namespace gen4
