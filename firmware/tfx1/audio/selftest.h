#pragma once
/*
 * 音频自检
 *
 * 目标：不开外壳、不接仪器，就能把"哪一层坏了"定位到具体一级。
 * 分层验证，每级给 PASS/FAIL，最后一行给结论。
 *
 * 串口执行：AUDTEST
 *
 * 说明：声音本身没法自证（芯片没有数字回环），所以最后三级是"出声让你听"，
 * 屏幕上会打印 STAGE 编号；你只需要回答"第几段有声音"。
 */
#include <Arduino.h>
#include "audio_config.h"
#include "es8311.h"
#include "i2s_bus.h"
#include "chime.h"

namespace aud {

inline int g_pass = 0;
inline int g_total = 0;

inline void verdict(const char *name, bool ok, const char *detail = "") {
  g_total++;
  if (ok) g_pass++;
  Serial.printf("[%s] %-22s %s\n", ok ? "PASS" : "FAIL", name, detail);
}

// 单音（自检用），不走预设那套包络
inline bool tone(float f, uint16_t ms, float amp = 0.9f) {
  if (!i2s_bus::g_ready) return false;
  const int total = AUDIO_RATE * ms / 1000;
  int16_t buf[256];
  for (int i = 0; i < total; i += 256) {
    int n = (total - i) < 256 ? (total - i) : 256;
    for (int k = 0; k < n; k++) {
      float t = (float)(i + k) / AUDIO_RATE;
      buf[k] = (int16_t)(sinf(2 * PI * f * t) * amp * 30000);
    }
    if (!i2s_bus::writeMono(buf, n)) return false;
  }
  return true;
}

// 响 n 声：第几段响几声，人耳不用看表就能记住
inline bool beeps(int n, float f = 700.0f) {
  for (int i = 0; i < n; i++) {
    if (!tone(f, 320, 0.95f)) return false;
    delay(240);
  }
  return true;
}


// 扫描 REG0D（模拟供电位），用 ADC 是否有数据作为"模拟通路是否活着"的判据。
// ADC 能出数据 = 模拟偏置/参考真的起来了，此时 DAC 大概率也能输出。
inline void powerScan() {
  es8311::write(0x0E, 0x02);
  es8311::write(0x14, 0x1A);
  es8311::write(0x17, 0xC8);
  es8311::mute(false);
  es8311::volume(100);

  const uint8_t cands[] = {0xFB, 0xFA, 0xF9, 0xFD, 0xFF, 0x03, 0x01, 0x3D};
  int16_t mic[256];
  Serial.println("\n-- 模拟上电扫描（ADC 有数据 = 模拟通路活着）--");
  for (uint8_t v : cands) {
    es8311::write(0x0D, v);
    delay(120);
    int got = i2s_bus::readMono(mic, 256, 300);
    double ss = 0;
    int peak = 0;
    for (int i = 0; i < got; i++) {
      ss += (double)mic[i] * mic[i];
      if (abs(mic[i]) > peak) peak = abs(mic[i]);
    }
    int rms = got ? (int)sqrt(ss / got) : -1;
    Serial.printf("  0x%02X -> %d 点  rms=%-5d peak=%-5d %s\n",
                  v, got, rms, peak, rms > 0 ? "← 有数据" : "");
  }
  es8311::write(0x0D, 0x01);
  es8311::write(0x0E, 0x02);
  Serial.println("-- 扫描结束 --\n");
}


// 持续放音（拍照/量电压用）。在独立任务里跑，串口和界面不受影响。
inline volatile bool g_holdRun = false;
inline volatile bool g_holdActive = false;
inline volatile unsigned long g_holdUntil = 0;

inline void holdTask(void *) {
  es8311::volume(100);
  es8311::mute(false);
  digitalWrite(PIN_PA_EN, HIGH);
  while (g_holdRun && millis() < g_holdUntil && tone(700.0f, 400, 0.95f)) {}
  digitalWrite(PIN_PA_EN, LOW);
  g_holdRun = false;
  g_holdActive = false;
  Serial.println("HOLD: 结束");
  vTaskDelete(nullptr);
}

inline void holdStart(int seconds, float freq_hz) {
  if (!i2s_bus::g_ready) return;
  if (g_holdRun) { g_holdUntil = millis() + (unsigned long)seconds * 1000UL; return; }
  (void)freq_hz;
  g_holdRun = true;
  g_holdActive = true;
  g_holdUntil = millis() + (unsigned long)seconds * 1000UL;
  if (xTaskCreatePinnedToCore(holdTask, "hold", 4096, nullptr, 1, nullptr, 0) != pdPASS) {
    g_holdRun = false;
    g_holdActive = false;
  }
}

inline void holdStop() {
  g_holdRun = false;
}

inline void run() {
  g_pass = 0;
  g_total = 0;
  Serial.println("\n===== AUDIO SELFTEST =====");

  // 1. I2C：codec 在不在总线上
  bool i2c = es8311::present(PIN_I2C_SDA, PIN_I2C_SCL);
  char buf[48];
  snprintf(buf, sizeof(buf), "addr=0x%02X sda=%d scl=%d", ES8311_ADDR, PIN_I2C_SDA, PIN_I2C_SCL);
  verdict("I2C 应答", i2c, buf);
  if (!i2c) {
    Serial.println("结论：codec 不在总线上，先查供电/焊接，后面都不用测");
    return;
  }

  // 2. 寄存器：初始化后逐项核对
  es8311::begin(0x01);
  struct { uint8_t reg, want; const char *name; } checks[] = {
    {0x00, 0x80, "CSM_ON(上电)"},
    {0x01, 0x3F, "时钟全开"},
    {0x02, 0x08, "pre_multi=2x"},
    {0x04, 0x20, "dac_osr=0x20"},
    {0x08, 0xFF, "LRCK 分频"},
    {0x09, 0x0C, "SDPIN 16bit"},
    {0x0A, 0x0C, "SDPOUT 16bit"},
    {0x0D, 0x01, "模拟上电"},
  };
  int bad = 0;
  for (auto &c : checks) {
    uint8_t got = es8311::read(c.reg);
    if (got != c.want) {
      bad++;
      snprintf(buf, sizeof(buf), "reg%02X 期望 %02X 实际 %02X", c.reg, c.want, got);
      verdict(c.name, false, buf);
    }
  }
  verdict("寄存器配置", bad == 0, bad ? "见上面逐项" : "8 项全部一致");

  // 3. 静音位
  uint8_t r31 = es8311::read(0x31);
  snprintf(buf, sizeof(buf), "reg31=0x%02X（bit5/6 必须为 0）", r31);
  verdict("DAC 静音位", (r31 & 0x60) == 0, buf);

  // 4. I2S 安装
  bool i2s = i2s_bus::begin();
  snprintf(buf, sizeof(buf), "mck=%d bck=%d ws=%d tx=%d rx=%d",
           PIN_I2S_MCK, PIN_I2S_BCK, PIN_I2S_WS, PIN_I2S_DO, PIN_I2S_DI);
  verdict("I2S 驱动", i2s, buf);
  if (!i2s) {
    Serial.println("结论：I2S 装不起来，检查引脚是否被占用");
    return;
  }

  // 5-6. 出声：每段响几声 = 第几段，人耳按"几声"回答即可
  es8311::volume(100);
  es8311::mute(false);
  pinMode(PIN_PA_EN, OUTPUT);

  Serial.println("下面依次响 1/2/3/4/5 声，请记住\"哪一段响了\"");
  delay(600);

  struct { uint8_t power; bool pa; int n; const char *label; } stages[] = {
    {0x01, true,  1, "B1 模拟上电=0x01 功放=高"},
    {0x03, true,  2, "B2 模拟上电=0x03 功放=高"},
    {0xFA, true,  3, "B3 模拟上电=0xFA 功放=高"},
    {0x01, true,  4, "C1 回 0x01，功放=高（复核）"},
    {0x01, false, 5, "C2 回 0x01，功放=低（极性）"},
  };
  for (auto &st : stages) {
    es8311::write(0x0D, st.power);
    digitalWrite(PIN_PA_EN, st.pa ? HIGH : LOW);
    delay(40);
    Serial.printf("STAGE %d 声｜%s\n", st.n, st.label);
    verdict(st.label, beeps(st.n), "PCM TX");
    delay(900);
  }
  digitalWrite(PIN_PA_EN, LOW);
  es8311::write(0x0D, 0x01);  // 自检结束后恢复正常播放所需的模拟供电。

  // 7. 顺带看 ADC 是否还在出数据（能出说明时钟链路是通的）
  es8311::write(0x0E, 0x02);
  es8311::write(0x14, 0x1A);
  es8311::write(0x17, 0xC8);
  int16_t mic[256];
  int got = i2s_bus::readMono(mic, 256, 200);
  double ss = 0;
  for (int i = 0; i < got; i++) ss += (double)mic[i] * mic[i];
  int rms = got ? (int)sqrt(ss / got) : -1;
  snprintf(buf, sizeof(buf), "读到 %d 点，rms=%d", got, rms);
  Serial.printf("[INFO] %-22s %s\n", "ADC 回读", buf);   // 参考项，不计入通过率

  Serial.printf("===== %d/%d PASS =====\n", g_pass, g_total);
  if (g_pass == g_total) {
    Serial.println("I2C、寄存器与 I2S 初始化通过。扬声器输出以实际试听为准。");
  } else {
    Serial.println("结论：见上面 FAIL 项。");
  }
  Serial.println("请回答：第几声有响？（1/2/3/4/5，都没响就说\"全都没\"）\n");
}

}  // namespace aud
