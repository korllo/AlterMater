#line 1 "D:\\开发资料\\tfx1\\firmware\\tfx1\\audio.h"
#pragma once
/*
 * 音频：ES8311 编解码 + NS4150B 功放 + I2S 播放
 * 用途：整点报时（默认关闭）、测试音
 *
 * 注意：ES8311 的寄存器序列因板子布线而异，这里用 Espressif 官方参考序列
 * （MCLK = 256*fs, 16 kHz, 16 bit, 单声道）。若无声，先用串口 CHIME 命令排查：
 *   CHIME      立刻敲一次钟
 *   AUDB?      读回 0x00/0x31/0x32 三个关键寄存器
 */
#include <Wire.h>
#include <driver/i2s.h>
#include <math.h>
#include "config.h"

static bool audioReady = false;
static int  g_audioStage = 0;   // 0=未初始化 1=I2S失败 2=set_pin失败 3=已就绪

inline void esWrite(uint8_t reg, uint8_t val) {
  Wire.beginTransmission(ES8311_ADDR);
  Wire.write(reg);
  Wire.write(val);
  Wire.endTransmission();
}

inline uint8_t esRead(uint8_t reg) {
  Wire.beginTransmission(ES8311_ADDR);
  Wire.write(reg);
  Wire.endTransmission(false);
  Wire.requestFrom((int)ES8311_ADDR, 1);
  return Wire.available() ? (uint8_t)Wire.read() : 0xFF;
}

inline void es8311Init() {
  // 复位
  esWrite(0x00, 0x1F);
  delay(20);
  esWrite(0x00, 0x00);
  esWrite(0x00, 0x80);      // 省电模式：先关，配置完再开

  // 时钟管理：MCLK 来自 ESP32，256*fs
  esWrite(0x01, 0x3F);
  esWrite(0x02, 0x00);
  esWrite(0x03, 0x10);      // ADC OSR
  esWrite(0x04, 0x10);
  esWrite(0x05, 0x00);
  esWrite(0x06, 0x03);      // BCLK 反相关
  esWrite(0x07, 0x00);
  esWrite(0x08, 0xFF);      // LRCK 分频
  esWrite(0x09, 0x0C);      // SCLK 分频
  esWrite(0x0A, 0x0C);

  // 系统
  esWrite(0x0B, 0x00);
  esWrite(0x0C, 0x00);
  esWrite(0x0D, 0x01);      // 上电模拟
  esWrite(0x0E, 0x02);      // PGA + ADC
  esWrite(0x0F, 0x44);
  esWrite(0x10, 0x1F);
  esWrite(0x11, 0x7F);
  esWrite(0x12, 0x00);      // DAC 上电
  esWrite(0x13, 0x10);
  esWrite(0x14, 0x1A);      // 麦克风
  esWrite(0x15, 0x40);
  esWrite(0x16, 0x24);
  esWrite(0x17, 0x00);
  esWrite(0x18, 0x00);
  esWrite(0x19, 0x00);
  esWrite(0x1A, 0x00);
  esWrite(0x1B, 0x00);
  esWrite(0x1C, 0x00);

  // 0x31 是 DAC 音量：0x00 = -95dB（等于静音），0xBF = 0dB。
  // 之前写 0x00，读回来也确认是 0x00 —— 声音全被这一条掐掉了。
  esWrite(0x31, 0xBF);      // DAC 音量 0dB
  esWrite(0x32, 0x00);      // DAC 不静音
  esWrite(0x37, 0x08);      // 旁路
  esWrite(0x45, 0x00);
  delay(10);
  esWrite(0x00, 0x80);      // CSM_ON=1：codec 真正上电（0x00 是掉电）
  delay(30);
}

inline void audioBegin() {
  if (audioReady) return;
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);

  pinMode(PIN_PA_EN, OUTPUT);
  digitalWrite(PIN_PA_EN, LOW);

  i2s_config_t cfg = {};
  cfg.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_TX);
  cfg.sample_rate = 16000;
  cfg.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
  cfg.channel_format = I2S_CHANNEL_FMT_ONLY_LEFT;
  cfg.communication_format = I2S_COMM_FORMAT_STAND_I2S;
  cfg.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
  cfg.dma_buf_count = 8;
  cfg.dma_buf_len = 256;
  cfg.use_apll = false;
  cfg.tx_desc_auto_clear = true;
  cfg.fixed_mclk = 0;

  i2s_pin_config_t pins = {};
  pins.mck_io_num = PIN_I2S_MCK;
  pins.bck_io_num = PIN_I2S_BCK;
  pins.ws_io_num = PIN_I2S_WS;
  pins.data_out_num = PIN_I2S_DI;
  pins.data_in_num = PIN_I2S_DO;

  if (i2s_driver_install(I2S_NUM_0, &cfg, 0, NULL) != ESP_OK) { g_audioStage = 1; return; }
  if (i2s_set_pin(I2S_NUM_0, &pins) != ESP_OK) { g_audioStage = 2; return; }
  i2s_set_clk(I2S_NUM_0, 16000, I2S_BITS_PER_SAMPLE_16BIT, I2S_CHANNEL_MONO);

  es8311Init();
  audioReady = true;
  g_audioStage = 3;
  LOGLN("[audio] ES8311 + I2S 就绪");
}

/* 敲一下钟：基频 880Hz + 二次谐波，指数衰减，约 550ms */
inline void audioStrike(float baseF, uint16_t ms, float gain) {
  if (!audioReady) return;
  digitalWrite(PIN_PA_EN, HIGH);
  const int rate = 16000;
  const int total = rate * ms / 1000;
  int16_t buf[256];
  for (int i = 0; i < total; i += 256) {
    int n = (total - i) < 256 ? (total - i) : 256;
    for (int k = 0; k < n; k++) {
      float t = (float)(i + k) / rate;
      float env = expf(-3.2f * t);                    // 衰减包络
      float s = sinf(2 * PI * baseF * t) * 0.75f
              + sinf(2 * PI * baseF * 2.01f * t) * 0.20f   // 轻微非谐波，像钟
              + sinf(2 * PI * baseF * 3.0f * t) * 0.05f;
      buf[k] = (int16_t)(s * env * gain * 32000);
    }
    size_t w = 0;
    // 不用 portMAX_DELAY：DMA 卡住时会让主循环停住直到看门狗重启
    i2s_write(I2S_NUM_0, buf, n * 2, &w, 2000);
  }
  delay(40);
  digitalWrite(PIN_PA_EN, LOW);
}

/* 整点：按 12 小时制敲次数（1 点 = 1 下，12 点 = 12 下） */
inline void chimePlay(int hour24) {
  int n = hour24 % 12;
  if (n == 0) n = 12;
  // 音量取后台设置（0-100），太低就抬到能听见的下限
  float g = 0.55f * (app.chimeVol <= 0 ? 60 : app.chimeVol) / 100.0f;
  if (g < 0.08f) g = 0.08f;
  if (g > 0.85f) g = 0.85f;
  for (int i = 0; i < n; i++) {
    audioStrike(880.0f, 520, g);
    delay(280);
  }
}

// ---------------- 现场排查 ----------------
// 板子上 ES8311 到底挂在哪对引脚、哪个地址，只有实测知道。
// I2CSCAN 会把几组候选 SDA/SCL 轮流打开扫一遍 0x08..0x77，打印应答的地址。
// 注意：这些打印必须是 Serial.printf 原文，LOG_ON() 编译期已关掉。
inline void audioScan() {
  // 只扫配置里的那对引脚：之前把 GPIO1/2（LCD MOSI/其他）也当 I2C 试，
  // 直接把总线锁死到看门狗重启。实测 40/39 上确实有 0x18。
  Serial.printf("[i2cscan] sda=%d scl=%d\n", PIN_I2C_SDA, PIN_I2C_SCL);
  Wire.end();
  delay(10);
  if (!Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL)) {
    Serial.println("[i2cscan] begin failed");
    return;
  }
  delay(10);
  int found = 0;
  for (uint8_t a = 0x08; a < 0x78; a++) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) {
      Serial.printf("[i2cscan] found 0x%02X\n", a);
      found++;
    }
  }
  Serial.printf("[i2cscan] done, %d device(s)\n", found);
}

// 只装 I2S、不碰 I2C，用来看"是不是 codec 拖死了主循环"
inline bool audioI2sOnly() {
  i2s_config_t cfg = {};
  cfg.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_TX);
  cfg.sample_rate = 16000;
  cfg.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
  cfg.channel_format = I2S_CHANNEL_FMT_ONLY_LEFT;
  cfg.communication_format = I2S_COMM_FORMAT_STAND_I2S;
  cfg.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
  cfg.dma_buf_count = 4;
  cfg.dma_buf_len = 128;
  cfg.tx_desc_auto_clear = true;
  i2s_pin_config_t pins = {};
  pins.mck_io_num = PIN_I2S_MCK;
  pins.bck_io_num = PIN_I2S_BCK;
  pins.ws_io_num = PIN_I2S_WS;
  pins.data_out_num = PIN_I2S_DI;
  pins.data_in_num = I2S_PIN_NO_CHANGE;
  if (i2s_driver_install(I2S_NUM_0, &cfg, 0, NULL) != ESP_OK) return false;
  if (i2s_set_pin(I2S_NUM_0, &pins) != ESP_OK) return false;
  i2s_set_clk(I2S_NUM_0, 16000, I2S_BITS_PER_SAMPLE_16BIT, I2S_CHANNEL_MONO);
  return true;
}
