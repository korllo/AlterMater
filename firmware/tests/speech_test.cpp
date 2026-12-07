// c++ -std=c++17 firmware/tests/speech_test.cpp firmware/tfx1/speech_assets.cpp -o speech_test
#include "../tfx1/audio/speech_assets.h"
#include <cassert>
#include <cstring>

int main() {
  using namespace speech;
  for (int h = 0; h < 24; ++h) {
    unsigned index = hourlyIndex(h);
    assert(index + 1 == (h % 12 ? h % 12 : 12));
  }
  size_t total = 0;
  for (int i = 0; i < ClipCount; ++i) {
    const Clip &clip = embedded[i];
    assert(clip.format == Format::MuLaw16 && clip.bytes >= 8000 && clip.bytes <= 160000);
    size_t voiced = 0;
    for (size_t k = 0; k < clip.bytes; ++k) {
      int sample = decodeMuLaw(clip.data[k]);
      if (sample < -2560 || sample > 2560) ++voiced;
    }
    assert(voiced > 300);
    for (int j = 0; j < i; ++j)
      assert(clip.bytes != embedded[j].bytes || memcmp(clip.data, embedded[j].data, clip.bytes) != 0);
    total += clip.bytes;
  }
  assert(total < 512 * 1024);
  // Reference FNV-1a for all 256 codewords decoded to signed little-endian
  // 16-bit samples by Python audioop.ulaw2lin(bytes(range(256)), 2).
  uint32_t reference = 2166136261u;
  for (unsigned i = 0; i < 256; ++i) {
    uint16_t bits = (uint16_t)decodeMuLaw(i);
    reference = (reference ^ (bits & 255)) * 16777619u;
    reference = (reference ^ (bits >> 8)) * 16777619u;
  }
  assert(reference == 0x715d95a8);
  assert(decodeMuLaw(0) == -32124 && decodeMuLaw(128) == 32124);
  assert(decodeMuLaw(127) == 0 && decodeMuLaw(255) == 0);
  uint8_t pcm[] = {0, 128, 255};
  int16_t expected[] = {-32768, -16384, 0, 16256, 32512, 32512};
  int16_t out[6];
  upsample(pcm, 3, 1, out);
  upsample(pcm+1, 2, 2, out+2);
  assert(memcmp(out, expected, sizeof(out)) == 0);

  const char id[] = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
  assert(digestId(id));
  assert(!digestId("") && !digestId(nullptr) && !digestId("aa/bb"));
  char bad[66]; strcpy(bad, id); bad[0] = 'A'; assert(!digestId(bad));
  strcpy(bad, id); strcat(bad, "1"); assert(!digestId(bad));
  assert(validChunk(Format::MuLaw16, 960000, 0, 0, 16384));
  assert(validChunk(Format::MuLaw16, 960000, 960000, 959999, 1));
  assert(!validChunk(Format::MuLaw16, 960001, 0, 0, 1));
  assert(validChunk(Format::Pcm8, 480000, 0, 0, 16384));
  assert(validChunk(Format::Pcm8, 480000, 480000, 479999, 1));
  assert(!validChunk(Format::Pcm8, 480001, 0, 0, 1) && !validChunk(Format::Pcm8, 10, 0, 0, 0));
  assert(!validChunk(Format::Pcm8, 16385, 0, 0, 16385));
  assert(!validChunk(Format::Pcm8, 100, 101, 99, 1) && !validChunk(Format::Pcm8, 100, 100, 99, 2));
}
