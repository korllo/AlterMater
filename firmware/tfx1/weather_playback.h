#pragma once
#include <Arduino.h>

// Metadata belongs to one queued alert. A single worker owns the current playback.
// The UI and network task take short snapshots without blocking that worker on appLock.
namespace weather_playback {
struct Card {
  char event[112]{}, severity[20]{}, area[192]{}, ends[42]{}, id[37]{};
  bool preview = false;
};
static portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;
static Card visible;
static bool active = false;
static uint32_t began = 0, revision = 0;
static uint32_t renderedRevision = 0, renderedAt = 0; // UI task only

inline void firstOutput(const Card *card) {
  if (!card) return;
  uint32_t now = millis();
  portENTER_CRITICAL(&lock);
  visible = *card;
  active = true;
  began = now;
  ++revision;
  portEXIT_CRITICAL(&lock);
}

inline void finished() {
  portENTER_CRITICAL(&lock);
  if (active) { active = false; ++revision; }
  portEXIT_CRITICAL(&lock);
}

inline bool due(uint32_t now) {
  portENTER_CRITICAL(&lock);
  bool result = renderedRevision != revision || (active && now - renderedAt >= 100);
  portEXIT_CRITICAL(&lock);
  return result;
}

enum class Frame { Normal, Hold, Draw };
inline Frame frame(Card &out, uint32_t &elapsed, bool &newCard) {
  uint32_t now = millis();
  Frame result = Frame::Normal;
  portENTER_CRITICAL(&lock);
  newCard = renderedRevision != revision;
  if (active) {
    if (renderedRevision == revision && now - renderedAt < 100) result = Frame::Hold;
    else {
      result = Frame::Draw;
      out = visible;
      elapsed = now - began;
      renderedAt = now;
    }
  }
  renderedRevision = revision;
  portEXIT_CRITICAL(&lock);
  return result;
}

inline String report() {
  char id[sizeof(Card::id)]{};
  uint32_t elapsed = 0;
  uint32_t now = millis();
  portENTER_CRITICAL(&lock);
  if (active) {
    memcpy(id, visible.id, sizeof(id));
    elapsed = now - began;
  }
  portEXIT_CRITICAL(&lock);
  return id[0] ? String("&alert_playing=") + id + "&alert_elapsed=" + String(elapsed) : String();
}
}  // namespace weather_playback
