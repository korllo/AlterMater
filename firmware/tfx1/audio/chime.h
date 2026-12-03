#pragma once
/*
 * 报时音色
 *
 * 五种预设共用一套"钟声合成"：基波 + 轻微非谐波 + 三次谐波，指数衰减，
 * 不同预设只改音高序列、衰减速度和敲击次数，听感区分明显。
 * 想换真实录音（16k/mono/16bit WAV），把 note() 换成 PCM 流即可，上层不动。
 */
#include <Arduino.h>
#include "audio_config.h"
#include "i2s_bus.h"
#include "es8311.h"

namespace chime {

// 音名（Hz）
constexpr float B3  = 246.94f, E4  = 329.63f, Fs4 = 369.99f, Gs4 = 415.30f;
constexpr float C5  = 523.25f, E5  = 659.25f, G5  = 783.99f, C6  = 1046.50f;

// 合成一个音：f 基频，ms 时长，amp 幅度，decay 衰减系数（越大越"短促"）
inline void note(float f, uint16_t ms, float amp, float decay) {
  if (!i2s_bus::g_ready) return;
  const int total = AUDIO_RATE * ms / 1000;
  int16_t buf[256];
  for (int i = 0; i < total; i += 256) {
    int n = (total - i) < 256 ? (total - i) : 256;
    for (int k = 0; k < n; k++) {
      float t = (float)(i + k) / AUDIO_RATE;
      float env = expf(-decay * t);
      float v = sinf(2 * PI * f * t) * 0.72f
              + sinf(2 * PI * f * 2.01f * t) * 0.20f   // 非谐波，像金属钟
              + sinf(2 * PI * f * 3.00f * t) * 0.06f;
      buf[k] = (int16_t)(v * env * amp * 30000);
    }
    i2s_bus::writeMono(buf, n);
  }
}

// 敲 N 下（12 小时制：1 点 1 下，12 点 12 下）
inline void strikes(int hour24, float f, uint16_t ms, float amp) {
  int n = hour24 % 12;
  if (n == 0) n = 12;
  for (int i = 0; i < n; i++) {
    note(f, ms, amp, 3.0f);
    delay(ms > 600 ? 260 : 200);
  }
}

// 1) Westminster Quarters（伦敦大本钟报时曲，公有领域）
inline void westminster(int hour24) {
  const float q[4] = {Gs4, Fs4, E4, B3};
  for (int i = 0; i < 4; i++) { note(q[i], 620, 0.45f, 3.2f); delay(90); }
  delay(320);
  strikes(hour24, E4, 760, 0.55f);
}

// 2) Big Ben：只敲低音大钟
inline void bigben(int hour24) { strikes(hour24, E4 * 0.5f, 1100, 0.62f); }

// 3) School bell：课间铃
inline void school(int hour24) {
  const float m[4] = {C5, E5, G5, C6};
  for (int i = 0; i < 3; i++)
    for (int k = 0; k < 4; k++) { note(m[k], 240, 0.40f, 5.0f); delay(60); }
  delay(300);
  strikes(hour24, C5, 520, 0.45f);
}

// 4) Digital：三连短提示音，最不扰人
inline void digital(int hour24) {
  int n = hour24 % 12;
  if (n == 0) n = 12;
  for (int i = 0; i < n; i++) {
    for (int b = 0; b < 3; b++) { note(C6, 90, 0.35f, 26.0f); delay(70); }
    delay(210);
  }
}

// 5) Marimba：木琴琶音，适合卧室
inline void marimba(int hour24) {
  const float m[4] = {C5, E5, G5, C6};
  for (int k = 0; k < 4; k++) { note(m[k], 300, 0.42f, 7.0f); delay(70); }
  delay(260);
  strikes(hour24, E5, 420, 0.40f);
}

/*
 * 播放入口。volume 由调用方给（后台"音量"），PA 在这里统一开关。
 * 返回 false 表示音频没起来（I2S 或 codec 未就绪）。
 */
inline bool play(int hour24, const String &id, int volume_pct) {
  if (!i2s_bus::g_ready) return false;
  es8311::volume(volume_pct);
  es8311::mute(false);
  digitalWrite(PIN_PA_EN, HIGH);
  delay(15);

  if (id == "bigben")       bigben(hour24);
  else if (id == "school")  school(hour24);
  else if (id == "digital") digital(hour24);
  else if (id == "marimba") marimba(hour24);
  else                      westminster(hour24);

  delay(40);
  digitalWrite(PIN_PA_EN, LOW);
  return true;
}

}  // namespace chime
