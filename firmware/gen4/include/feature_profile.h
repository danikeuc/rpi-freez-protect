#pragma once

#include <cstdint>

namespace gen4 {

constexpr uint8_t kFeatureLight = 1u << 0;
constexpr uint8_t kFeatureRoon = 1u << 1;
constexpr uint8_t kFeatureFreeze = 1u << 2;
constexpr uint8_t kKnownFeatures = kFeatureLight | kFeatureRoon | kFeatureFreeze;

enum class Page : uint8_t { None, Light, Roon, Freeze };

}  // namespace gen4
