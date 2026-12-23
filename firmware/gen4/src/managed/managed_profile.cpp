#include "managed_profile.h"

#include <ArduinoJson.h>
#include <cstring>
#include "roon_model.h"

namespace gen4 {
namespace {
constexpr size_t kMaxProfileBytes = 2048;
const char* const kFields[] = {"schema_version", "revision", "lease_seconds", "room",
                               "features", "action_features", "roon_zone_id", "blocked",
                               "roon_zone_ids", "roon_zone_labels"};

bool unique_top_keys(const char* json, size_t length) {
  bool seen[10]{};
  unsigned depth = 0;
  bool quoted = false;
  bool escaped = false;
  size_t start = 0;
  bool started = false;
  for (size_t i = 0; i < length; ++i) {
    const char c = json[i];
    if (!quoted && depth == 0) {
      if (c == ' ' || c == '\t' || c == '\r' || c == '\n') continue;
      if (started || c != '{') return false;
      started = true;
    }
    if (quoted) {
      if (escaped) { escaped = false; continue; }
      if (c == '\\') { escaped = true; continue; }
      if (c != '"') continue;
      quoted = false;
      if (depth != 1) continue;
      size_t after = i + 1;
      while (after < length && (json[after] == ' ' || json[after] == '\n' ||
                                json[after] == '\r' || json[after] == '\t')) ++after;
      if (after >= length || json[after] != ':') continue;
      const size_t size = i - start;
      bool known = false;
      for (size_t field = 0; field < 10; ++field) {
        if (std::strlen(kFields[field]) != size ||
            std::memcmp(json + start, kFields[field], size) != 0) continue;
        if (seen[field]) return false;
        seen[field] = true;
        known = true;
        break;
      }
      if (!known) return false;
      continue;
    }
    if (c == '"') { quoted = true; start = i + 1; }
    else if (c == '{' || c == '[') ++depth;
    else if (c == '}' || c == ']') { if (!depth) return false; --depth; }
  }
  if (quoted || depth != 0) return false;
  for (size_t field = 0; field < 8; ++field) if (!seen[field]) return false;
  return true;
}

bool copy_room(JsonVariantConst value, char* out, size_t capacity) {
  if (!value.is<const char*>()) return false;
  const char* source = value.as<const char*>();
  const size_t length = std::strlen(source);
  if (length >= capacity) return false;
  for (size_t i = 0; i < length; ++i)
    if (static_cast<unsigned char>(source[i]) < 32 || source[i] == 127) return false;
  std::memcpy(out, source, length + 1);
  return true;
}

bool parse_features(JsonVariantConst value, uint8_t& bits) {
  if (!value.is<JsonArrayConst>()) return false;
  const JsonArrayConst entries = value.as<JsonArrayConst>();
  if (entries.size() > 3) return false;
  for (JsonVariantConst item : entries) {
    if (!item.is<const char*>()) return false;
    const char* name = item.as<const char*>();
    uint8_t bit = 0;
    if (std::strcmp(name, "light") == 0) bit = kFeatureLight;
    else if (std::strcmp(name, "roon") == 0) bit = kFeatureRoon;
    else if (std::strcmp(name, "freeze") == 0) bit = kFeatureFreeze;
    else return false;
    if (bits & bit) return false;
    bits |= bit;
  }
  return true;
}
bool parse_blocked(JsonVariantConst value, uint8_t& bits) {
  if (!value.is<JsonObjectConst>()) return false;
  const JsonObjectConst entries = value.as<JsonObjectConst>();
  if (entries.size() > 3) return false;
  for (JsonPairConst entry : entries) {
    const char* name = entry.key().c_str();
    uint8_t bit = 0;
    if (std::strcmp(name, "light") == 0) bit = kFeatureLight;
    else if (std::strcmp(name, "roon") == 0) bit = kFeatureRoon;
    else if (std::strcmp(name, "freeze") == 0) bit = kFeatureFreeze;
    else return false;
    if ((bits & bit) || !entry.value().is<const char*>() ||
        std::strcmp(entry.value().as<const char*>(), "NOT_READY") != 0) return false;
    bits |= bit;
  }
  return true;
}
}  // namespace

bool parse_managed_profile(const char* json, size_t length, ManagedProfile& out) {
  if (!json || !length || length > kMaxProfileBytes ||
      !unique_top_keys(json, length)) return false;
  JsonDocument doc;
  if (deserializeJson(doc, json, length) || !doc.is<JsonObject>() ||
      !doc["schema_version"].is<int>() ||
      (doc["schema_version"].as<int>() != 1 && doc["schema_version"].as<int>() != 2) ||
      !doc["lease_seconds"].is<int>() || doc["lease_seconds"].as<int>() != 120 ||
      !doc["revision"].is<uint64_t>() || !doc["blocked"].is<JsonObject>()) return false;
  ManagedProfile next{};
  next.revision = doc["revision"].as<uint64_t>();
  if (!next.revision || !copy_room(doc["room"], next.room, sizeof(next.room)) ||
      !parse_features(doc["features"], next.features) ||
      !doc["action_features"].is<JsonArrayConst>() || doc["action_features"].size() != 0 ||
      !parse_blocked(doc["blocked"], next.blocked_features) ||
      (next.features & next.blocked_features) ||
      (!next.room[0] && (next.features || next.blocked_features)))
    return false;
  if ((next.features | next.blocked_features) & kFeatureRoon) {
    if (!doc["roon_zone_id"].is<const char*>()) return false;
    const char* zone = doc["roon_zone_id"].as<const char*>();
    if (!valid_roon_zone_id(zone)) return false;
    std::strcpy(next.roon_zone_id, zone);
  } else if (!doc["roon_zone_id"].isNull()) return false;
  if (doc["schema_version"].as<int>() == 2) {
    if (!next.roon_zone_id[0] || !doc["roon_zone_ids"].is<JsonArrayConst>() ||
        !doc["roon_zone_labels"].is<JsonArrayConst>()) return false;
    const JsonArrayConst ids = doc["roon_zone_ids"].as<JsonArrayConst>();
    const JsonArrayConst labels = doc["roon_zone_labels"].as<JsonArrayConst>();
    if (ids.size() != 2 || labels.size() != 2) return false;
    for (size_t i = 0; i < 2; ++i) {
      if (!ids[i].is<const char*>() || !labels[i].is<const char*>()) return false;
      const char* id = ids[i].as<const char*>();
      const char* label = labels[i].as<const char*>();
      const size_t label_size = std::strlen(label);
      if (!valid_roon_zone_id(id) || !label_size || label_size > 20) return false;
      for (size_t j = 0; j < label_size; ++j)
        if (label[j] < 32 || label[j] > 126) return false;
      std::strcpy(next.roon_zone_ids[i], id);
      std::strcpy(next.roon_zone_labels[i], label);
    }
    if (std::strcmp(next.roon_zone_ids[0], next.roon_zone_id) != 0 ||
        std::strcmp(next.roon_zone_ids[0], next.roon_zone_ids[1]) == 0) return false;
    next.roon_zone_count = 2;
  } else if (!doc["roon_zone_ids"].isNull() || !doc["roon_zone_labels"].isNull()) {
    return false;
  }
  next.lease_ms = 120000;
  out = next;
  return true;
}

bool newer_managed_profile(const ManagedProfile& current, const ManagedProfile& incoming) {
  return incoming.revision != 0 && incoming.revision > current.revision;
}

bool profile_fresh(const ManagedProfile& profile, uint32_t verified_ms,
                   uint32_t now_ms, bool fetched_this_boot) {
  return fetched_this_boot && profile.revision != 0 && profile.lease_ms == 120000 &&
         static_cast<uint32_t>(now_ms - verified_ms) < profile.lease_ms;
}

void observe_managed_time(ManagedLease& lease, uint32_t now_ms) {
  if (lease.profile.revision && lease.profile.lease_ms == 120000 &&
      lease.fetched_this_boot &&
      static_cast<uint32_t>(now_ms - lease.verified_ms) >= lease.profile.lease_ms) {
    lease.fetched_this_boot = false;
  }
}

bool managed_status_enabled(const ManagedLease& lease, uint8_t feature, uint32_t now_ms) {
  return lease.enrolled &&
         profile_fresh(lease.profile, lease.verified_ms, now_ms,
                       lease.fetched_this_boot) &&
         ((lease.profile.features | lease.profile.blocked_features) &
          feature) != 0;
}

bool managed_roon_status_zone(const ManagedLease& lease, uint32_t now_ms,
                              char* out, size_t capacity, uint8_t selected_index) {
  if (!out || !capacity) return false;
  out[0] = '\0';
  if (!lease.enrolled ||
      !profile_fresh(lease.profile, lease.verified_ms, now_ms,
                     lease.fetched_this_boot) ||
      !(lease.profile.features & kFeatureRoon)) return false;
  const char* selected = lease.profile.roon_zone_id;
  if (lease.profile.roon_zone_count == 2) {
    if (selected_index >= 2) return false;
    selected = lease.profile.roon_zone_ids[selected_index];
  } else if (selected_index != 0) return false;
  const size_t length = std::strlen(selected);
  if (!length || length >= capacity ||
      !valid_roon_zone_id(selected)) return false;
  std::memcpy(out, selected, length + 1);
  return true;
}

bool accept_managed_profile(ManagedLease& lease, const ManagedProfile& incoming,
                            uint32_t verified_ms) {
  const bool same_revision = incoming.revision != 0 &&
      incoming.revision == lease.profile.revision;
  const bool same_profile = same_revision &&
      std::strcmp(incoming.room, lease.profile.room) == 0 &&
      std::strcmp(incoming.roon_zone_id, lease.profile.roon_zone_id) == 0 &&
      incoming.roon_zone_count == lease.profile.roon_zone_count &&
      std::memcmp(incoming.roon_zone_ids, lease.profile.roon_zone_ids,
                  sizeof(incoming.roon_zone_ids)) == 0 &&
      std::memcmp(incoming.roon_zone_labels, lease.profile.roon_zone_labels,
                  sizeof(incoming.roon_zone_labels)) == 0 &&
      incoming.features == lease.profile.features &&
      incoming.blocked_features == lease.profile.blocked_features &&
      incoming.lease_ms == lease.profile.lease_ms;
  if ((!newer_managed_profile(lease.profile, incoming) && !same_profile) ||
      incoming.lease_ms != 120000 ||
      (incoming.features & ~kKnownFeatures) ||
      (incoming.blocked_features & ~kKnownFeatures) ||
      (incoming.features & incoming.blocked_features) ||
      (!incoming.room[0] && (incoming.features || incoming.blocked_features)) ||
      (incoming.roon_zone_count != 0 && incoming.roon_zone_count != 2) ||
      (incoming.roon_zone_count == 2 &&
       (std::strcmp(incoming.roon_zone_ids[0], incoming.roon_zone_id) != 0 ||
        std::strcmp(incoming.roon_zone_ids[0], incoming.roon_zone_ids[1]) == 0 ||
        !valid_roon_zone_id(incoming.roon_zone_ids[1]) ||
        !incoming.roon_zone_labels[0][0] || !incoming.roon_zone_labels[1][0])) ||
      (((incoming.features | incoming.blocked_features) & kFeatureRoon) &&
       !valid_roon_zone_id(incoming.roon_zone_id)) ||
      (!((incoming.features | incoming.blocked_features) & kFeatureRoon) &&
       incoming.roon_zone_id[0])) return false;
  lease.profile = incoming;
  lease.verified_ms = verified_ms;
  lease.fetched_this_boot = true;
  lease.enrolled = true;
  return true;
}

void invalidate_managed_lease(ManagedLease& lease) {
  lease.fetched_this_boot = false;
}

void reject_managed_identity(ManagedLease& lease) {
  lease.fetched_this_boot = false;
  lease.enrolled = false;
}

Page managed_page_after_change(Page current, const ManagedProfile& profile) {
  const uint8_t wanted = current == Page::Light ? kFeatureLight :
      current == Page::Roon ? kFeatureRoon :
      current == Page::Freeze ? kFeatureFreeze : 0;
  if (wanted && (profile.features & wanted)) return current;
  if (profile.features & kFeatureLight) return Page::Light;
  if (profile.features & kFeatureRoon) return Page::Roon;
  if (profile.features & kFeatureFreeze) return Page::Freeze;
  return Page::None;
}

}  // namespace gen4
