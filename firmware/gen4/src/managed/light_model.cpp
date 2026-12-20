#include "light_model.h"

#include <ArduinoJson.h>
#include <cstring>

namespace gen4 {
namespace {
constexpr uint64_t kMaxRevision = UINT64_C(9007199254740991);

bool copy_text(JsonVariantConst value, char* target, size_t capacity) {
  if (!value.is<const char*>()) return false;
  const char* text = value.as<const char*>();
  const size_t length = std::strlen(text);
  if (!length || length >= capacity) return false;
  for (size_t i = 0; i < length; ++i)
    if (static_cast<unsigned char>(text[i]) < 32) return false;
  std::memcpy(target, text, length + 1);
  return true;
}

bool utc_time(const char* value) {
  if (!value) return false;
  const size_t length = std::strlen(value);
  if (length != 20 && length != 25) return false;
  for (size_t i = 0; i < 19; ++i) {
    const char expected = i == 4 || i == 7 ? '-' : i == 10 ? 'T' :
                          i == 13 || i == 16 ? ':' : 0;
    if (expected ? value[i] != expected : value[i] < '0' || value[i] > '9')
      return false;
  }
  return length == 20 ? value[19] == 'Z' : std::strcmp(value + 19, "+00:00") == 0;
}
}  // namespace

bool parse_light_status(const char* json, size_t length, LightStatus& out) {
  out = {};
  if (!json || !length || length > 4096) return false;
  JsonDocument doc;
  if (deserializeJson(doc, json, length) || !doc.is<JsonObject>() ||
      !doc["capability"].is<const char*>() ||
      std::strcmp(doc["capability"].as<const char*>(), "independent_light_v1") != 0 ||
      !doc["revision"].is<uint64_t>() || !doc["desired_on"].is<bool>() ||
      !doc["remaining_seconds"].is<uint32_t>() ||
      !doc["manual_remaining_seconds"].is<uint32_t>()) return false;
  const uint64_t revision = doc["revision"].as<uint64_t>();
  if (revision > kMaxRevision) return false;
  const char* mode = doc["mode"].as<const char*>();
  if (!mode) return false;
  if (std::strcmp(mode, "AUTO") == 0) out.mode = LightMode::Auto;
  else if (std::strcmp(mode, "MANUAL_ON") == 0) out.mode = LightMode::ManualOn;
  else if (std::strcmp(mode, "MANUAL_OFF") == 0) out.mode = LightMode::ManualOff;
  else return false;
  if (!copy_text(doc["health"], out.health, sizeof(out.health)) ||
      !copy_text(doc["reason"], out.reason, sizeof(out.reason))) return false;
  if (std::strcmp(out.health, "OK") != 0 &&
      std::strcmp(out.health, "FAULT") != 0 &&
      std::strcmp(out.health, "UNAVAILABLE") != 0) return false;
  if (!utc_time(doc["observed_at"].as<const char*>()) ||
      doc["remaining_seconds"].as<uint32_t>() > 7200 ||
      doc["manual_remaining_seconds"].as<uint32_t>() > 7200) return false;
  if (doc["gpio_on"].is<bool>()) out.gpio_on = doc["gpio_on"].as<bool>() ? 1 : 0;
  else if (!doc["gpio_on"].isNull()) return false;
  out.revision = revision;
  out.desired_on = doc["desired_on"].as<bool>();
  out.remaining_seconds = doc["remaining_seconds"].as<uint32_t>();
  out.manual_remaining_seconds = doc["manual_remaining_seconds"].as<uint32_t>();
  out.valid = true;
  return true;
}

}  // namespace gen4
