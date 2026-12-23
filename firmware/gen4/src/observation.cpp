#include "observation.h"
#include <ArduinoJson.h>

namespace gen4 {
namespace {
bool digit(char c) { return c >= '0' && c <= '9'; }
bool letter(char c) { return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z'); }

bool valid_authority(const char* p) {
  if (!p || std::strlen(p) > 253) return false;
  for (;;) {
    const char* label = p;
    if (!letter(*p) && !digit(*p)) return false;
    while (letter(*p) || digit(*p) || *p == '-') ++p;
    if (p - label > 63 || p[-1] == '-') return false;
    if (*p != '.') break;
    ++p;
  }
  if (!*p) return true;
  if (*p++ != ':' || !digit(*p)) return false;
  unsigned port = 0;
  const char* start = p;
  while (digit(*p)) {
    port = port * 10 + unsigned(*p++ - '0');
    if (p - start > 5 || port > 65535) return false;
  }
  return port && !*p;
}

// ArduinoJson decodes the strings and types. Check the flat wire grammar first:
// a DOM alone loses duplicate members and can ignore trailing bytes.
class Frame {
 public:
  Frame(const char* p, size_t size) : p_(p), end_(p + size) {}
  bool complete() {
    if (!take('{')) return false;
    for (unsigned field = 0; field < 10; ++field) {
      if ((field && !take(',')) || !string() || !take(':')) return false;
      space();
      if (p_ == end_) return false;
      if (*p_ == '"') {
        if (!string()) return false;
      } else if (*p_ == 'f' && end_ - p_ >= 5 && std::memcmp(p_, "false", 5) == 0) {
        p_ += 5;
      } else {
        if (!digit(*p_)) return false;
        if (*p_++ != '0') while (p_ != end_ && digit(*p_)) ++p_;
      }
    }
    if (!take('}')) return false;
    space();
    return p_ == end_;
  }
 private:
  const char* p_;
  const char* end_;
  void space() {
    while (p_ != end_ && (*p_ == ' ' || *p_ == '\n' || *p_ == '\r' || *p_ == '\t')) ++p_;
  }
  bool take(char c) {
    space();
    if (p_ == end_ || *p_ != c) return false;
    ++p_;
    return true;
  }
  bool hex_quad(unsigned& value) {
    if (end_ - p_ < 4) return false;
    value = 0;
    for (int i = 0; i < 4; ++i) {
      const char c = *p_++;
      value *= 16;
      if (digit(c)) value += c - '0';
      else if (c >= 'a' && c <= 'f') value += c - 'a' + 10;
      else if (c >= 'A' && c <= 'F') value += c - 'A' + 10;
      else return false;
    }
    return true;
  }
  bool unicode_escape() {
    unsigned unit;
    if (!hex_quad(unit) || unit == 0) return false;
    if (unit < 0xd800 || unit > 0xdfff) return true;
    if (unit >= 0xdc00 || end_ - p_ < 6 || std::memcmp(p_, "\\u", 2) != 0) return false;
    p_ += 2;
    return hex_quad(unit) && unit >= 0xdc00 && unit <= 0xdfff;
  }
  bool utf8(unsigned char lead) {
    if (lead < 0xc2 || lead > 0xf4) return false;
    const unsigned count = lead < 0xe0 ? 1 : lead < 0xf0 ? 2 : 3;
    if (end_ - p_ < count) return false;
    const unsigned char next = *p_;
    if ((lead == 0xe0 && next < 0xa0) || (lead == 0xed && next >= 0xa0) ||
        (lead == 0xf0 && next < 0x90) || (lead == 0xf4 && next >= 0x90)) return false;
    for (unsigned i = 0; i < count; ++i)
      if ((static_cast<unsigned char>(*p_++) & 0xc0) != 0x80) return false;
    return true;
  }
  bool string() {
    if (!take('"')) return false;
    while (p_ != end_) {
      const unsigned char c = *p_++;
      if (c == '"') return true;
      if (c < 32) return false;
      if (c >= 0x80 && !utf8(c)) return false;
      if (c != '\\') continue;
      if (p_ == end_ || !*p_) return false;
      const char escape = *p_++;
      if (std::strchr("\"\\/bfnrt", escape)) continue;
      if (escape != 'u' || !unicode_escape()) return false;
    }
    return false;
  }
};
}  // namespace

bool build_observation_request(const char* authority, const char* token, const char* request_id,
                               char* out, size_t capacity) {
  if (!out || !capacity) return false;
  out[0] = 0;
  if (!valid_authority(authority) || !observation_token(token) ||
      !observation_hex(request_id, 16)) return false;
  const int count = std::snprintf(out, capacity,
      "GET /api/v1/display/observation HTTP/1.0\r\nHost: %s\r\nX-Gen4-Token: %s\r\n"
      "X-Gen4-Request: %s\r\nCache-Control: no-store\r\nAccept: application/json\r\n"
      "Connection: close\r\n\r\n", authority, token, request_id);
  if (count > 0 && size_t(count) < capacity) return true;
  out[0] = 0;
  return false;
}

bool parse_observation(const char* body, size_t length, const char* request_id, Status& out) {
  out = {};
  if (!body || !length || length > 4096 || !observation_hex(request_id, 16) ||
      !Frame(body, length).complete()) return false;
  JsonDocument doc;
  if (deserializeJson(doc, body, length) || doc.size() != 10 ||
      !doc["request_id"].is<const char*>() || doc["request_id"] != request_id ||
      !doc["action_enabled"].is<bool>() || doc["action_enabled"].as<bool>() ||
      !doc["valid_for_ms"].is<uint32_t>() || !doc["decision_age_ms"].is<uint32_t>() ||
      !doc["remaining_seconds"].is<int>()) return false;
  const char* state = doc["state"] | "";
  const char* reason = doc["reason"] | "";
  if (!*state || !*reason || std::strcmp(state, "FAULT") == 0) return false;
  Status next;
  next.manual = doc["mode"] == "manual_timed";
  if (!next.manual && doc["mode"] != "safe_drain" && doc["mode"] != "automatic" &&
      doc["mode"] != "weather_assisted") return false;
  if (doc["command"] == "SUPPLY") next.command = Command::Supply;
  else if (doc["command"] == "DRAIN") next.command = Command::Drain;
  else return false;
  next.remaining_seconds = doc["remaining_seconds"].as<int>();
  next.valid_for_ms = doc["valid_for_ms"].as<uint32_t>();
  next.decision_age_ms = doc["decision_age_ms"].as<uint32_t>();
  const bool timed = doc["action"] == "CLOSE_NOW";
  // Validate the wire state, not the policy that selected it. Never show a
  // contradictory observation (for example MANUAL_DRAIN with SUPPLY).
  const bool automatic = doc["mode"] == "automatic";
  const bool weather = doc["mode"] == "weather_assisted";
  if (timed) {
    if (doc["state"] != "TIMED_SHOWER" || doc["mode"] == "safe_drain") return false;
  } else if (next.command == Command::Supply) {
    if (!(automatic && doc["state"] == "NORMAL") &&
        !(weather && doc["state"] == "AUTO_SUPPLY")) return false;
  } else {
    const char* idle = automatic ? "FROST_PROTECTION" :
                       (next.manual || weather) ? "MANUAL_DRAIN" : "SAFE_DRAIN";
    if (doc["state"] != idle) return false;
  }
  if ((!timed && doc["action"] != "TIMED_SHOWER") ||
      next.remaining_seconds > (next.manual ? 600 : 1800) ||
      (timed && (next.command != Command::Supply || !next.remaining_seconds ||
                 next.valid_for_ms > uint32_t(next.remaining_seconds) * 1000)) ||
      (!timed && next.remaining_seconds != 0) || !observation_fresh(next, 0, 0)) return false;
  out = next;
  return true;
}
}  // namespace gen4
