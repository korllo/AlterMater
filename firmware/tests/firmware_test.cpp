// From repo root: c++ -std=c++17 -Ifirmware/tests/fakes -Itools/arduino-user/libraries/ArduinoJson/src firmware/tests/firmware_test.cpp -o firmware_test
#include "../tfx1/device_policy.h"
#include "../tfx1/sync_policy.h"
#include "../tfx1/audio/i2s_bus.h"
#include <assert.h>
#include <string.h>

static void clockAndSync() {
  using namespace device_policy;
  const int64_t boundary = 1700002800; // 2023-11-14 23:00 UTC
  assert(boundary % 3600 == 0);
  HourlyClock h;
  assert(!h.due(boundary - 4, 0, true));
  assert(h.due(boundary + 13, 0, true));
  h.lastPlayed = boundary / 3600;
  assert(!h.due(boundary + 14, 0, true));
  assert(!h.due(boundary - 1, 0, true));
  assert(!h.due(boundary + 5, 0, true));
  assert(!h.due(boundary + 3600 + 200, 0, true)); // expired
  assert(!h.due(boundary + 2 * 3600, 3600, true)); // timezone changed

  assert(timerSeconds(58, true, 100, 57100) == 1);
  assert(timerSeconds(58, true, 100, 58100) == 0);
  assert(timerSeconds(58, false, 100, 58100) == 58);
  assert(timerSeconds(4, true, UINT32_MAX - 499, 1500) == 2);
  assert(brightness(80, true, 22) == 15 && brightness(80, true, 6) == 15);
  assert(brightness(8, true, 22) == 8 && brightness(80, true, 7) == 80);
  assert(brightness(80, false, 23) == 80);
  assert(newer("tfx1-0.3.10", "tfx1-0.3.6"));
  assert(!newer("tfx1-0.3.4", "tfx1-0.3.6"));
  assert(!newer("tfx1-0.3.6", "tfx1-0.3.6"));
  assert(!newer("tfx1-0.4.1junk", "tfx1-0.3.6"));
  assert(uuid("ca5edf05-75d3-42c3-aa8a-f02b1b76faf1") && !uuid("xyz"));

  StaticJsonDocument<256> weather;
  weather["temp"]=nullptr; weather["humidity"]=0; weather["low"]=-3;
  weather["aqi"]=true;
  assert(weatherNumber(weather.as<JsonObjectConst>(),"temp")==INT_MIN);
  assert(weatherNumber(weather.as<JsonObjectConst>(),"high")==INT_MIN);
  assert(weatherNumber(weather.as<JsonObjectConst>(),"humidity")==0);
  assert(weatherNumber(weather.as<JsonObjectConst>(),"low")==-3);
  assert(weatherNumber(weather.as<JsonObjectConst>(),"aqi")==INT_MIN);

  StaticJsonDocument<1024> todoDoc;
  assert(openTodoCount(todoDoc.as<JsonArrayConst>()) == -1);
  JsonArray todos = todoDoc.to<JsonArray>();
  assert(openTodoCount(todos) == 0);
  for (int i = 0; i < 8; ++i) todos.createNestedObject()["done"] = i < 2;
  assert(openTodoCount(todos) == 6);  // includes items beyond the four label slots

  const char *face = "flip", *format = "24h";
  StaticJsonDocument<512> snapshot, heartbeat;
  snapshot["rev"] = 8; snapshot["changed"] = true; snapshot["server_time"] = 1800000000;
  snapshot.createNestedObject("settings");
  snapshot["face"] = "rings"; snapshot["time_format"] = "12h";
  assert(validSnapshot(snapshot.as<JsonObjectConst>()));
  clockFields(snapshot.as<JsonObjectConst>(), face, format);
  heartbeat["rev"] = 8; heartbeat["changed"] = false; heartbeat["server_time"] = 1800000001;
  assert(validSnapshot(heartbeat.as<JsonObjectConst>()));
  for (int i = 0; i < 4; ++i) clockFields(heartbeat.as<JsonObjectConst>(), face, format);
  assert(strcmp(face,"rings") == 0 && strcmp(format,"12h") == 0);
  face = "pixel"; // physical double tap before the next state snapshot
  clockFields(heartbeat.as<JsonObjectConst>(), face, format);
  assert(strcmp(face,"pixel") == 0);
  heartbeat.remove("server_time");
  assert(!validSnapshot(heartbeat.as<JsonObjectConst>()));
  heartbeat.clear();
  assert(!validSnapshot(heartbeat.as<JsonObjectConst>()));
}

static void releaseChecks() {
  using namespace device_policy;
  const char digest[] = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
  const char origin[] = "https://release.example";
  const char url[] = "https://release.example/firmware/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.bin";
  const char target[] = "tfx1-0.3.7", current[] = "tfx1-0.3.6";
  assert(releaseTarget(origin, url, digest, target, current));
  assert(!releaseTarget(origin, url, digest, current, current));
  assert(!releaseTarget("https://other.example", url, digest, target, current));
  assert(!releaseTarget(origin, url, "aabb", target, current));
  assert(!releaseTarget(origin, "https://release.example.evil/firmware/a.bin", digest, target, current));
  StaticJsonDocument<512> m;
  m["version"] = target; m["sha256"] = digest; m["size"] = 123;
  const char *path = url + strlen(origin);
  m["url"] = path;
  assert(releaseManifest(m.as<JsonObjectConst>(), target, 123, digest, path));
  assert(!releaseManifest(m.as<JsonObjectConst>(), target, 122, digest, path));
  assert(!releaseManifest(m.as<JsonObjectConst>(), current, 123, digest, path));
  m["sha256"] = "bad";
  assert(!releaseManifest(m.as<JsonObjectConst>(), target, 123, digest, path));
}

static void audioFailures() {
  int16_t pcm[8]{};
  pinFailure = true;
  assert(!i2s_bus::begin() && !installed);
  pinFailure = false; clockFailure = true;
  assert(!i2s_bus::begin() && !installed);
  clockFailure = false;
  assert(i2s_bus::begin() && installed);
  shortWrite = true;
  assert(!i2s_bus::writeMono(pcm, 8));
  shortWrite = false; writeResult = -1;
  assert(!i2s_bus::writeMono(pcm, 8));
  writeResult = ESP_OK;
  assert(i2s_bus::writeMono(pcm, 8));
  i2s_bus::stop();
  assert(!installed && !i2s_bus::writeMono(pcm, 8));
}

int main() { clockAndSync(); audioFailures(); releaseChecks(); }
