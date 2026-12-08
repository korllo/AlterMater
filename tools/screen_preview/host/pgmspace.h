#pragma once
#include <cstdint>
#include <cstring>
#define PROGMEM
#define pgm_read_byte(addr) (*(const uint8_t*)(addr))
#define pgm_read_word(addr) (*(const uint16_t*)(addr))
// TFT_eSPI uses dword reads for flash pointers; desktop pointers can be 64-bit.
inline uintptr_t pgm_read_dword(const void *addr) {
  uintptr_t value;
  std::memcpy(&value, addr, sizeof value);
  return value;
}
