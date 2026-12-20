#include "roon_model.h"

#include <ArduinoJson.h>
#include <cstring>

namespace gen4 {
namespace {
bool copy_text(JsonVariantConst value, char* out, size_t capacity) {
  if (!value.is<const char*>()) return false;
  const char* source = value.as<const char*>();
  const size_t length = std::strlen(source);
  if (length >= capacity) return false;
  for (size_t i = 0; i < length; ++i)
    if (static_cast<unsigned char>(source[i]) < 32) return false;
  std::memcpy(out, source, length + 1);
  return true;
}
}  // namespace

bool valid_roon_zone_id(const char* id) {
  if (!id) return false;
  const size_t length = std::strlen(id);
  if (!length || length > 96) return false;
  for (size_t i = 0; i < length; ++i) {
    const char c = id[i];
    if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
          (c >= '0' && c <= '9') || c == '_' || c == '.' ||
          c == ':' || c == '-')) return false;
  }
  return true;
}

bool parse_roon_now_playing(const char* json, size_t length,
                            const char* expected_zone, RoonNowPlaying& out) {
  out = {};
  if (!json || !valid_roon_zone_id(expected_zone) || !length || length > 4096) return false;
  JsonDocument doc;
  if (deserializeJson(doc, json, length) || !doc.is<JsonObject>() ||
      !doc["is_playing"].is<bool>()) return false;
  const char* zone = doc["zone_id"].as<const char*>();
  if (!zone || std::strcmp(zone, expected_zone) != 0 ||
      !copy_text(doc["line1"], out.line1, sizeof(out.line1)) ||
      !copy_text(doc["line2"], out.line2, sizeof(out.line2))) return false;
  out.playing = doc["is_playing"].as<bool>();
  return true;
}

}  // namespace gen4
