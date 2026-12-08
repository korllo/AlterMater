#pragma once
#include <stdint.h>

namespace device_policy {
// Called after a successful sync, when a cold-start clock can validate HTTPS.
struct BootReport {
  bool attempted=false, delivered=false;
  uint32_t lastTry=0;
  template<class Sender> void afterSync(uint32_t now,Sender send) {
    if(delivered || (attempted && now-lastTry<30000u)) return;
    attempted=true;lastTry=now;
    delivered=send();
  }
};
}
