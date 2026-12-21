#pragma once

#include "http_exchange.h"
#include "light_model.h"
#include "model.h"
#include "observation.h"
#include "provisioning_store.h"
#include "roon_model.h"

namespace gen4 {

// Only the network worker owns this session. The adapter carries complete,
// already-built HTTP requests to a fixed binding within one Wi-Fi generation.
enum class Destination { ManagerTls, HubTls, LocalHttp };

class ManagedIo {
 public:
  virtual uint32_t now() const = 0;
  virtual bool live() const = 0;
  virtual uint32_t random_word() = 0;
  virtual bool exchange(Destination dest, const char* host, uint16_t port, const char* request,
                        char* body, size_t capacity, size_t& length) = 0;
  virtual ~ManagedIo() = default;
};

struct DisplaySnapshot {
  ManagedLease lease{};
  uint32_t generation = 0;
  Status freeze{};
  LightStatus light{};
  RoonNowPlaying roon{};
  char zone[97]{};
  uint32_t freeze_ms = 0, light_ms = 0, roon_ms = 0;
  bool freeze_valid = false, light_valid = false, roon_valid = false;
};

class ManagedDisplay {
 public:
  void poll(const Connectivity& binding, uint32_t generation, uint8_t zone_index, ManagedIo& io);
  const DisplaySnapshot& snapshot() const { return view_; }

 private:
  DisplaySnapshot view_{};
  uint32_t profile_attempt_ms_ = 0;
  bool attempted_ = false;
  struct ReportTimer { bool attempted = false; uint32_t at = 0; };
  ReportTimer freeze_timer_, light_timer_;
  void report(const ManagerConnection& manager, const ManagerEndpoint& endpoint,
              uint8_t feature, uint32_t observed, ReportTimer& timer, ManagedIo& io);
};

// The only managed touch targets select a page or a Roon zone for display.
void select_managed_view(const ManagedLease& lease, uint32_t now, int x, int y,
                         Page& page, uint8_t& zone_index);
}  // namespace gen4
