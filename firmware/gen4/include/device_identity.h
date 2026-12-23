#pragma once

#include <cstdint>

namespace gen4 {

// Arduino's ESP.getEfuseMac() packs the six eFuse bytes into a little-endian
// uint64_t. Print the bytes in their stored order to match the ROM MAC and
// the Windows USB enrollment identity check.
inline void format_efuse_mac(uint64_t packed, char out[13]) {
  constexpr char hex[] = "0123456789abcdef";
  for (unsigned index = 0; index < 6; ++index) {
    const uint8_t byte = static_cast<uint8_t>(packed >> (index * 8));
    out[index * 2] = hex[byte >> 4];
    out[index * 2 + 1] = hex[byte & 0x0f];
  }
  out[12] = '\0';
}

}  // namespace gen4
