#pragma once

// Included after the TFT sprite and text helpers in ui.h.
namespace weather_card {
constexpr uint16_t bg = 0x10c4;        // #101820
constexpr uint16_t white = 0xef9d;
constexpr uint16_t muted = 0xa5b7;
constexpr uint16_t coral = 0xfc0d;
constexpr uint16_t amber = 0xedce;
constexpr uint16_t aqua = 0x6e36;
constexpr uint16_t ice = 0x95fe;
constexpr int width = 204;
enum class Art { Water, Wind, Arc };

struct Layout {
  String event[2], area[2], severity, until;
  bool largeTitle = true;
  bool preview = false;
  uint16_t accent;
  Art art;
};

inline int textWidth(const String &s, bool large) {
  if (!large) return spacedWidth(s);
  int px = 0;
  for (size_t i = 0; i < s.length(); ++i)
    px += pgm_read_byte(fontdata[4].widthtbl + static_cast<unsigned char>(s[i]) - 32);
  return px;
}

inline void wrap(String text, bool large, String (&lines)[2]) {
  text.replace("\r", " "); text.replace("\n", " "); text.replace("\t", " ");
  text.trim();
  for (unsigned row = 0; row < 2; ++row) {
    lines[row] = "";
    if (textWidth(text, large) <= width) { lines[row] = text; text = ""; continue; }
    unsigned cut = 0, lastSpace = 0;
    const String suffix = row == 1 ? ".." : "";
    while (cut < text.length()) {
      unsigned end = cut + 1;
      while (end < text.length() && (static_cast<unsigned char>(text[end]) & 0xc0) == 0x80) ++end;
      if (textWidth(text.substring(0, end) + suffix, large) > width) break;
      if (text[cut] == ' ') lastSpace = cut;
      cut = end;
    }
    if (lastSpace && !row) cut = lastSpace;
    lines[row] = text.substring(0, cut);
    lines[row].trim();
    lines[row] += suffix;
    text.remove(0, cut);
    text.trim();
  }
}

inline Layout prepare(const weather_playback::Card &data) {
  Layout l;
  String event(data.event);
  for (size_t i = 0; i < event.length(); ++i)
    if (static_cast<unsigned char>(event[i]) < 32 || static_cast<unsigned char>(event[i]) > 126) l.largeTitle = false;
  wrap(event, l.largeTitle, l.event);
  wrap(String(data.area), false, l.area);
  l.severity = data.severity;
  l.severity.toUpperCase();
  l.preview = data.preview;
  l.accent = l.severity == "EXTREME" || l.severity == "SEVERE" ? coral : amber;
  event.toLowerCase();
  l.art = event.indexOf("flood") >= 0 ? Art::Water :
          (event.indexOf("wind") >= 0 || event.indexOf("gust") >= 0) ? Art::Wind : Art::Arc;

  String stamp(data.ends);
  if (stamp.length() >= 16 && stamp[4] == '-' && stamp[7] == '-' && (stamp[10] == 'T' || stamp[10] == ' ')) {
    String zone;
    if (stamp.endsWith("Z")) zone = "UTC";
    else {
      int offset = stamp.indexOf('+', 16);
      if (offset < 0) offset = stamp.indexOf('-', 16);
      if (offset >= 0) zone = stamp.substring(offset);
    }
    if (zone.length()) l.until = "UNTIL " + stamp.substring(0,10) + " " + stamp.substring(11,16) + " " + zone;
  }
  return l;
}

// Built-in fixed glyphs keep the timestamp and status within the margins.
inline void caption(const String &s, int x, int y, uint16_t color) {
  for (size_t i = 0; i < s.length() && x + 6 <= 222; ++i, x += 6)
    spr.drawChar(x, y, s[i], color, bg, 1);
}

inline void art(Art type, uint32_t elapsed, uint16_t accent) {
  float phase = (elapsed % 6000U) * (2 * PI_F / 6000);
  for (int layer = 0; layer < 3; ++layer) {
    uint16_t ink = type == Art::Arc ? accent : type == Art::Water ? aqua : ice;
    uint16_t color = spr.alphaBlend(115 + layer * 55, ink, bg);
    float oldX = 0, oldY = 0;
    for (int k = 0; k <= 36; ++k) {
      float t = k / 36.0f, x, y;
      if (type == Art::Water) {
        x = 20 + 200 * t;
        y = 108 + 14 * layer + 3.5f * sinf(8.5f * t - phase + layer * 0.6f);
      } else if (type == Art::Wind) {
        x = 21 + layer * 15 + 162 * t + 5 * sinf(phase + layer);
        y = 110 + 13 * layer - 6 * sinf(5.3f * t - phase * 0.35f + layer * 0.3f);
      } else {
        float a = (0.1f + t * 1.55f) * PI_F + phase + layer * 0.65f;
        x = 120 + (96 - 19 * layer) * cosf(a);
        y = 123 + (21 - 4 * layer) * sinf(a);
      }
      if (k) spr.drawWideLine(oldX, oldY, x, y, layer == 2 ? 2.0f : 1.4f, color, bg);
      oldX = x; oldY = y;
    }
  }
}

inline void draw(const weather_playback::Card &card, uint32_t elapsed, bool newCard) {
  static Layout l;
  // A higher-priority page can replace the card while its audio is still playing.
  if (!newCard && app.renderPage == "weather_alert") {
    spr.fillRect(18, 99, width, 48, bg);
    art(l.art, elapsed, l.accent);
    spr.pushSprite(18, 99, 18, 99, width, 48);
    return;
  }
  l = prepare(card);
  spr.fillSprite(bg);
  datum(TL_DATUM);
  spr.setTextSize(1);
  caption(l.preview ? "PREVIEW" : "NWS ALERT", 18, 16, muted);
  caption(l.severity, max(100, 222 - (int)l.severity.length() * 6), 16, l.accent);
  spr.setTextColor(white, bg);
  for (int i = 0; i < 2; ++i) {
    if (l.largeTitle) {
      int x = 18;
      for (size_t j = 0; j < l.event[i].length(); ++j)
        x += spr.drawChar(static_cast<uint8_t>(l.event[i][j]), x, 41 + i * 26, 4);
    } else DT(l.event[i], 18, 44 + i * 24);
  }
  art(l.art, elapsed, l.accent);
  spr.setTextColor(muted, bg);
  DT(l.area[0], 18, 152);
  DT(l.area[1], 18, 174);
  if (l.until.length()) {
    spr.drawFastHLine(18, 201, width, 0x3248);
    caption(l.until, 18, 213, white);
  }
  spr.pushSprite(0, 0);
}
}  // namespace weather_card
