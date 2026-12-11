#pragma once
#include <stdint.h>
#include <ctype.h>
#include <string.h>

namespace device_policy {

inline bool syncOffline(uint32_t now, uint32_t failedAt) {
  return now - failedAt >= 15000;
}

enum class StationAction { None, Connect, Renew };

struct StationRecovery {
  uint32_t lastAttempt = 0;
  uint32_t dhcpSince = 0;
  bool waitingForIp = false;

  StationAction poll(uint32_t now, bool hasIp, bool associated) {
    if (hasIp) {
      lastAttempt = now;
      waitingForIp = false;
      return StationAction::None;
    }
    if (associated) {
      if (!waitingForIp) {
        dhcpSince = now;
        waitingForIp = true;
      }
      if (now - dhcpSince < 45000) return StationAction::None;
      waitingForIp = false;
      lastAttempt = now;
      return StationAction::Renew;
    }
    waitingForIp = false;
    if (now - lastAttempt < 10000) return StationAction::None;
    lastAttempt = now;
    return StationAction::Connect;
  }
};

inline int timerSeconds(int remaining, bool running, uint32_t anchor, uint32_t now) {
  if (!running || remaining <= 0) return remaining > 0 ? remaining : 0;
  uint32_t elapsed = (now - anchor) / 1000;
  return elapsed >= (uint32_t)remaining ? 0 : remaining - elapsed;
}

inline int brightness(int selected, bool nightMode, int hour) {
  return nightMode && (hour >= 22 || (hour >= 0 && hour < 7)) && selected > 15 ? 15 : selected;
}

// Only catch up the latest boundary, within two minutes. First valid time,
// timezone changes and backwards clock corrections never synthesize a chime.
struct HourlyClock {
  int64_t previous = -1;
  int64_t lastPlayed = -1;
  int64_t pending = -1;
  long offset = 0;
  bool due(int64_t utc, long zone, bool enabled) {
    if (utc <= 1600000000) return false;
    int64_t local = utc + zone;
    int64_t hour = local / 3600;
    bool crossed = previous >= 0 && zone == offset && hour > previous / 3600;
    if (!enabled || zone != offset || local < previous) pending = -1;
    else if (crossed) pending = hour;
    previous = local;
    offset = zone;
    return pending == hour && local % 3600 < 120 && hour > lastPlayed;
  }
};

inline bool uuid(const char *s) {
  if (!s || strlen(s) != 36) return false;
  for (int i = 0; i < 36; ++i) {
    bool sep = i == 8 || i == 13 || i == 18 || i == 23;
    if (sep ? s[i] != '-' : !isxdigit((unsigned char)s[i])) return false;
  }
  return true;
}

inline bool version(const char *s, unsigned parts[3]) {
  if (strncmp(s, "tfx1-", 5) != 0) return false;
  s += 5;
  for (int i = 0; i < 3; ++i) {
    if (!isdigit((unsigned char)*s)) return false;
    parts[i] = 0;
    while (isdigit((unsigned char)*s)) {
      parts[i] = parts[i] * 10 + (*s++ - '0');
      if (parts[i] > 65535) return false;
    }
    if (i < 2 && *s++ != '.') return false;
  }
  return *s == 0;
}

inline bool newer(const char *target, const char *current) {
  unsigned a[3], b[3];
  if (!version(target, a) || !version(current, b)) return false;
  for (int i = 0; i < 3; ++i) if (a[i] != b[i]) return a[i] > b[i];
  return false;
}

inline bool releaseTarget(const char *origin, const char *url, const char *digest,
                          const char *target, const char *current) {
  if (!newer(target, current) || strlen(digest) != 64) return false;
  for (unsigned i = 0; i < 64; ++i) {
    if (!isdigit((unsigned char)digest[i]) && (digest[i] < 'a' || digest[i] > 'f')) return false;
  }
  size_t prefix = strlen(origin);
  if (strncmp(url, origin, prefix) != 0 || strncmp(url + prefix, "/firmware/", 10) != 0) return false;
  const char *filename = url + prefix + 10;
  return strncmp(filename, digest, 64) == 0 && strcmp(filename + 64, ".bin") == 0;
}

}  // namespace device_policy
