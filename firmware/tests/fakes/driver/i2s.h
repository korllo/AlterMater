#pragma once
#include <stddef.h>
#include <stdint.h>

enum { ESP_OK = 0, I2S_NUM_0, I2S_MODE_MASTER, I2S_MODE_TX, I2S_MODE_RX,
       I2S_BITS_PER_SAMPLE_16BIT, I2S_CHANNEL_FMT_RIGHT_LEFT, I2S_COMM_FORMAT_STAND_I2S,
       ESP_INTR_FLAG_LEVEL1, I2S_CHANNEL_STEREO };
using i2s_mode_t = int;
struct i2s_config_t {
  int mode, sample_rate, bits_per_sample, channel_format, communication_format;
  int intr_alloc_flags, dma_buf_count, dma_buf_len, fixed_mclk;
  bool tx_desc_auto_clear;
};
struct i2s_pin_config_t { int mck_io_num, bck_io_num, ws_io_num, data_out_num, data_in_num; };
static bool installed = false, pinFailure = false, clockFailure = false, shortWrite = false;
static int writeResult = ESP_OK;
inline int i2s_driver_install(int, i2s_config_t *, int, void *) {
  if (installed) return -1;
  installed = true;
  return ESP_OK;
}
inline int i2s_driver_uninstall(int) { installed = false; return ESP_OK; }
inline int i2s_set_pin(int, i2s_pin_config_t *) { return pinFailure ? -1 : ESP_OK; }
inline int i2s_set_clk(int, int, int, int) { return clockFailure ? -1 : ESP_OK; }
inline int i2s_write(int, const void *, size_t bytes, size_t *written, int) {
  *written = shortWrite ? bytes - 1 : bytes;
  return writeResult;
}
inline int i2s_read(int, void *, size_t, size_t *, unsigned) { return -1; }
