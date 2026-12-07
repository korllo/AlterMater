#pragma once
/*
 * I2S 传输层
 *
 * 只用一件事：把 16k/16bit/立体声的 PCM 稳定送到 codec，以及（自检时）从 codec 读回。
 * 所有写操作都有超时上限，任何情况下都不能让主循环停在 i2s_write 里。
 */
#include <Arduino.h>
#include <driver/i2s.h>
#include "audio_config.h"

namespace i2s_bus {

inline bool g_ready = false;
inline bool g_installed = false;

inline bool stop() {
  g_ready = false;
  if (g_installed && i2s_driver_uninstall(I2S_NUM_0) != ESP_OK) return false;
  g_installed = false;
  return true;
}

inline bool begin(int mck = PIN_I2S_MCK, int bck = PIN_I2S_BCK, int ws = PIN_I2S_WS,
                  int dout = PIN_I2S_DO, int din = PIN_I2S_DI) {
  if (!stop()) return false;

  i2s_config_t cfg = {};
  cfg.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_TX | I2S_MODE_RX);
  cfg.sample_rate = AUDIO_RATE;
  cfg.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
  cfg.channel_format = I2S_CHANNEL_FMT_RIGHT_LEFT;
  cfg.communication_format = I2S_COMM_FORMAT_STAND_I2S;
  cfg.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
  cfg.dma_buf_count = 6;
  cfg.dma_buf_len = 128;
  cfg.tx_desc_auto_clear = true;
  cfg.fixed_mclk = 0;

  i2s_pin_config_t pins = {};
  pins.mck_io_num = mck;
  pins.bck_io_num = bck;
  pins.ws_io_num = ws;
  pins.data_out_num = dout;
  pins.data_in_num = din;

  if (i2s_driver_install(I2S_NUM_0, &cfg, 0, nullptr) != ESP_OK) { g_ready = false; return false; }
  g_installed = true;
  if (i2s_set_pin(I2S_NUM_0, &pins) != ESP_OK ||
      i2s_set_clk(I2S_NUM_0, AUDIO_RATE, I2S_BITS_PER_SAMPLE_16BIT, I2S_CHANNEL_STEREO) != ESP_OK) {
    stop();
    return false;
  }
  g_ready = true;
  return true;
}

// 单声道样本 → 立体声帧（左右同值）。功放可能只取其中一个声道，双份最保险。
inline bool writeMono(const int16_t *mono, int n) {
  if (!g_ready || !mono || n < 1 || n > 256) return false;
  int16_t st[512];
  for (int k = 0; k < n; k++) { st[2 * k] = mono[k]; st[2 * k + 1] = mono[k]; }
  size_t written = 0;
  size_t bytes = (size_t)n * 4;
  return i2s_write(I2S_NUM_0, st, bytes, &written, AUDIO_TX_TIMEOUT) == ESP_OK && written == bytes;
}

// 读回（自检用），返回实际样本数
inline int readMono(int16_t *buf, int want, unsigned timeoutMs = 120) {
  if (!g_ready) return 0;
  int got = 0;
  unsigned t0 = millis();
  while (got < want && millis() - t0 < timeoutMs) {
    static int16_t tmp[256];
    size_t bytes = 0;
    if (i2s_read(I2S_NUM_0, tmp, sizeof(tmp), &bytes, 40) != ESP_OK || bytes == 0) continue;
    int cnt = bytes / 2;
    for (int i = 0; i < cnt && got < want; i += 2) buf[got++] = tmp[i];   // 取左声道
  }
  return got;
}

}  // namespace i2s_bus
