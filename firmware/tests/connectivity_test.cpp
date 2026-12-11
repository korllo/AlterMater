#include "../tfx1/device_policy.h"
#include <cassert>
#include <cstdint>

int main() {
  using device_policy::StationAction;
  device_policy::StationRecovery station;
  assert(station.poll(9999, false, false) == StationAction::None);
  assert(station.poll(10000, false, false) == StationAction::Connect);
  assert(station.poll(11000, false, true) == StationAction::None);
  assert(station.poll(55999, false, true) == StationAction::None);
  assert(station.poll(56000, false, true) == StationAction::Renew);
  assert(station.poll(56001, false, false) == StationAction::None);
  assert(station.poll(66000, false, false) == StationAction::Connect);
  assert(station.poll(67000, false, true) == StationAction::None);
  assert(station.poll(69000, true, true) == StationAction::None);
  assert(station.poll(70000, false, false) == StationAction::None);
  assert(station.poll(79000, false, false) == StationAction::Connect);
  assert(!device_policy::syncOffline(100, 100));
  assert(!device_policy::syncOffline(15099, 100));
  assert(device_policy::syncOffline(15100, 100));
  assert(!device_policy::syncOffline(5000, UINT32_MAX - 5000));
  assert(device_policy::syncOffline(11000, UINT32_MAX - 5000));

  device_policy::StationRecovery wraps;
  assert(wraps.poll(UINT32_MAX - 2000, true, true) == StationAction::None);
  assert(wraps.poll(5000, false, false) == StationAction::None);
  assert(wraps.poll(9000, false, false) == StationAction::Connect);
}
