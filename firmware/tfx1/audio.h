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
// 前置声明（这些函数定义在文件后半部分）
inline void es8311Volume(int pct);
inline void playNote(float f, uint16_t ms, float amp, float decay);
inline void i2sWriteMono(const int16_t *mono, int n);
inline bool i2sReconfig(int mck, int bck, int ws, int dout, int din);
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

// I2S 走立体声帧：单声道样本复制到左右两个槽。
// 之前用 ONLY_LEFT，如果功放取的是右声道，就会完全没声。
inline void i2sWriteMono(const int16_t *mono, int n) {
  static int16_t st[512];
  int pairs = n > 256 ? 256 : n;
  for (int k = 0; k < pairs; k++) { st[2 * k] = mono[k]; st[2 * k + 1] = mono[k]; }
  size_t w = 0;
  i2s_write(I2S_NUM_0, st, pairs * 4, &w, 2000);
}


// 反向验证：打开 ES8311 的 ADC，从 I2S 读回麦克风数据。
// 全 0 说明 codec 根本没拿到时钟（MCLK/BCLK/WS 不通）；
// 有波动说明时钟与数据线是通的，问题在功放/喇叭那一侧。
inline int micTest(int samples = 4000) {
  if (!audioReady) return -1;
  esWrite(0x0E, 0x02);      // PGA + ADC 上电
  esWrite(0x14, 0x1A);      // 模拟 mic
  esWrite(0x17, 0xC8);      // ADC 增益
  delay(60);

  int16_t buf[256];
  long peak = 0, n = 0;
  double sumsq = 0;
  int zeros = 0;
  while (n < samples) {
    size_t got = 0;
    if (i2s_read(I2S_NUM_0, buf, sizeof(buf), &got, 200) != ESP_OK || got == 0) break;
    int cnt = got / 2;
    for (int i = 0; i < cnt; i++) {
      int v = buf[i];
      if (v == 0) zeros++;
      if (abs(v) > peak) peak = abs(v);
      sumsq += (double)v * v;
      n++;
    }
  }
  if (n == 0) return -2;
  int rms = (int)sqrt(sumsq / n);
  Serial.printf("MICTEST: n=%ld peak=%ld rms=%d zero%%=%d\n",
                n, peak, rms, (int)(zeros * 100 / n));
  return rms;
}


// 运行期重配 I2S 引脚：不用重烧就能试不同组合。
// 用法（串口）：PINS:38,16,7,15,4   → mck,bck,ws,dout,din
inline bool i2sReconfig(int mck, int bck, int ws, int dout, int din) {
  i2s_driver_uninstall(I2S_NUM_0);
  i2s_config_t cfg = {};
  cfg.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_TX | I2S_MODE_RX);
  cfg.sample_rate = 16000;
  cfg.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
  cfg.channel_format = I2S_CHANNEL_FMT_RIGHT_LEFT;
  cfg.communication_format = I2S_COMM_FORMAT_STAND_I2S;
  cfg.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
  cfg.dma_buf_count = 4;
  cfg.dma_buf_len = 128;
  cfg.tx_desc_auto_clear = true;
  i2s_pin_config_t pins = {};
  pins.mck_io_num = mck;
  pins.bck_io_num = bck;
  pins.ws_io_num = ws;
  pins.data_out_num = dout;
  pins.data_in_num = din;
  if (i2s_driver_install(I2S_NUM_0, &cfg, 0, NULL) != ESP_OK) return false;
  if (i2s_set_pin(I2S_NUM_0, &pins) != ESP_OK) return false;
  i2s_set_clk(I2S_NUM_0, 16000, I2S_BITS_PER_SAMPLE_16BIT, I2S_CHANNEL_STEREO);
  return true;
}


// 闭环自检：一边往 codec 送音调，一边用板载麦克风读回，比较两者能量。
// 麦克风能听到自己喇叭 → 功放和喇叭都是好的，问题只会出在别处；
// 完全听不到 → 功放没开、喇叭没接，或 codec 的模拟输出没起来。
inline int loopTest(float freq, int ms, int paLevel, bool playTone) {
  if (!audioReady) return -1;
  digitalWrite(PIN_PA_EN, paLevel ? HIGH : LOW);
  es8311Volume(playTone ? 95 : 0);
  delay(30);

  const int rate = 16000;
  const int total = rate * ms / 1000;
  int16_t tx[64];
  int16_t rx[168];
  double sumsq = 0;
  long n = 0;

  for (int i = 0; i < total; i += 64) {
    if (playTone) {
      for (int k = 0; k < 64; k++) {
        float t = (float)(i + k) / rate;
        tx[k] = (int16_t)(sinf(2 * PI * freq * t) * 26000);
      }
      i2sWriteMono(tx, 64);
    } else {
      delay(4);
    }
    size_t got = 0;
    if (i2s_read(I2S_NUM_0, rx, sizeof(rx), &got, 60) == ESP_OK && got) {
      for (size_t j = 0; j < got / 2; j++) { sumsq += (long)rx[j] * rx[j]; n++; }
    }
  }
  digitalWrite(PIN_PA_EN, LOW);
  return n ? (int)sqrt(sumsq / n) : -1;
}


// 把 I2S 的 RX 直接接到 TX 那根脚上做回环：读回来的数据如果和我们写的一致，
// 说明 I2S 发送链路（DMA、BCK、WS）是好的，问题只能在 codec 之后。
inline int loopbackTest() {
  i2sReconfig(PIN_I2S_MCK, PIN_I2S_BCK, PIN_I2S_WS, PIN_I2S_DO, PIN_I2S_DO);
  int16_t tx[64];
  int16_t rx[192];
  int good = 0, tot = 0;
  for (int round = 0; round < 6; round++) {
    for (int k = 0; k < 64; k++) tx[k] = (int16_t)((k * 300 + round * 17) % 20000 - 10000);
    i2sWriteMono(tx, 64);
    size_t got = 0;
    if (i2s_read(I2S_NUM_0, rx, sizeof(rx), &got, 120) == ESP_OK && got >= 64) {
      for (int k = 0; k < 60; k++) {
        tot++;
        if (abs(rx[2 * k] - tx[k]) < 800) good++;
      }
    }
  }
  // 恢复正常的收发引脚
  i2sReconfig(PIN_I2S_MCK, PIN_I2S_BCK, PIN_I2S_WS, PIN_I2S_DO, PIN_I2S_DI);
  return tot ? (good * 100 / tot) : -1;
}

// 播放时用麦克风听：单独任务放音，主循环专心读 ADC，避免收发互抢
static void toneTask(void *) {
  digitalWrite(PIN_PA_EN, HIGH);
  es8311Volume(95);
  playNote(1000.0f, 2200, 0.6f, 0.02f);
  digitalWrite(PIN_PA_EN, LOW);
  vTaskDelete(NULL);
}

inline void acousticTest() {
  int16_t rx[192];
  size_t got = 0;
  double ss = 0; long n = 0;

  unsigned long t0 = millis();
  while (millis() - t0 < 800) {
    if (i2s_read(I2S_NUM_0, rx, sizeof(rx), &got, 60) == ESP_OK && got)
      for (size_t j = 0; j < got / 2; j++) { ss += (double)rx[j] * rx[j]; n++; }
  }
  Serial.printf("ACOUSTIC: 底噪 rms=%d\n", n ? (int)sqrt(ss / n) : -1);

  xTaskCreatePinnedToCore(toneTask, "tone", 4096, nullptr, 1, nullptr, 1);
  for (int seg = 0; seg < 5; seg++) {
    ss = 0; n = 0;
    t0 = millis();
    while (millis() - t0 < 420) {
      if (i2s_read(I2S_NUM_0, rx, sizeof(rx), &got, 60) == ESP_OK && got)
        for (size_t j = 0; j < got / 2; j++) { ss += (double)rx[j] * rx[j]; n++; }
    }
    Serial.printf("ACOUSTIC: 播放中 rms=%d\n", n ? (int)sqrt(ss / n) : -1);
  }
}


// 功放使能 1 秒开 / 1 秒关，交替 4 轮，每轮读麦克风。
// 读数若跟着 PA 摆动 → 功放和喇叭是好的；读数不动 → 功放没被点亮或喇叭没接。
static volatile bool g_toneRun = false;
static void toneLoopTask(void *) {
  es8311Volume(100);
  while (g_toneRun) playNote(700.0f, 600, 0.95f, 0.02f);
  vTaskDelete(NULL);
}

inline void acousticToggle() {
  int16_t rx[192]; size_t got = 0;
  g_toneRun = true;
  xTaskCreatePinnedToCore(toneLoopTask, "tl", 4096, nullptr, 1, nullptr, 1);
  delay(50);
  for (int i = 0; i < 8; i++) {
    bool on = (i % 2) == 0;
    digitalWrite(PIN_PA_EN, on ? HIGH : LOW);
    double ss = 0; long n = 0;
    unsigned long t0 = millis();
    while (millis() - t0 < 850) {
      if (i2s_read(I2S_NUM_0, rx, sizeof(rx), &got, 60) == ESP_OK && got)
        for (size_t j = 0; j < got / 2; j++) { ss += (double)rx[j] * rx[j]; n++; }
    }
    Serial.printf("PA=%s rms=%d\n", on ? "ON " : "off", n ? (int)sqrt(ss / n) : -1);
  }
  digitalWrite(PIN_PA_EN, LOW);
  g_toneRun = false;   // 让放音任务自己退出；不要删当前任务（那是 loopTask）
}


// 单频点能量检测：在麦克风信号里找"我们正在播放的那个频率"。
// 播放 700Hz 时 700Hz 分量明显大于播放 1500Hz 时 → 喇叭确实在发声。
inline float goertzel(const int16_t *buf, int n, float freq, int rate) {
  float w = 2.0f * PI * freq / rate;
  float coeff = 2.0f * cosf(w);
  float s0 = 0, s1 = 0, s2 = 0;
  for (int i = 0; i < n; i++) { s0 = (float)buf[i] + coeff * s1 - s2; s2 = s1; s1 = s0; }
  float re = s1 - s2 * cosf(w), im = s2 * sinf(w);
  return sqrtf(re * re + im * im) / (n / 2.0f);
}

static volatile float g_probeFreq = 0;

static void probeTask(void *) {
  es8311Volume(100);
  digitalWrite(PIN_PA_EN, HIGH);
  while (g_probeFreq > 0) playNote(g_probeFreq, 500, 0.95f, 0.02f);
  digitalWrite(PIN_PA_EN, LOW);
  vTaskDelete(NULL);
}

inline void toneProbe() {
  static int16_t buf[1024];
  int16_t chunk[192];
  // 底噪
  long n = 0; size_t got = 0;
  while (n < 1024) {
    if (i2s_read(I2S_NUM_0, chunk, sizeof(chunk), &got, 120) == ESP_OK && got)
      for (size_t j = 0; j < got / 2 && n < 1024; j++) buf[n++] = chunk[j];
  }
  Serial.printf("PROBE 底噪: 700Hz=%.0f 1500Hz=%.0f\n",
                goertzel(buf, 1024, 700, 16000), goertzel(buf, 1024, 1500, 16000));

  for (int round = 0; round < 2; round++) {
    float f = round == 0 ? 700.0f : 1500.0f;
    g_probeFreq = f;
    xTaskCreatePinnedToCore(probeTask, "pr", 4096, nullptr, 1, nullptr, 1);
    delay(300);
    n = 0;
    while (n < 1024) {
      if (i2s_read(I2S_NUM_0, chunk, sizeof(chunk), &got, 120) == ESP_OK && got)
        for (size_t j = 0; j < got / 2 && n < 1024; j++) buf[n++] = chunk[j];
    }
    Serial.printf("PROBE 播放%dHz: 700Hz=%.0f 1500Hz=%.0f\n", (int)f,
                  goertzel(buf, 1024, 700, 16000), goertzel(buf, 1024, 1500, 16000));
    g_probeFreq = 0;
    delay(700);
  }
}


// 按音量档位播放同一频率，看麦克风里的对应分量是否成比例 —— 验证"音量"到底有没有生效
inline void volumeSweep() {
  static int16_t buf[1024];
  int16_t chunk[192];
  const float f = 500.0f;
  int vols[3] = {20, 60, 100};
  for (int k = 0; k < 3; k++) {
    es8311Volume(vols[k]);
    g_probeFreq = f;
    xTaskCreatePinnedToCore(probeTask, "pr", 4096, nullptr, 1, nullptr, 1);
    delay(400);
    long n = 0; size_t got = 0;
    while (n < 1024) {
      if (i2s_read(I2S_NUM_0, chunk, sizeof(chunk), &got, 120) == ESP_OK && got)
        for (size_t j = 0; j < got / 2 && n < 1024; j++) buf[n++] = chunk[j];
    }
    Serial.printf("VOL %3d%% -> 500Hz=%.0f\n", vols[k], goertzel(buf, 1024, f, 16000));
    g_probeFreq = 0;
    delay(600);
  }
}

inline void es8311Volume(int pct);   // 定义在后面

// 寄存器序列对齐 Espressif esp-bsp/components/es8311（Apache-2.0）。
// MCLK = 4.096 MHz (256×16k)，16 bit，从机模式，I2S 标准格式。
inline void es8311Init() {
  // 复位 → 上电
  esWrite(0x00, 0x1F);
  delay(20);
  esWrite(0x00, 0x00);
  esWrite(0x00, 0x80);      // CSM_ON=1

  // 时钟：MCLK 走 MCLK 引脚（不是 SCK），全开
  esWrite(0x01, 0x3F);
  // 0x02..0x08 取 esp_codec_dev 系数表里 {4096000, 16000} 那一行：
  //   pre_div=1, pre_multi=1(2x), adc_div=1, dac_div=1, bclk_div=4,
  //   adc_osr=0x10, dac_osr=0x20
  // 旧版 esp-bsp 是 pre_multi=0、dac_osr=0x10，DAC 侧过采样比不匹配会没声。
  esWrite(0x02, 0x08);      // pre_div=1, pre_multi=1
  esWrite(0x03, 0x10);      // fs_mode=0, adc_osr=0x10
  esWrite(0x04, 0x20);      // dac_osr=0x20
  esWrite(0x05, 0x00);      // adc_div=1, dac_div=1
  esWrite(0x06, 0x03);      // bclk_div=4 -> 4-1=3
  esWrite(0x07, 0x00);      // lrck_h
  esWrite(0x08, 0xFF);      // lrck_l

  // 从机模式 + 16 bit（reg09/reg0A = 3<<2 = 0x0C）
  uint8_t r00 = esRead(0x00) & 0xBF;
  esWrite(0x00, r00);
  esWrite(0x09, 0x0C);
  esWrite(0x0A, 0x0C);

  // 模拟电路上电、DAC、HP 驱动
  // REG0D 官方新驱动写 0xFA（旧 esp-bsp 是 0x01）。0xFA 才把 DAC 输出级
  // 和 charge pump 一起点起来；只写 0x01 时 ADC 能用、DAC 沉默 —— 正是我们的症状。
  esWrite(0x0D, 0xFA);
  esWrite(0x44, 0x08);      // I2C 抗噪，官方要求连写两次
  esWrite(0x44, 0x08);
  esWrite(0x0E, 0x02);
  esWrite(0x12, 0x00);
  esWrite(0x13, 0x10);
  esWrite(0x1C, 0x6A);      // ADC 均衡旁路、数字域去直流
  esWrite(0x37, 0x08);      // DAC 均衡旁路

  // REG31 的 bit5/bit6 是 DAC 静音位（见 esp-bsp 的 es8311_voice_mute）。
  // 复位后的默认值 0xBF 里 bit5 是 1 —— 也就是默认就静音着。
  // 之前一直没清，寄存器看着全对，声音却被这一位掐掉了。
  uint8_t r31 = esRead(0x31);
  esWrite(0x31, r31 & ~0x60);

  es8311Volume(80);
  delay(20);
}

// 0x32 才是 DAC 音量：0 = 静音，255 ≈ 0dB。
// 之前这里写的是 0x31（另一个寄存器），0x32 停在 0 —— 这就是"完全没声音"的原因。
inline void es8311Mute(bool on) {
  uint8_t r = esRead(0x31);
  esWrite(0x31, on ? (r | 0x60) : (r & ~0x60));
}

inline void es8311Volume(int pct) {
  if (pct < 0) pct = 0;
  if (pct > 100) pct = 100;
  uint8_t v = pct == 0 ? 0 : (uint8_t)(pct * 256 / 100 - 1);
  esWrite(0x32, v);
}

inline void audioBegin() {
  if (audioReady) return;
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);

  pinMode(PIN_PA_EN, OUTPUT);
  digitalWrite(PIN_PA_EN, LOW);

  i2s_config_t cfg = {};
  cfg.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_TX | I2S_MODE_RX);
  cfg.sample_rate = 16000;
  cfg.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
  cfg.channel_format = I2S_CHANNEL_FMT_RIGHT_LEFT;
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
  pins.data_out_num = PIN_I2S_DO;   // ESP TX -> codec DSDIN
  pins.data_in_num = PIN_I2S_DI;    // codec ASDOUT -> ESP RX

  if (i2s_driver_install(I2S_NUM_0, &cfg, 0, NULL) != ESP_OK) { g_audioStage = 1; return; }
  if (i2s_set_pin(I2S_NUM_0, &pins) != ESP_OK) { g_audioStage = 2; return; }
  i2s_set_clk(I2S_NUM_0, 16000, I2S_BITS_PER_SAMPLE_16BIT, I2S_CHANNEL_STEREO);

  es8311Init();
  audioReady = true;
  g_audioStage = 3;
  LOGLN("[audio] ES8311 + I2S 就绪");
}

/* 敲一下钟：基频 880Hz + 二次谐波，指数衰减，约 550ms */
inline void audioStrike(float baseF, uint16_t ms, float gain) {
  if (!audioReady) return;
  es8311Volume(app.chimeVol <= 0 ? 70 : app.chimeVol);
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

/* ---------------- 报时预设 ---------------- */
// 名字与后台下拉一致；id 存在 cfg 里，设备按 id 选音色。
// 素材站（Wikimedia/freesound）在当前网络基本不可达，GitHub 代码搜索需要 token，
// 所以这里用可辨识的英式钟声旋律合成：音高、谐波、衰减各不相同，听感区分明显。
// 想换真实录音，把 16k/mono/16bit 的 WAV 放到服务器，再由设备边下边播即可（接口已留）。

// 音名（Hz）
#define N_B3  246.94f
#define N_C5  523.25f
#define N_D5  587.33f
#define N_E4  329.63f
#define N_E5  659.25f
#define N_Fs4 369.99f
#define N_G5  783.99f
#define N_Gs4 415.30f
#define N_C6 1046.50f

inline void playNote(float f, uint16_t ms, float amp, float decay) {
  if (!audioReady) return;
  const int rate = 16000;
  const int total = rate * ms / 1000;
  int16_t buf[256];
  for (int i = 0; i < total; i += 256) {
    int n = (total - i) < 256 ? (total - i) : 256;
    for (int k = 0; k < n; k++) {
      float t = (float)(i + k) / rate;
      float env = expf(-decay * t);
      float v = sinf(2 * PI * f * t) * 0.72f
              + sinf(2 * PI * f * 2.01f * t) * 0.20f
              + sinf(2 * PI * f * 3.0f * t) * 0.06f;
      buf[k] = (int16_t)(v * env * amp * 30000);
    }
    i2sWriteMono(buf, n);
  }
}

inline void strikeBell(int hour24, float f, uint16_t ms, float amp) {
  int n = hour24 % 12;
  if (n == 0) n = 12;
  for (int i = 0; i < n; i++) {
    playNote(f, ms, amp, 3.0f);
    delay(ms > 600 ? 260 : 200);
  }
}

// 1) Westminster Quarters（伦敦大本钟报时曲，公有领域旋律）
inline void chimeWestminster(int hour24) {
  const float q[4] = {N_Gs4, N_Fs4, N_E4, N_B3};
  for (int i = 0; i < 4; i++) { playNote(q[i], 620, 0.45f, 3.2f); delay(90); }
  delay(320);
  strikeBell(hour24, N_E4, 760, 0.55f);
}

// 2) Big Ben —— 只敲低音大钟，下数代表几点
inline void chimeBigBen(int hour24) { strikeBell(hour24, N_E4 * 0.5f, 1100, 0.62f); }

// 3) School bell —— 上行四音，像课间铃
inline void chimeSchool(int hour24) {
  const float m[4] = {N_C5, N_E5, N_G5, N_C6};
  for (int i = 0; i < 3; i++)
    for (int k = 0; k < 4; k++) { playNote(m[k], 240, 0.40f, 5.0f); delay(60); }
  delay(300);
  strikeBell(hour24, N_C5, 520, 0.45f);
}

// 4) Digital —— 干净的三连"嘟嘟"，最不扰人
inline void chimeDigital(int hour24) {
  int n = hour24 % 12;
  if (n == 0) n = 12;
  for (int i = 0; i < n; i++) {
    for (int b = 0; b < 3; b++) { playNote(N_C6, 90, 0.35f, 26.0f); delay(70); }
    delay(210);
  }
}

// 5) Marimba —— 柔和木琴琶音，适合卧室
inline void chimeMarimba(int hour24) {
  const float m[4] = {N_C5, N_E5, N_G5, N_C6};
  for (int k = 0; k < 4; k++) { playNote(m[k], 300, 0.42f, 7.0f); delay(70); }
  delay(260);
  strikeBell(hour24, N_E5, 420, 0.40f);
}

inline void chimePlayPreset(int hour24, const String &id) {
  if (!audioReady) return;
  es8311Volume(app.chimeVol <= 0 ? 70 : app.chimeVol);
  digitalWrite(PIN_PA_EN, HIGH);
  if (id == "bigben")        chimeBigBen(hour24);
  else if (id == "school")   chimeSchool(hour24);
  else if (id == "digital")  chimeDigital(hour24);
  else if (id == "marimba")  chimeMarimba(hour24);
  else                       chimeWestminster(hour24);
  delay(60);
  digitalWrite(PIN_PA_EN, LOW);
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
  cfg.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_TX | I2S_MODE_RX);
  cfg.sample_rate = 16000;
  cfg.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
  cfg.channel_format = I2S_CHANNEL_FMT_RIGHT_LEFT;
  cfg.communication_format = I2S_COMM_FORMAT_STAND_I2S;
  cfg.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
  cfg.dma_buf_count = 4;
  cfg.dma_buf_len = 128;
  cfg.tx_desc_auto_clear = true;
  i2s_pin_config_t pins = {};
  pins.mck_io_num = PIN_I2S_MCK;
  pins.bck_io_num = PIN_I2S_BCK;
  pins.ws_io_num = PIN_I2S_WS;
  pins.data_out_num = PIN_I2S_DO;   // ESP TX -> codec DSDIN
  pins.data_in_num = I2S_PIN_NO_CHANGE;
  if (i2s_driver_install(I2S_NUM_0, &cfg, 0, NULL) != ESP_OK) return false;
  if (i2s_set_pin(I2S_NUM_0, &pins) != ESP_OK) return false;
  i2s_set_clk(I2S_NUM_0, 16000, I2S_BITS_PER_SAMPLE_16BIT, I2S_CHANNEL_STEREO);
  return true;
}
