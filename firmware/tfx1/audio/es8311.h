#pragma once
/*
 * ES8311 编解码驱动（寄存器层）
 *
 * 序列来源：espressif/esp_codec_dev · device/es8311（Apache-2.0）。
 * 与旧 esp-bsp 的三处关键差异，都踩过：
 *   1. 本机正常播放用 REG0D=0x01（实机 29% 音量验证）
 *   2. 时钟系数 pre_multi=2x / dac_osr=0x20（旧版 1x / 0x10）
 *   3. DAC 静音在 REG31 的 bit5/bit6，复位默认 0xBF 就是"静音"
 *
 * 这个文件只做"写对寄存器"，不管 I2S、不管音频数据。
 */
#include <Arduino.h>
#include <Wire.h>
#include "audio_config.h"

namespace es8311 {

// ---- 寄存器读写 ----
inline bool write(uint8_t reg, uint8_t val) {
  Wire.beginTransmission(ES8311_ADDR);
  Wire.write(reg);
  Wire.write(val);
  return Wire.endTransmission()==0;
}

inline bool readRegister(uint8_t reg,uint8_t &value) {
  Wire.beginTransmission(ES8311_ADDR);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((int)ES8311_ADDR, 1) != 1) return false;
  value=(uint8_t)Wire.read();
  return true;
}
inline uint8_t read(uint8_t reg) {
  uint8_t value=0xff;
  readRegister(reg,value);
  return value;
}

// 地址上有没有应答
inline bool present(int sda = 40, int scl = 39) {
  Wire.begin(sda, scl);
  Wire.setClock(100000);
  Wire.setTimeOut(AUDIO_I2C_TIMEOUT);
  Wire.beginTransmission(ES8311_ADDR);
  return Wire.endTransmission() == 0;
}

// ---- 音量 / 静音 ----
// REG32 每步 0.5 dB，0xBF 为 0 dB。界面百分比表示相对满音量的幅度。
inline bool volume(int pct) {
  pct = constrain(pct, 0, 100);
  const uint8_t gain = pct ? 0xBF + lroundf(40.0f * log10f(pct / 100.0f)) : 0;
  return write(0x32,gain);
}

// REG31 的 bit5/bit6 是 DAC 静音位，复位默认 0xBF 里 bit5=1
inline bool mute(bool on) {
  uint8_t r;
  return readRegister(0x31,r) && write(0x31, on ? (uint8_t)(r | 0x60) : (uint8_t)(r & ~0x60));
}

/*
 * 完整初始化。
 * analog_power 实测：只有 0x01 / 0x03 能让模拟通路工作（ADC 有数据）；
 * 0xFA / 0xFB / 0xF9 / 0xFD / 0xFF / 0x3D 都会让 ADC 输出全 0。
 * 说明 REG0D 不是简单的位掩码，高位对这个板子的模拟供电是"关"。
 * 默认回到 0x01（官方 esp-bsp 的值，也是唯一能让整条模拟通路活着的一组）。
 */
inline bool begin(uint8_t analog_power = 0x01) {
  bool ok=true;
  // 复位
  ok &= write(0x00, 0x1F);
  delay(20);
  ok &= write(0x00, 0x00);
  ok &= write(0x00, 0x80);              // CSM_ON=1

  // I2C 抗噪：官方要求连写两次（芯片首次写入偶发失败）
  write(0x44, 0x08);
  ok &= write(0x44, 0x08);

  // 时钟：MCLK 走 MCLK 引脚（bit7=0），全开
  ok &= write(0x01, 0x3F);
  ok &= write(0x02, 0x08);              // pre_div=1(<<5=0), pre_multi=1(<<3=8)
  ok &= write(0x03, 0x10);              // fs_mode=0, adc_osr=0x10
  ok &= write(0x04, 0x20);              // dac_osr=0x20
  ok &= write(0x05, 0x00);              // adc_div=1, dac_div=1
  ok &= write(0x06, 0x03);              // bclk_div=4 → 4-1
  ok &= write(0x07, 0x00);              // lrck_h
  ok &= write(0x08, 0xFF);              // lrck_l

  // 从机模式 + 16bit I2S 标准格式
  uint8_t mode;
  ok &= readRegister(0x00,mode) && write(0x00,(uint8_t)(mode&0xbf));
  ok &= write(0x09, 0x0C);              // SDPIN 16bit
  ok &= write(0x0A, 0x0C);              // SDPOUT 16bit

  ok &= write(0x0B, 0x00);
  ok &= write(0x0C, 0x00);
  ok &= write(0x10, 0x1F);
  ok &= write(0x11, 0x7F);
  ok &= write(0x0D, analog_power);      // 模拟电路 + DAC 输出级
  ok &= write(0x0E, 0x02);              // PGA + ADC
  ok &= write(0x12, 0x00);              // DAC 上电
  ok &= write(0x13, 0x10);              // 输出驱动
  ok &= write(0x16, 0x24);              // ADC 增益
  ok &= write(0x1C, 0x6A);              // ADC 均衡旁路、去直流
  ok &= write(0x37, 0x08);              // DAC 均衡旁路

  ok &= mute(false);
  ok &= volume(80);
  delay(30);
  return ok;
}

// 寄存器快照（排查用）
inline void dump(Print &out) {
  for (uint8_t base = 0x00; base <= 0x40; base += 8) {
    out.printf("REG %02X:", base);
    for (uint8_t k = 0; k < 8; k++) out.printf(" %02X", read(base + k));
    out.println();
  }
}

}  // namespace es8311
