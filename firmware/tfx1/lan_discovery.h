#pragma once
#include <WiFi.h>
#include <WiFiUdp.h>

namespace lan_discovery {
constexpr uint16_t port = 42175;
constexpr char probePrefix[] = "TFX1-DISCOVER ";
constexpr char replyPrefix[] = "TFX1-HERE ";
constexpr size_t nonceLength = 32;

inline void tick(bool enabled) {
  static WiFiUDP udp;
  static bool listening = false;
  static uint32_t lastStart = 0, lastReply = 0;
  static IPAddress local;
  if (!enabled || WiFi.status() != WL_CONNECTED) {
    if (listening) udp.stop();
    listening = false;
    return;
  }
  IPAddress ip = WiFi.localIP();
  uint32_t now = millis();
  if (listening && ip != local) {
    udp.stop();
    listening = false;
  }
  if (!listening) {
    if (now - lastStart < 1000) return;
    lastStart = now;
    local = ip;
    listening = uint32_t(ip) && udp.begin(port);
    if (!listening) return;
  }
  constexpr size_t requestSize = sizeof(probePrefix) - 1 + nonceLength;
  int size = udp.parsePacket();
  if (!size) return;
  char request[requestSize + 1] = {};
  int received = udp.read(reinterpret_cast<uint8_t *>(request), requestSize);
  udp.flush();
  if (size != requestSize || received != size || now - lastReply < 120 ||
      memcmp(request, probePrefix, sizeof(probePrefix)-1) != 0) return;
  IPAddress source = udp.remoteIP(), mask = WiFi.subnetMask();
  if ((uint32_t(source) & uint32_t(mask)) != (uint32_t(ip) & uint32_t(mask))) return;
  const char *nonce = request + sizeof(probePrefix) - 1;
  if (strspn(nonce, "0123456789abcdef") != nonceLength) return;
  lastReply = now;
  if (udp.beginPacket(source, udp.remotePort())) {
    char reply[sizeof(replyPrefix) + nonceLength + 18] = {};
    int length = snprintf(reply, sizeof(reply), "%s%s %s", replyPrefix, nonce, WiFi.macAddress().c_str());
    if (length > 0 && size_t(length) < sizeof(reply))
      udp.write(reinterpret_cast<const uint8_t *>(reply), length);
    udp.endPacket();
  }
}
}
