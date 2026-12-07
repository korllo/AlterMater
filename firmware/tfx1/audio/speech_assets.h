#pragma once
#include <stddef.h>
#include <stdint.h>

namespace speech {
enum class Format : uint8_t { Pcm8, MuLaw16 };
struct Clip { const uint8_t *data; size_t bytes; Format format; };

inline int16_t decodeMuLaw(uint8_t byte) {
  unsigned code = (unsigned)(byte ^ 0xff);
  int magnitude = ((((code & 15) << 3) + 132) << ((code >> 4) & 7)) - 132;
  return (code & 128) ? -magnitude : magnitude;
}
// 0..11 hold complete English phrases for one through twelve o'clock.
enum Builtin { Alarm = 12, Timer, Preview, Alert, ClipCount };
extern const Clip embedded[ClipCount];

inline unsigned hourlyIndex(int hour24) { return (hour24 + 11) % 12; }
inline bool digestId(const char *s) {
  if (!s) return false;
  for (int i = 0; i < 64; ++i) {
    if (!((s[i] >= '0' && s[i] <= '9') || (s[i] >= 'a' && s[i] <= 'f'))) return false;
  }
  return s[64] == 0;
}

// Convert a block, using the next input sample across block boundaries.
inline void upsample(const uint8_t *pcm, size_t remaining, size_t count, int16_t *out) {
  for (size_t i = 0; i < count; ++i) {
    int a = (int)pcm[i] - 128;
    int b = (int)pcm[i + 1 < remaining ? i + 1 : i] - 128;
    out[2*i] = a * 256;
    out[2*i + 1] = (a + b) * 128;
  }
}

constexpr size_t maxChunkBytes = 16384;
inline bool validChunk(Format format, int total, int previousTotal, size_t offset, int count) {
  const size_t maxClipBytes = format == Format::MuLaw16 ? 960000 : 480000;
  return total > 0 && (size_t)total <= maxClipBytes &&
         (previousTotal == 0 || total == previousTotal) && offset < (size_t)total &&
         count > 0 && (size_t)count <= maxChunkBytes && (size_t)count <= (size_t)total - offset;
}
}  // namespace speech
