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
#include <new>
#include "audio/audio_config.h"
#include "audio/es8311.h"
#include "audio/i2s_bus.h"
#include "audio/chime.h"
#include "audio/selftest.h"
#include "audio/speech_assets.h"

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
  if(!es8311::begin(0x01)) {
    i2s_bus::stop();
    audioError="i2c: codec initialization failed";
    return false;
  }

  pinMode(PIN_PA_EN, OUTPUT);
  digitalWrite(PIN_PA_EN, LOW);   // 平时关功放，只在出声时打开

  audioReady = true;
  audioError = "";
  Serial.println("[audio] ES8311 + I2S 就绪");
  return true;
}

// 播放报时预设。volume_pct 由后台下发（app.chimeVol）。
inline bool chimePlayPreset(int hour24, const String &id, int volume_pct = 80,
                            const weather_playback::Card *alert = nullptr) {
  if (!audioBegin()) return false;
  if (chime::play(hour24, id, volume_pct, alert)) return true;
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
enum class AudioKind : uint8_t { Tone, Hour, Alarm, Timer, Preview, Alert, Dynamic };
enum class AudioUse : uint8_t { Manual, Routine, Weather };
struct AudioRequest {
  AudioUse use;
  weather_playback::Card *alert; // owned by the worker after successful enqueue
  AudioKind kind;
  speech::Format format;
  int hour, volume;
  char preset[16], digest[65], commandId[37];
};
static QueueHandle_t audioQueue = nullptr;
static SemaphoreHandle_t audioHardware = nullptr;
bool fetchSpeechClip(const char *digest, speech::Format format, uint8_t *&data, size_t &bytes);
bool quietForPlayback(const AudioRequest &job);
void finishAudioRequest(const AudioRequest &job, const char *result, bool ok);

inline bool playSpeech(speech::Clip clip, int volume, const weather_playback::Card *alert) {
  if (!clip.data || !clip.bytes || !audioBegin()) return false;
  if(!es8311::volume(volume) || !es8311::mute(volume<=0)) {
    audioReady=false;audioError="i2c: codec volume or mute failed";
    return false;
  }
  if (volume <= 0) return true;
  digitalWrite(PIN_PA_EN, HIGH);
  delay(15);
  int16_t samples[256];
  bool ok = true;
  for (size_t i = 0; i < clip.bytes && ok;) {
    size_t count, frames;
    if (clip.format == speech::Format::MuLaw16) {
      count = min((size_t)256, clip.bytes - i);
      for (size_t j = 0; j < count; ++j) samples[j] = speech::decodeMuLaw(clip.data[i+j]);
      frames = count;
    } else {
      count = min((size_t)128, clip.bytes - i);
      speech::upsample(clip.data + i, clip.bytes - i, count, samples);
      frames = count * 2;
    }
    i += count;
    ok = i2s_bus::writeMono(samples, frames);
    if (ok && i == count && alert) weather_playback::firstOutput(alert);
  }
  delay(55); // drain outstanding DMA frames before disabling the amplifier
  digitalWrite(PIN_PA_EN, LOW);
  if (!ok) {
    audioError = "i2s: speech PCM write failed";
    i2s_bus::stop();
    audioReady = false;
  }
  return ok;
}

inline void audioTask(void *) {
  AudioRequest job;
  for (;;) {
    if (xQueueReceive(audioQueue, &job, portMAX_DELAY) != pdTRUE) continue;
    bool quiet=quietForPlayback(job);
    if (quiet || job.volume<=0) {
      delete job.alert; job.alert=nullptr;
      finishAudioRequest(job,quiet?"quiet":"muted",true);
      continue;
    }
    uint8_t *downloaded = nullptr;
    size_t bytes = 0;
    speech::Clip clip{};
    const char *result = "tone";
    switch (job.kind) {
      case AudioKind::Tone: break;
      case AudioKind::Hour:
        clip = speech::embedded[speech::hourlyIndex(job.hour)]; result = "hour_voice"; break;
      case AudioKind::Alarm: clip = speech::embedded[speech::Alarm]; result = "alarm_voice"; break;
      case AudioKind::Timer: clip = speech::embedded[speech::Timer]; result = "timer_voice"; break;
      case AudioKind::Preview: clip = speech::embedded[speech::Preview]; result = "preview_voice"; break;
      case AudioKind::Alert: clip = speech::embedded[speech::Alert]; result = "alert_voice"; break;
      case AudioKind::Dynamic:
        // The network fetch holds neither the app mutex nor the audio hardware lock.
        if (job.volume > 0 && fetchSpeechClip(job.digest, job.format, downloaded, bytes)) {
          clip = {downloaded, bytes, job.format};
          result = "dynamic_ok";
        } else {
          clip = speech::embedded[speech::Alert];
          result = "dynamic_fallback";
        }
        break;
    }
    xSemaphoreTake(audioHardware, portMAX_DELAY);
    while (aud::g_holdActive) delay(40);
    bool silenced = quietForPlayback(job);
    bool ok = silenced || (job.kind == AudioKind::Tone ? chimePlayPreset(job.hour, job.preset, job.volume, job.alert)
                                          : playSpeech(clip, job.volume, job.alert));
    if (job.alert) { weather_playback::finished(); delete job.alert; job.alert = nullptr; }
    xSemaphoreGive(audioHardware);
    free(downloaded);
    finishAudioRequest(job, !ok ? "audio_error" : silenced ? "quiet" : job.volume <= 0 ? "muted" : result, ok);
  }
}

inline void startAudioWorker() {
  audioHardware = xSemaphoreCreateMutex();
  audioQueue = xQueueCreate(24, sizeof(AudioRequest));
  if (!audioQueue || !audioHardware ||
      xTaskCreate(audioTask, "audio", 14336, nullptr, 1, nullptr) != pdPASS) {
    if (audioQueue) vQueueDelete(audioQueue);
    audioQueue = nullptr;
  }
}

inline bool queueAudio(AudioKind kind, int hour, int volume, const String &preset = "",
                       const String &id = "", const String &digest = "",
                       speech::Format format = speech::Format::Pcm8, const weather_playback::Card *alert = nullptr,
                       AudioUse use = AudioUse::Manual) {
  if (!audioQueue || preset.length() >= sizeof(AudioRequest::preset)) return false;
  AudioRequest job{};
  job.kind = kind;
  job.use = use;
  job.format = format;
  job.hour = hour;
  job.volume = volume;
  preset.toCharArray(job.preset, sizeof(job.preset));
  id.toCharArray(job.commandId, sizeof(job.commandId));
  if (kind == AudioKind::Dynamic && speech::digestId(digest.c_str()))
    digest.toCharArray(job.digest, sizeof(job.digest));
  if (alert && alert->event[0]) {
    job.alert = new (std::nothrow) weather_playback::Card(*alert);
    if (!job.alert) return false;
  }
  if (xQueueSend(audioQueue, &job, 0) == pdTRUE) return true;
  delete job.alert;
  return false;
}
