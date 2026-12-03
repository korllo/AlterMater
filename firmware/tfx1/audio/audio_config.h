#pragma once
/*
 * 音频子系统 · 硬件常量
 *
 * 引脚以 S3天气预报电路图.pdf 为准（ES8311 + NS4150B + FS-2308）。
 * 方向是"相对 ESP32"的：
 *   I2S_DO = ESP 输出 → codec DSDIN(9)
 *   I2S_DI = codec ASDOUT(7) → ESP 输入
 * 弄反的后果：数据灌进 codec 的输出脚，麦克风全 0、喇叭静音。
 */

// ---- ES8311 ----
#define ES8311_ADDR        0x18    // 电路图注明 ES8311_ADD: 0x18

// ---- I2S 引脚 ----
#define PIN_I2S_MCK        38      // → CCLK(1)
#define PIN_I2S_BCK        16      // → SCLK(6)
#define PIN_I2S_WS         7       // → LRCK(8)
#define PIN_I2S_DO         4       // ESP TX → DSDIN(9)
#define PIN_I2S_DI         15      // codec ASDOUT(7) → ESP RX

// ---- 功放 NS4150B ----
#define PIN_PA_EN          8       // ES8311_PA → CTRL(1)，R30 100K 下拉，高有效

// ---- 时钟 ----
// MCLK = 256 × fs = 4.096 MHz。系数取自 esp_codec_dev 的 {4096000, 16000} 行。
#define AUDIO_RATE         16000
#define AUDIO_BITS         16
#define AUDIO_MCLK         4096000

// ---- 时序 ----
#define AUDIO_I2C_TIMEOUT  40      // ms
#define AUDIO_TX_TIMEOUT   2000    // ms，单次 i2s_write 上限，绝不 portMAX_DELAY
