#pragma once
#include "Arduino.h"
// All exported pixels are read from TFT_eSPI's sprite memory; no hardware bus.
constexpr int SPI_MODE0=0,SPI_MODE3=3;
struct SPISettings { SPISettings(unsigned,int,int) {} };
struct SPIClass {
  void begin() {}
  void setFrequency(unsigned) {}
  void end() {}
  void beginTransaction(SPISettings) {}
  void endTransaction() {}
  uint8_t transfer(uint8_t) {return 0;}
  uint16_t transfer16(uint16_t) {return 0;}
};
inline SPIClass SPI;
