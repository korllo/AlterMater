#pragma once
#include <ArduinoJson.h>
#include <limits.h>

namespace device_policy {

inline int weatherNumber(JsonObjectConst weather, const char *key) {
  return weather[key].is<int>() ? weather[key].as<int>() : INT_MIN;
}

// Snapshots carry the complete array. Only the first four labels need RAM.
inline int openTodoCount(JsonArrayConst todos) {
  if (todos.isNull()) return -1;
  int open = 0;
  for (JsonObjectConst item : todos)
    if (!item.isNull() && !(item["done"] | false)) ++open;
  return open;
}

inline bool validSnapshot(JsonObjectConst doc) {
  return !doc.isNull() && doc["rev"].is<int>() && doc["changed"].is<bool>() &&
         doc["server_time"].is<long>() && doc["server_time"].as<long>() > 1600000000 &&
         doc["rev"].as<int>() >= 0 &&
         (!doc["changed"].as<bool>() || doc["settings"].is<JsonObject>());
}

template<typename Text>
inline void clockFields(JsonObjectConst doc, Text &face, Text &format) {
  if (doc["face"].is<const char *>()) face = doc["face"].as<const char *>();
  if (doc["time_format"].is<const char *>()) format = doc["time_format"].as<const char *>();
}

inline bool releaseManifest(JsonObjectConst manifest, const char *version, unsigned size,
                            const char *digest, const char *path) {
  return manifest["version"] == version && manifest["size"].is<unsigned>() &&
         manifest["size"].as<unsigned>() == size && manifest["sha256"] == digest &&
         manifest["url"] == path;
}

}  // namespace device_policy
