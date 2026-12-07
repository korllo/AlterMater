#pragma once
/*
 * 音频子系统 · 对外门面（2026-12 重构）
 *
 *   audio/audio_config.h   硬件常量（引脚、时钟）
 *   audio/es8311.h         编解码寄存器层
 *   audio/i2s_bus.h        I2S 传输层
 *   audio/chime.h          报时音色
 *   audio/selftest.h       分层自检
 *
 * 上层（主循环、串口命令、后台命令）只跟这个文件打交道：
 *   audioBegin()                     一次性初始化，失败可重试
 *   chimePlayPreset(hour, id, vol)   播报时（内部处理功放使能与音量）
 *   audioSelfTest()                  跑分层自检
 *
 */
#include "audio/audio_config.h"
#include "audio/es8311.h"
#include "audio/i2s_bus.h"
#include "audio/chime.h"
#include "audio/selftest.h"

inline bool audioReady = false;
inline const char *audioError = "";

// 初始化（幂等）。返回 false 时 audioError 说明卡在哪一层。
inline bool audioBegin() {
  if (audioReady && i2s_bus::g_ready) return true;
  audioReady = false;

  if (!es8311::present(PIN_I2C_SDA, PIN_I2C_SCL)) {
    audioError = "i2c: codec 无应答";
    return false;
  }
  if (!i2s_bus::begin()) {
    audioError = "i2s: 驱动安装失败";
    return false;
  }
  es8311::begin(0x01);

  pinMode(PIN_PA_EN, OUTPUT);
  digitalWrite(PIN_PA_EN, LOW);   // 平时关功放，只在出声时打开

  audioReady = true;
  audioError = "";
  Serial.println("[audio] ES8311 + I2S 就绪");
  return true;
}

// 播放报时预设。volume_pct 由后台下发（app.chimeVol）。
inline bool chimePlayPreset(int hour24, const String &id, int volume_pct = 80) {
  if (!audioBegin()) return false;
  if (chime::play(hour24, id, volume_pct)) return true;
  audioError = "i2s: PCM 写入不完整";
  i2s_bus::stop();
  audioReady = false;
  return false;
}

// 兼容旧调用（TONE 命令用）
inline void playNote(float f, uint16_t ms, float amp, float decay) {
  (void)decay;
  if (!audioBegin()) return;
  aud::tone(f, ms, amp);
}

inline void audioSelfTest() { aud::run(); }

// A single worker owns playback. The queue copies POD values; no String objects
// cross FreeRTOS queue boundaries. Remote commands report completion to sync.
struct AudioRequest {
  int hour;
  int volume;
  char preset[16];
  char commandId[37];
};
static QueueHandle_t audioQueue = nullptr;
static SemaphoreHandle_t audioHardware = nullptr;
void finishAudioRequest(const char *commandId, bool ok);

inline void audioTask(void *) {
  AudioRequest job;
  for (;;) {
    if (xQueueReceive(audioQueue, &job, portMAX_DELAY) != pdTRUE) continue;
    xSemaphoreTake(audioHardware, portMAX_DELAY);
    while (aud::g_holdActive) delay(40);
    bool ok = chimePlayPreset(job.hour, job.preset, job.volume);
    xSemaphoreGive(audioHardware);
    finishAudioRequest(job.commandId, ok);
  }
}

inline void startAudioWorker() {
  audioHardware = xSemaphoreCreateMutex();
  audioQueue = xQueueCreate(24, sizeof(AudioRequest));
  if (!audioQueue || !audioHardware ||
      xTaskCreate(audioTask, "chime", 6144, nullptr, 1, nullptr) != pdPASS) {
    if (audioQueue) vQueueDelete(audioQueue);
    audioQueue = nullptr;
  }
}

inline bool queueAudio(int hour, const String &preset, int volume, const String &id = "") {
  if (!audioQueue || preset.length() >= sizeof(AudioRequest::preset)) return false;
  AudioRequest job{};
  job.hour = hour;
  job.volume = volume;
  preset.toCharArray(job.preset, sizeof(job.preset));
  id.toCharArray(job.commandId, sizeof(job.commandId));
  return xQueueSend(audioQueue, &job, 0) == pdTRUE;
}
