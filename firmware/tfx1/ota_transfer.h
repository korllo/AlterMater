#pragma once
#include <stddef.h>
#include <stdint.h>

namespace device_ota {
// Retry from the first byte not yet written. A partial response is real progress.
struct TransferWindow {
  size_t offset=0, window=32768;
  uint8_t failures=0, clean=0;
  uint32_t began,lastProgress;
  explicit TransferWindow(uint32_t now):began(now),lastProgress(now) {}
  bool expired(uint32_t now) const {
    return now-began>=12*60*1000u || now-lastProgress>=120000u || failures>=16;
  }
  size_t end(size_t total) const {
    return offset+(total-offset<window ? total-offset : window)-1;
  }
  void wrote(size_t count,uint32_t now) {
    offset+=count;
    lastProgress=now;
    failures=0;
  }
  void complete(bool full,bool progressed) {
    if(full) {
      if(++clean>=3) { if(window<65536) window*=2;clean=0; }
    } else {
      clean=0;
      if(window>4096) window/=2;
      if(!progressed && failures<16) ++failures;
    }
  }
  unsigned backoff() const {
    return failures>=5 ? 4000u : failures ? 250u<<(failures-1) : 0;
  }
};
} // namespace device_ota
