// Linux only. Same TLS, request, parsing, managed dispatch and paint code as the images.
#include "hub_clock.h"
#include "hub_exchange.h"
#include "hub_tls.h"
#include "device_identity.h"
#include "managed_local.h"
#include <arpa/inet.h>
#include <sys/socket.h>
#include <unistd.h>
#include <atomic>
#include <cerrno>
#include <chrono>
#include <fstream>
#include <iostream>
#include <iterator>

namespace {
using namespace gen4;
uint32_t ticks() {
  using namespace std::chrono;
  return uint32_t(duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count());
}

struct LocalWire {
  int fd = -1;
  int port = 0;
  bool synced = true;
  int offset = 0;
  HubClock clock;

  bool valid() const { return synced && clock.ready(utc(), 10); }
  time_t utc() const { return time(nullptr) + offset; }
  uint32_t now() const { return ticks(); }
  void idle() const { usleep(1000); }
  bool connect(uint32_t) {
    fd = ::socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return false;
    sockaddr_in peer{};
    peer.sin_family = AF_INET;
    peer.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    peer.sin_port = htons(uint16_t(port));
    return ::connect(fd, reinterpret_cast<sockaddr*>(&peer), sizeof(peer)) == 0;
  }
  static int result(int n) {
    if (n >= 0) return n;
    return errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR ? -1 : -2;
  }
  int write(const unsigned char* data, size_t size) {
    return result(::send(fd, data, size, MSG_DONTWAIT | MSG_NOSIGNAL));
  }
  int receive(unsigned char* data, size_t size) {
    return result(::recv(fd, data, size, MSG_DONTWAIT));
  }
  void stop() { if (fd >= 0) ::close(fd); fd = -1; }
};

struct FakeLcd {
  std::string frame;
  void Cls(int) { frame.clear(); }
  void TextSize(int) {}
  void TextColor(int, int) {}
  void MoveTo(int, int) {}
  void RectangleFilled(int, int, int, int, int) {}
  void print(const char* line) { frame += std::string(line) + "|"; }
} display;
enum { WL_CONNECTED };
struct { int status() const { return WL_CONNECTED; } } WiFi;
struct { uint64_t getEfuseMac() const { return 0; } } ESP;
bool configured = true, worker_ready = true;
uint32_t paint_at;
uint32_t millis() { return paint_at; }
namespace hub_time {
bool good;
bool ready() { return good; }
}
namespace ordinary {
Model model;
uint32_t ui_generation = 1;
std::atomic<uint32_t> connection_generation{1};
int action_result = 0;
#include "ordinary.inc"
}
namespace managed {
DisplaySnapshot shown;
std::atomic<uint32_t> generation{1};
std::atomic<uint8_t> selected_zone{0};
Page page = Page::Freeze;
#include "managed.inc"
}
}  // namespace

int main(int argc, char** argv) {
  if (argc != 6) return 2;
  LocalWire wire;
  wire.port = std::atoi(argv[1]);
  if (wire.port < 1024 || wire.port > 65535) return 3;
  const std::string mode(argv[5]);
  if (mode == "early") wire.offset = -7 * 86400;
  if (mode == "late") wire.offset = 7 * 86400;
  if (mode != "unsynced") wire.clock.sync(wire.utc(), 10);
  std::ifstream file(argv[4]);
  const std::string ca((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
  std::string token;
  if (!std::getline(std::cin, token) || !observation_token(token.c_str())) return 4;
  const std::string authority = "10.0.0.2:" + std::to_string(wire.port);
  HubEndpoint endpoint;
  if (!parse_hub_endpoint(("https://" + authority).c_str(), endpoint)) return 5;
  HubTls<LocalWire> socket(wire, endpoint.host, ca.c_str());
  const bool use_managed = std::string(argv[3]) == "managed";
  uint32_t started = 0;
  Status status{};
  bool accepted;
  if (use_managed) {
    Connectivity b{};
    std::strcpy(b.manager.url, "https://10.0.0.1:8443");
    std::strcpy(b.manager.ca_pem, "-----BEGIN CERTIFICATE-----\nfixture\n-----END CERTIFICATE-----");
    std::strcpy(b.manager.credential, "fixture");
    std::strcpy(b.pi_status.url, ("https://" + authority).c_str());
    std::strcpy(b.pi_status.token, token.c_str());
    ManagedLocal<HubTls<LocalWire>> test(socket, wire.port, argv[2]);
    ManagedDisplay session;
    session.poll(b, 1, 0, test);
    managed::shown = session.snapshot();
    accepted = managed::shown.freeze_valid;
    started = managed::shown.freeze_ms;
    status = managed::shown.freeze;
    if (test.bad || test.calls != 1 || test.profiles != 1 || test.reports != int(accepted)) return 6;
  } else {
    char body[4097];
    size_t length = 0;
    accepted = hub_exchange(socket, Action::None, authority.c_str(), token.c_str(),
                            body, sizeof(body), length, started, argv[2]) &&
               parse_observation(body, length, argv[2], status) &&
               observation_fresh(status, started, ticks());
    ordinary::model.accept(status, accepted, started, 0);
  }
  if (wire.fd != -1 || status.may_start) return 7;
  hub_time::good = wire.valid() && mode != "clock-lost";
  paint_at = mode == "expired-at-paint" ? started + status.valid_for_ms : ticks();
  if (use_managed) managed::render(paint_at);
  else ordinary::render();
  std::cout << display.frame << "\n";
  return 0;
}
