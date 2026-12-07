/*
 * 界面层 v3：表盘库（翻页/指针/三环/极简/模块/像素）+ 状态/日历/天气/待办/倒计时
 * 所有表盘都是几何绘制，布局常量与 web/preview.js 对齐，预览即真机。
 */
#pragma once

#include <TFT_eSPI.h>
#include "config.h"
#include "net.h"
#include "font/font_main.h"

static TFT_eSprite spr(&tft);
static bool uiReady = false;
static const float PI_F = 3.14159265f;

// ---------------- 基础 ----------------
inline uint16_t stateColor(const String& s) {
  if (s == "thinking") return C_THINK;
  if (s == "writing")  return C_WRITE;
  if (s == "running")  return C_RUN;
  if (s == "done")     return C_DONE;
  if (s == "error")    return C_ERR;
  if (s == "confirm")  return C_CONFIRM;
  if (s == "off")      return C_OFF;
  return C_IDLE;
}

#define SPACE_W 6

static uint8_t curDatum = TL_DATUM;
inline void datum(uint8_t d) { curDatum = d; spr.setTextDatum(d); }

inline bool datumLeft(uint8_t d) {
  return d == TL_DATUM || d == ML_DATUM || d == BL_DATUM;
}
inline bool datumCenter(uint8_t d) {
  return d == TC_DATUM || d == MC_DATUM || d == BC_DATUM;
}

// 这套字库没有空格、省略号、破折号，遇到就会画成乱码，统一替换掉
inline String sanitize(const String& in) {
  String s = in;
  s.replace("\xE2\x80\xA6", "..");     // …
  s.replace("\xE2\x80\x94", "-");      // —
  s.replace("\xC2\xB7", "-");          // ·
  s.replace("\xE3\x80\x80", " ");      // 全角空格
  return s;
}

// 按词测量，空格的宽度由 SPACE_W 提供
inline int spacedWidth(const String& s) {
  int total = 0, words = 0, i = 0;
  while (i <= (int)s.length()) {
    int sp = s.indexOf(' ', i);
    String w = (sp < 0) ? s.substring(i) : s.substring(i, sp);
    if (w.length()) { total += spr.textWidth(w); words++; }
    if (sp < 0) break;
    i = sp + 1;
  }
  return total + (words > 1 ? SPACE_W * (words - 1) : 0);
}

// 统一文字入口：自动处理空格与缺字符，保持调用方设置的 datum/颜色
inline void DT(const String& raw, int x, int y) {
  String s = sanitize(raw);
  if (s.indexOf(' ') < 0) {
    spr.drawString(s, x, y);
    return;
  }

  int total = spacedWidth(s);
  int left;
  if (datumLeft(curDatum)) left = x;
  else if (datumCenter(curDatum)) left = x - total / 2;
  else left = x - total;

  int cx = left, i = 0;
  while (i <= (int)s.length()) {
    int sp = s.indexOf(' ', i);
    String w = (sp < 0) ? s.substring(i) : s.substring(i, sp);
    if (w.length()) {
      int ww = spr.textWidth(w);
      int wx = cx + (datumLeft(curDatum) ? 0 : (datumCenter(curDatum) ? ww / 2 : ww));
      spr.drawString(w, wx, y);
      cx += ww + SPACE_W;
    }
    if (sp < 0) break;
    i = sp + 1;
  }
}

inline String fitText(const String& in, int maxW) {
  String s = sanitize(in);
  if (spacedWidth(s) <= maxW) return s;
  while (s.length() > 1) {
    int cut = s.length() - 1;
    while (cut > 0 && (s[cut] & 0xC0) == 0x80) cut--;
    s.remove(cut);
    if (spacedWidth(s + "..") <= maxW) return s + "..";
  }
  return s;
}

inline void thickLine(int x0, int y0, int x1, int y1, int w, uint16_t col) {
  int dx = x1 - x0, dy = y1 - y0;
  int steps = max(abs(dx), abs(dy));
  int r = max(1, w / 2);
  if (steps == 0) { spr.fillCircle(x0, y0, r, col); return; }
  for (int i = 0; i <= steps; i++) {
    spr.fillCircle(x0 + dx * i / steps, y0 + dy * i / steps, r, col);
  }
}

// 0 弧度指向 12 点，顺时针
inline void arcThick(int cx, int cy, int r, int th, float a0, float a1, uint16_t col) {
  int rr = max(1, th / 2);
  float step = 3.0f / (float)r;
  if (a1 < a0) return;
  for (float a = a0; a <= a1; a += step) {
    spr.fillCircle(cx + (int)(sin(a) * r), cy - (int)(cos(a) * r), rr, col);
  }
}

// ---------------- 七段 ----------------
static const uint8_t SEG_MAP[10] = {0x3F, 0x06, 0x5B, 0x4F, 0x66, 0x6D, 0x7D, 0x07, 0x7F, 0x6F};

inline void segDigit(int x, int y, int w, int h, uint8_t m, uint16_t col, bool thin = false) {
  int t = thin ? max(3, h / 10) : max(3, h / 8);
  int hh = h / 2;
  if (m & 0x01) spr.fillRect(x + t, y, w - 2 * t, t, col);
  if (m & 0x02) spr.fillRect(x + w - t, y + t, t, hh - t, col);
  if (m & 0x04) spr.fillRect(x + w - t, y + hh, t, hh - t, col);
  if (m & 0x08) spr.fillRect(x + t, y + h - t, w - 2 * t, t, col);
  if (m & 0x10) spr.fillRect(x, y + hh, t, hh - t, col);
  if (m & 0x20) spr.fillRect(x, y + t, t, hh - t, col);
  if (m & 0x40) spr.fillRect(x + t, y + hh - t / 2, w - 2 * t, t, col);
}

inline int drawBigTime(const String& text, int cx, int y, int h, uint16_t col, bool thin = false) {
  int w = h * 5 / 10;
  int gap = max(2, w / 3);
  int colon = max(5, w * 10 / 22);
  int total = 0;
  for (unsigned int i = 0; i < text.length(); i++) total += (text[i] == ':') ? colon : (w + gap);
  total -= gap;
  int x = cx - total / 2;
  for (unsigned int i = 0; i < text.length(); i++) {
    char c = text[i];
    if (c == ':') {
      spr.fillCircle(x + colon / 2, y + h / 3, max(2, h / 16), col);
      spr.fillCircle(x + colon / 2, y + h * 2 / 3, max(2, h / 16), col);
      x += colon;
    } else if (c >= '0' && c <= '9') {
      segDigit(x, y, w, h, SEG_MAP[c - '0'], col, thin);
      x += w + gap;
    } else {
      x += w + gap;
    }
  }
  return total;
}

// ---------------- 3x5 点阵 ----------------
static const uint8_t PIX5[11][5] = {
  {0b111, 0b101, 0b101, 0b101, 0b111},
  {0b010, 0b110, 0b010, 0b010, 0b111},
  {0b111, 0b001, 0b111, 0b100, 0b111},
  {0b111, 0b001, 0b111, 0b001, 0b111},
  {0b101, 0b101, 0b111, 0b001, 0b001},
  {0b111, 0b100, 0b111, 0b001, 0b111},
  {0b111, 0b100, 0b111, 0b101, 0b111},
  {0b111, 0b001, 0b001, 0b001, 0b001},
  {0b111, 0b101, 0b111, 0b101, 0b111},
  {0b111, 0b101, 0b111, 0b001, 0b111},
  {0b000, 0b010, 0b000, 0b010, 0b000},
};

inline int pixIndex(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c == ':') return 10;
  return -1;
}

// ---------------- 时间与日期 ----------------
inline void localTm(struct tm& lt) {
  time_t t = localEpoch();
  gmtime_r(&t, &lt);
}

inline int wdMon(struct tm& lt) { return (lt.tm_wday + 6) % 7; }

inline void fmtDate(char* buf, size_t n, struct tm& lt) {
  int wd = wdMon(lt);
  if (app.localeEn)
    snprintf(buf, n, "%s, %s %d", WD_FULL(wd), MON_NAME(lt.tm_mon + 1), lt.tm_mday);
  else
    snprintf(buf, n, "%d月%d日 %s", lt.tm_mon + 1, lt.tm_mday, WD_FULL(wd));
}

inline int hour12(struct tm& lt) {
  int h = lt.tm_hour;
  if (app.timeFormat == "12h") { h = h % 12; if (h == 0) h = 12; }
  return h;
}

// ---------------- 顶栏 ----------------
inline void drawTopBar() {
  spr.fillCircle(232, 6, 3, app.online ? C_DONE : C_ERR);
}

// ---------------- 表盘：翻页 ----------------
inline void faceFlip(struct tm& lt) {
  const int cardY = 36, cardW = 100, cardH = 112, gap = 12;
  int x = (240 - (cardW * 2 + gap)) / 2;
  char pair[3];

  for (int k = 0; k < 2; k++) {
    snprintf(pair, sizeof(pair), "%02d", (k == 0) ? hour12(lt) : lt.tm_min);
    spr.fillRoundRect(x, cardY, cardW, cardH, 10, C_CARD);
    spr.drawRoundRect(x, cardY, cardW, cardH, 10, C_EDGE);
    spr.fillRect(x + 1, cardY + 56, cardW - 2, 2, C_SEAM);

    const int digitH = 62, digitW = 31, dgap = 8;
    int dx = x + (cardW - (digitW * 2 + dgap)) / 2;
    segDigit(dx, cardY + 25, digitW, digitH, SEG_MAP[pair[0] - '0'], C_TXT);
    segDigit(dx + digitW + dgap, cardY + 25, digitW, digitH, SEG_MAP[pair[1] - '0'], C_TXT);
    x += cardW + gap;
  }

  spr.fillRect(14, 160, 212, 3, C_SEAM2);
  int w = (212 * lt.tm_sec) / 60;
  if (w > 0) spr.fillRect(14, 160, w, 3, C_ACC);

  char d[48];
  fmtDate(d, sizeof(d), lt);
  datum(MC_DATUM);
  spr.setTextColor(C_TXT, C_BG);
  DT(d, 120, 184);

  if (app.city.length()) {
    spr.setTextColor(C_FAINT, C_BG);
    DT(app.city, 120, 208);
  }
}

// ---------------- 表盘：指针 ----------------
inline void faceAnalog(struct tm& lt) {
  const int cx = 120, cy = 120, R = 100;

  spr.drawCircle(cx, cy, R, C_EDGE);

  for (int i = 0; i < 60; i++) {
    float a = (i * 6) * PI_F / 180.0f;
    bool hourTick = (i % 5 == 0);
    int r1 = R - (hourTick ? 12 : 6);
    int r2 = R - 3;
    spr.drawLine(cx + (int)(sin(a) * r1), cy - (int)(cos(a) * r1),
                 cx + (int)(sin(a) * r2), cy - (int)(cos(a) * r2),
                 hourTick ? C_DIM : 0x18C3);
  }

  const int nums[3] = {12, 6, 9};
  const float angs[3] = {0.0f, PI_F, PI_F * 1.5f};
  datum(MC_DATUM);
  spr.setTextColor(C_TXT, C_BG);
  for (int i = 0; i < 3; i++) {
    char b[4];
    snprintf(b, sizeof(b), "%d", nums[i]);
    DT(b, cx + (int)(sin(angs[i]) * (R - 28)),
                   cy - (int)(cos(angs[i]) * (R - 28)));
  }

  spr.fillRoundRect(cx + 58, cy - 10, 32, 20, 4, 0x08A2);
  spr.drawRoundRect(cx + 58, cy - 10, 32, 20, 4, C_EDGE);
  char day[4];
  snprintf(day, sizeof(day), "%d", lt.tm_mday);
  datum(MC_DATUM);
  spr.setTextColor(C_TXT, C_BG);
  DT(day, cx + 74, cy);

  float hourA = (((lt.tm_hour % 12) + lt.tm_min / 60.0f) * 30.0f) * PI_F / 180.0f;
  float minA  = ((lt.tm_min + lt.tm_sec / 60.0f) * 6.0f) * PI_F / 180.0f;
  float secA  = (lt.tm_sec * 6.0f) * PI_F / 180.0f;

  thickLine(cx - (int)(sin(hourA) * 10), cy + (int)(cos(hourA) * 10),
            cx + (int)(sin(hourA) * 52), cy - (int)(cos(hourA) * 52), 6, C_TXT);
  thickLine(cx - (int)(sin(minA) * 12), cy + (int)(cos(minA) * 12),
            cx + (int)(sin(minA) * 76), cy - (int)(cos(minA) * 76), 4, C_TXT);
  thickLine(cx - (int)(sin(secA) * 16), cy + (int)(cos(secA) * 16),
            cx + (int)(sin(secA) * 84), cy - (int)(cos(secA) * 84), 2, C_ERR);

  spr.fillCircle(cx, cy, 5, C_ERR);
  spr.fillCircle(cx, cy, 2, C_BG);
}

// ---------------- 表盘：三环 ----------------
inline void faceRings(struct tm& lt) {
  const int cx = 120, cy = 118;
  int hh = lt.tm_hour % 12;
  if (hh == 0) hh = 12;

  float pHour = ((float)hh + lt.tm_min / 60.0f) / 12.0f;
  float pMin  = ((float)lt.tm_min + lt.tm_sec / 60.0f) / 60.0f;
  float pSec  = lt.tm_sec / 60.0f;

  int radii[3] = {86, 71, 56};
  float prog[3] = {pSec, pMin, pHour};
  uint16_t cols[3] = {C_IDLE, C_DONE, C_ERR};

  for (int i = 0; i < 3; i++) {
    arcThick(cx, cy, radii[i], 10, 0, PI_F * 2, C_SEAM2);
    if (prog[i] > 0.005f) arcThick(cx, cy, radii[i], 10, 0, PI_F * 2 * prog[i], cols[i]);
  }

  datum(MC_DATUM);
  char t[8];
  snprintf(t, sizeof(t), "%02d:%02d", hour12(lt), lt.tm_min);
  spr.setTextColor(C_TXT, C_BG);
  DT(t, cx, cy - 4);

  char d[48];
  fmtDate(d, sizeof(d), lt);
  spr.setTextColor(C_DIM, C_BG);
  DT(d, cx, cy + 22);
}

// ---------------- 表盘：极简 ----------------
inline void faceMinimal(struct tm& lt) {
  char t[8];
  snprintf(t, sizeof(t), "%02d:%02d", hour12(lt), lt.tm_min);
  drawBigTime(t, 120, 74, 80, C_TXT, false);

  char d[48];
  fmtDate(d, sizeof(d), lt);
  datum(MC_DATUM);
  spr.setTextColor(C_DIM, C_BG);
  DT(d, 120, 186);

  spr.fillRect(14, 206, 212, 2, C_SEAM2);
  int w = (212 * lt.tm_sec) / 60;
  if (w > 0) spr.fillRect(14, 206, w, 2, C_ACC);
}

// ---------------- 表盘：模块 ----------------
inline void miniIcon(int kind, int x, int y, uint16_t col) {
  if (kind == 0) {
    spr.drawLine(x - 5, y, x - 1, y + 4, col);
    spr.drawLine(x - 1, y + 4, x + 6, y - 4, col);
  } else if (kind == 1) {
    spr.drawCircle(x, y, 5, col);
    spr.drawLine(x, y - 2, x, y, col);
    spr.drawLine(x, y, x + 3, y + 1, col);
  } else {
    spr.drawCircle(x, y, 3, col);
    for (int a = 0; a < 360; a += 90) {
      float r = a * PI_F / 180.0f;
      spr.drawLine(x + (int)(cos(r) * 5), y + (int)(sin(r) * 5),
                   x + (int)(cos(r) * 7), y + (int)(sin(r) * 7), col);
    }
  }
}

inline void faceModular(struct tm& lt) {
  char d[48];
  fmtDate(d, sizeof(d), lt);
  datum(TL_DATUM);
  spr.setTextColor(C_DIM, C_BG);
  DT(fitText(d, 168), 16, 20);

  char wt[8];
  snprintf(wt, sizeof(wt), "%d°", app.temp);
  datum(TR_DATUM);
  spr.setTextColor(C_RUN, C_BG);
  DT(wt, 224, 20);

  char t[8];
  snprintf(t, sizeof(t), "%02d:%02d", hour12(lt), lt.tm_min);
  drawBigTime(t, 120, 66, 62, C_TXT);

  const int y = 168, cw = 68, gap = 10, x0 = (240 - cw * 3 - gap * 2) / 2;
  int open = 0;
  for (int i = 0; i < app.todoCount; i++) if (!app.todos[i].done) open++;
  int sec = currentTimer();

  char ov[8], tv[8], hv[8];
  snprintf(ov, sizeof(ov), "%d", open);
  snprintf(tv, sizeof(tv), "%02d:%02d", sec / 60, sec % 60);
  snprintf(hv, sizeof(hv), "%d°", app.whigh);

  const char* vals[3] = {ov, tv, hv};

  for (int i = 0; i < 3; i++) {
    int x = x0 + i * (cw + gap);
    spr.fillRoundRect(x, y, cw, 46, 10, C_CARD);
    spr.drawRoundRect(x, y, cw, 46, 10, C_EDGE);
    miniIcon(i, x + 13, y + 15, C_DIM);
    datum(MC_DATUM);
    spr.setTextColor(C_TXT, C_BG);
    DT(vals[i], x + cw / 2 + 6, y + 26);
  }
}

// ---------------- 表盘：像素 ----------------
static const uint8_t PIX57[11][7] = {
  {0b01110,0b10001,0b10011,0b10101,0b11001,0b10001,0b01110},
  {0b00100,0b01100,0b00100,0b00100,0b00100,0b00100,0b01110},
  {0b01110,0b10001,0b00001,0b00010,0b00100,0b01000,0b11111},
  {0b11111,0b00010,0b00100,0b00010,0b00001,0b10001,0b01110},
  {0b00010,0b00110,0b01010,0b10010,0b11111,0b00010,0b00010},
  {0b11111,0b10000,0b11110,0b00001,0b00001,0b10001,0b01110},
  {0b00110,0b01000,0b10000,0b11110,0b10001,0b10001,0b01110},
  {0b11111,0b00001,0b00010,0b00100,0b01000,0b01000,0b01000},
  {0b01110,0b10001,0b10001,0b01110,0b10001,0b10001,0b01110},
  {0b01110,0b10001,0b10001,0b01111,0b00001,0b00010,0b01100},
  {0b00000,0b00100,0b00100,0b00000,0b00100,0b00100,0b00000},
};

inline void facePixel(struct tm& lt) {
  char str[8];
  snprintf(str, sizeof(str), "%02d:%02d", hour12(lt), lt.tm_min);

  const int dot = 6, pitch = 8, cols = 29, y0 = 74;
  int cx = (240 - cols * pitch) / 2;
  int len = strlen(str);

  for (int i = 0; i < len; i++) {
    int gi = pixIndex(str[i]);
    if (gi < 0) continue;
    int wide = (str[i] == ':') ? 1 : 5;
    for (int r = 0; r < 7; r++) {
      for (int c = 0; c < wide; c++) {
        bool on = (str[i] == ':') ? (PIX57[gi][r] & 0b00100)
                                  : (PIX57[gi][r] & (1 << (4 - c)));
        if (!on) continue;
        spr.fillRoundRect(cx + c * pitch, y0 + r * pitch, dot, dot, 2, C_ACC);
      }
    }
    cx += (wide + 2) * pitch;
  }

  // 秒：12 颗指示灯，每颗 5 秒
  int lit = lt.tm_sec / 5;
  int gap = 18, startX = 120 - (11 * gap) / 2;
  for (int i = 0; i < 12; i++) {
    int r = (i == lit) ? 3 : 2;
    uint16_t col = (i < lit) ? C_ACC : (i == lit ? C_TXT : C_SEAM2);
    spr.fillCircle(startX + i * gap, 166, r, col);
  }

  char d[48];
  fmtDate(d, sizeof(d), lt);
  datum(MC_DATUM);
  spr.setTextColor(C_DIM, C_BG);
  DT(d, 120, 196);
}

// ---------------- 状态页 ----------------
inline void drawStateIcon(int cx, int cy, int r, const String& st, uint16_t col) {
  if (st == "done") {
    spr.drawCircle(cx, cy, r, col);
    spr.drawLine(cx - r / 2, cy, cx - r / 8, cy + r / 2, col);
    spr.drawLine(cx - r / 8, cy + r / 2, cx + r / 2, cy - r / 2, col);
  } else if (st == "error") {
    spr.drawCircle(cx, cy, r, col);
    spr.drawLine(cx - r / 2, cy - r / 2, cx + r / 2, cy + r / 2, col);
    spr.drawLine(cx + r / 2, cy - r / 2, cx - r / 2, cy + r / 2, col);
  } else if (st == "confirm") {
    spr.drawCircle(cx, cy, r, col);
    spr.fillRect(cx - 2, cy - r / 2, 4, r * 2 / 3, col);
    spr.fillCircle(cx, cy + r / 2, 3, col);
  } else if (st == "thinking") {
    spr.drawCircle(cx, cy, r, col);
    for (int i = 0; i < 3; i++) spr.fillCircle(cx - r / 2 + i * r / 2, cy, 3, col);
  } else if (st == "running" || st == "writing") {
    spr.drawCircle(cx, cy, r, col);
    for (int a = 0; a < 270; a += 12) {
      float rad = a * PI_F / 180.0f;
      spr.fillCircle(cx + (int)(cos(rad) * (r - 4)), cy + (int)(sin(rad) * (r - 4)), 2, col);
    }
  } else if (st == "off") {
    spr.drawFastHLine(cx - r / 2, cy, r, col);
  } else {
    spr.drawCircle(cx, cy, r, col);
  }
}

inline void pageAgent() {
  uint16_t col = stateColor(app.agent);
  drawStateIcon(120, 82, 30, app.agent, col);

  datum(MC_DATUM);
  spr.setTextColor(col, C_BG);
  DT(LS(app.agent.c_str(), app.agent.c_str()), 120, 136);

  spr.setTextColor(C_TXT, C_BG);
  String title = app.title.length() ? app.title : LL("waiting_task", "-");
  DT(fitText(title, 208), 120, 168);

  spr.setTextColor(C_DIM, C_BG);
  DT(fitText(app.detail, 208), 120, 194);
}

// ---------------- 日历 ----------------
inline void pageCalendar() {
  struct tm lt;
  localTm(lt);

  int y = app.calYear ? app.calYear : (lt.tm_year + 1900);
  int m = app.calMonth ? app.calMonth : (lt.tm_mon + 1);
  int today = app.calToday ? app.calToday : lt.tm_mday;
  if (!app.calRows) buildLocalCalendar(y, m, today);

  char head[32];
  if (app.localeEn) snprintf(head, sizeof(head), "%d %s", y, MON_NAME(m));
  else snprintf(head, sizeof(head), "%d年%d月", y, m);
  datum(TL_DATUM);
  spr.setTextColor(C_TXT, C_BG);
  DT(head, 16, 10);

  datum(TR_DATUM);
  spr.setTextColor(C_FAINT, C_BG);
  DT(WD_FULL(wdMon(lt)), 224, 10);

  spr.drawFastHLine(18, 40, 204, C_SEAM2);

  const int x0 = 20, cw = 29, y0 = 68, ch = 23;
  datum(MC_DATUM);
  for (int c = 0; c < 7; c++) {
    spr.setTextColor(C_FAINT, C_BG);
    DT(WD_SHORT(c), x0 + c * cw + cw / 2, 56);
  }

  for (int r = 0; r < app.calRows && r < 6; r++) {
    for (int c = 0; c < 7; c++) {
      int d = app.cal[r][c];
      if (!d) continue;
      int cx = x0 + c * cw + cw / 2;
      int cy = y0 + r * ch + ch / 2;
      char num[4];
      snprintf(num, sizeof(num), "%d", d);
      if (d == today) {
        spr.fillCircle(cx, cy, 10, C_ACC);
        spr.setTextColor(C_BG, C_ACC);
        DT(num, cx, cy);
      } else {
        spr.setTextColor((c >= 5) ? C_FAINT : C_TXT, C_BG);
        DT(num, cx, cy);
      }
    }
  }
}

// ---------------- 天气 ----------------
inline void pageWeather() {
  datum(TL_DATUM);
  spr.setTextColor(C_DIM, C_BG);
  DT(app.city.length() ? app.city : "—", 16, 14);

  if (app.aqi > 0) {
    char aq[16];
    snprintf(aq, sizeof(aq), "AQI %d", app.aqi);
    int w = spacedWidth(sanitize(aq)) + 16;
    uint16_t col = (app.aqi <= 50) ? C_DONE : (app.aqi <= 100) ? C_RUN
                  : (app.aqi <= 150) ? C_CONFIRM : C_ERR;
    spr.fillRoundRect(224 - w, 12, w, 24, 12, C_CARD);
    datum(TR_DATUM);
    spr.setTextColor(col, C_CARD);
    DT(aq, 216, 14);
  }

  char buf[8];
  snprintf(buf, sizeof(buf), "%d", app.temp);
  int tw = drawBigTime(buf, 108, 62, 64, C_RUN);
  datum(ML_DATUM);
  spr.setTextColor(C_RUN, C_BG);
  DT(app.wunit == "F" ? "°F" : "°", 108 + tw / 2 + 6, 76);

  datum(MC_DATUM);
  spr.setTextColor(C_TXT, C_BG);
  DT(app.wtext, 120, 152);

  if (app.humidity > 0) {
    char hb[32];
    snprintf(hb, sizeof(hb), "%s %d%%", LL("humidity", ""), app.humidity);
    spr.setTextColor(C_DIM, C_BG);
    DT(hb, 120, 178);
  }

  char lh[24];
  snprintf(lh, sizeof(lh), "%d° / %d°", app.wlow, app.whigh);
  datum(BL_DATUM);
  spr.setTextColor(C_DIM, C_BG);
  DT(lh, 16, 218);

  if (app.obsTime.length()) {
    datum(BR_DATUM);
    spr.setTextColor(C_FAINT, C_BG);
    DT(app.obsTime, 224, 218);
  }
}

// ---------------- 待办 ----------------
inline void pageTodo() {
  datum(TL_DATUM);
  spr.setTextColor(C_DIM, C_BG);
  int open = 0;
  for (int i = 0; i < app.todoCount; i++) if (!app.todos[i].done) open++;
  String head = String(LL("open_todos", "{n}"));
  head.replace("{n}", String(open));
  DT(head, 16, 32);

  if (app.todoCount == 0) {
    datum(MC_DATUM);
    spr.setTextColor(C_DIM, C_BG);
    DT(LL("no_todo", "—"), 120, 130);
    return;
  }

  for (int i = 0; i < app.todoCount && i < 4; i++) {
    int y = 72 + i * 34;
    if (app.todos[i].done) {
      spr.drawRect(16, y + 4, 12, 12, C_DONE);
      spr.drawLine(18, y + 10, 21, y + 13, C_DONE);
      spr.drawLine(21, y + 13, 26, y + 7, C_DONE);
    } else {
      spr.drawRect(16, y + 4, 12, 12, C_FAINT);
    }
    datum(TL_DATUM);
    spr.setTextColor(app.todos[i].done ? C_FAINT : C_TXT, C_BG);
    DT(fitText(app.todos[i].text, 178), 36, y);
  }
}

// ---------------- 倒计时 ----------------
inline void pageTimer() {
  datum(MC_DATUM);
  spr.setTextColor(C_DIM, C_BG);
  DT(app.timerLabel.length() ? app.timerLabel : LL("focus", "FOCUS"), 120, 46);

  char buf[8];
  int sec = currentTimer();
  snprintf(buf, sizeof(buf), "%02d:%02d", sec / 60, sec % 60);
  drawBigTime(buf, 120, 70, 58, app.timerRunning ? C_DONE : C_OFF);

  spr.setTextColor(app.timerRunning ? C_DONE : C_DIM, C_BG);
  const char* st = app.timerRunning ? LL("running_timer", "RUNNING")
                                    : (app.timerTotal ? LL("paused", "PAUSED")
                                                      : LL("not_started", "NOT SET"));
  DT(st, 120, 176);
}

// ---------------- 行情页 ----------------
inline const char* mkTag(const String& st) {
  if (st == "PRE") return "PRE";
  if (st == "REGULAR") return "LIVE";
  if (st == "POST") return "AH";
  if (st == "24H") return "24H";
  return "CLOSE";
}

inline uint16_t mkColor(const String& st) {
  if (st == "PRE") return C_RUN;
  if (st == "REGULAR") return C_DONE;
  if (st == "POST") return 0x5D3F;
  if (st == "24H") return C_DONE;
  return C_FAINT;
}

inline const char* mkExch(const String& ex, const String& st) {
  if (st == "24H") return "CRYPTO";
  if (ex.indexOf("Nasdaq") >= 0) return "NASDAQ";
  if (ex.indexOf("NYSE") >= 0) return "NYSE";
  if (ex.indexOf("BATS") >= 0) return "CBOE";
  if (ex.indexOf("ARCA") >= 0) return "ARCA";
  if (ex.length() == 0) return "";
  return "US";
}

inline void mkPrice(char* buf, size_t n, float v) {
  if (v >= 1000) snprintf(buf, n, "%.2f", v);
  else if (v >= 1) snprintf(buf, n, "%.2f", v);
  else snprintf(buf, n, "%.4f", v);
}

inline void pageMarket() {
  datum(TL_DATUM);
  spr.setTextColor(C_FAINT, C_BG);
  DT("MARKETS", 14, 2);
  spr.setTextColor(C_ACC, C_BG);
  DT(app.marketRange, 92, 2);

  if (app.marketCount == 0) {
    datum(MC_DATUM);
    spr.setTextColor(C_DIM, C_BG);
    DT(LL("market_empty", "No data"), 120, 124);
    return;
  }

  int cnt = app.marketCount > 3 ? 3 : app.marketCount;
  int h = (cnt >= 3) ? 62 : 80;
  const int x0 = 12, w = 216, gap = 7;
  int y = 24;

  for (int i = 0; i < cnt; i++) {
    MarketSym& m = app.market[i];
    bool up = (m.pct >= 0);
    uint16_t col = up ? (app.usColors ? C_DONE : C_ERR)
                     : (app.usColors ? C_ERR : C_DONE);   // 美国绿涨 / 中国红涨

    spr.fillRoundRect(x0, y, w, h, 10, C_CARD);

    // 第一行：ticker + 价格
    datum(TL_DATUM);
    spr.setTextColor(C_TXT, C_BG);
    DT(fitText(m.ticker.length() ? m.ticker : m.id, 78), x0 + 10, y + 3);

    char pb[16];
    mkPrice(pb, sizeof(pb), m.price);
    datum(TR_DATUM);
    spr.setTextColor(col, C_BG);
    DT(pb, x0 + w - 10, y + 3);

    // 第二行：交易所 · 状态 + 涨跌幅
    spr.fillCircle(x0 + 15, y + 33, 2, mkColor(m.state));
    datum(TL_DATUM);
    spr.setTextColor(C_FAINT, C_BG);
    DT(mkExch(m.exch, m.state), x0 + 22, y + 24);
    spr.setTextColor(mkColor(m.state), C_BG);
    DT(mkTag(m.state), x0 + 78, y + 24);

    char cb[16];
    snprintf(cb, sizeof(cb), "%+.2f%%", m.pct);
    datum(TR_DATUM);
    spr.setTextColor(col, C_BG);
    DT(cb, x0 + w - 10, y + 24);

    // 第三行：走势（面积 + 折线 + 昨收虚线）
    int gx = x0 + 10, gy = y + (cnt >= 3 ? 46 : 50);
    int gw = w - 20, gh = (cnt >= 3 ? 14 : 26);
    if (m.n >= 2) {
      float mn = m.series[0], mx = m.series[0];
      for (int k = 1; k < m.n; k++) {
        if (m.series[k] < mn) mn = m.series[k];
        if (m.series[k] > mx) mx = m.series[k];
      }
      if (m.prev > 0) {
        if (m.prev < mn) mn = m.prev;
        if (m.prev > mx) mx = m.prev;
      }
      float span = mx - mn;
      bool flat = span < 1e-4f;
      auto norm = [&](float v) -> float { return flat ? 0.5f : (v - mn) / span; };

      int px_ = gx, py_ = gy + gh - 1;
      for (int k = 0; k < m.n; k++) {
        int px = gx + (int)((long)k * (gw - 1) / (m.n - 1));
        int py = gy + gh - 1 - (int)(norm(m.series[k]) * (gh - 1));
        if (k > 0) {
          int lo = min(py_, py), hi = max(py_, py);
          for (int xx = (px_ + 1); xx <= px; xx++) {
            int yy = py_ + (long)(py - py_) * (xx - px_) / max(1, px - px_);
            spr.drawFastVLine(xx, yy + 1, gy + gh - yy - 1, C_SEAM2);
          }
          thickLine(px_, py_, px, py, 2, col);
        }
        px_ = px;
        py_ = py;
      }

      if (m.prev > 0 && !flat) {
        int by = gy + gh - 1 - (int)(norm(m.prev) * (gh - 1));
        for (int xx = gx; xx < gx + gw; xx += 4) {
          spr.drawFastHLine(xx, by, 2, C_FAINT);
        }
      }
    } else {
      datum(MC_DATUM);
      spr.setTextColor(C_FAINT, C_BG);
      DT(LL("market_warming", "sampling"), gx + gw / 2, gy + gh / 2 - 8);
    }

    y += h + gap;
  }
}

// ---------------- 闹钟覆盖层 ----------------
inline void drawAlarmOverlay() {
  if (!app.alarmActive) return;
  spr.fillSprite(C_BG);
  spr.drawCircle(120, 84, 26, C_RUN);
  spr.drawLine(120, 68, 120, 86, C_RUN);
  spr.drawLine(120, 86, 131, 92, C_RUN);

  datum(MC_DATUM);
  spr.setTextColor(C_RUN, C_BG);
  DT(LL("alarm", "ALARM"), 120, 136);
  spr.setTextColor(C_TXT, C_BG);
  DT(app.alarmTime, 120, 164);
  spr.setTextColor(C_DIM, C_BG);
  DT(app.alarmLabel, 120, 192);
}

// ---------------- 页面指示点 ----------------
static const char* PAGE_ORDER[] = {"agent", "clock", "calendar", "weather", "market", "todo", "timer"};
static const int PAGE_N = 7;

inline void pageDots() {
  int cur = 0;
  for (int i = 0; i < PAGE_N; i++) if (app.page == PAGE_ORDER[i]) cur = i;
  int gap = 11, base = 120 - (PAGE_N - 1) * gap / 2;
  for (int i = 0; i < PAGE_N; i++) {
    int r = (i == cur) ? 3 : 2;
    spr.fillCircle(base + i * gap, 230, r, (i == cur) ? C_ACC : C_SEAM2);
  }
}

// ---------------- 屏幕自检 ----------------
inline void drawSelfTest() {
  spr.fillSprite(TFT_BLACK);
  spr.drawRect(0, 0, 240, 240, TFT_WHITE);
  spr.drawRect(1, 1, 238, 238, TFT_WHITE);

  // 四角标记：用来确认画面没有偏移/裁切
  spr.fillRect(0, 0, 14, 3, TFT_RED);      spr.fillRect(0, 0, 3, 14, TFT_RED);
  spr.fillRect(226, 0, 14, 3, TFT_RED);    spr.fillRect(237, 0, 3, 14, TFT_RED);
  spr.fillRect(0, 237, 14, 3, TFT_RED);    spr.fillRect(0, 226, 3, 14, TFT_RED);
  spr.fillRect(226, 237, 14, 3, TFT_RED);  spr.fillRect(237, 226, 3, 14, TFT_RED);

  for (int i = 0; i <= 240; i += 10) {
    spr.drawFastHLine(i, 118, 2, 0x39E7);
    spr.drawFastVLine(118, i, 2, 0x39E7);
  }

  datum(MC_DATUM);
  spr.setTextColor(TFT_WHITE, TFT_BLACK);
  DT("240 x 240", 120, 96);
  spr.setTextColor(C_ACC, TFT_BLACK);
  DT("4 corners = edge", 120, 150);
  spr.pushSprite(0, 0);
}

// ---------------- 渲染入口 ----------------
inline void uiBegin() {
  spr.setColorDepth(16);
  if (!spr.createSprite(240, 240)) {
    LOGLN("sprite alloc failed");
    return;
  }
  spr.loadFont(FontMain);
  spr.fillSprite(C_BG);
  uiReady = true;
}

inline void drawWifiBoot() {
  tft.fillScreen(C_BG);
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(TFT_WHITE, C_BG);
  tft.drawString("TF-X1", 120, 66, 4);
  tft.drawString("Connecting to Wi-Fi", 120, 120, 2);
  tft.setTextColor(C_ACC, C_BG);
  tft.drawString("Hold touch 3s for Wi-Fi setup", 120, 183, 2);
}

inline void drawWifiSetup() {
  // Built-in GLCD font has a fixed six-pixel advance. At scale 3 the
  // twelve-character password occupies 216 of the panel's 240 pixels.
  tft.fillScreen(TFT_BLACK);
  tft.setTextDatum(TL_DATUM);
  tft.setTextFont(1);
  tft.setTextSize(2);
  tft.setTextColor(TFT_WHITE, TFT_BLACK);
  tft.drawString("Wi-Fi setup", 12, 12, 1);
  tft.setTextSize(1);
  tft.drawString("1. Join this network on your phone", 12, 45, 1);
  tft.setTextSize(3);
  tft.drawString(g_apSsid, 12, 62, 1);
  tft.setTextSize(2);
  tft.drawString("Hotspot password", 12, 102, 1);
  tft.setTextColor(TFT_YELLOW, TFT_BLACK);
  tft.setTextSize(3);
  tft.drawString(g_apPassword, 12, 127, 1);
  tft.setTextColor(TFT_WHITE, TFT_BLACK);
  tft.setTextSize(1);
  tft.drawString("2. Open in your phone browser", 12, 169, 1);
  tft.setTextSize(2);
  tft.drawString("http://" + WiFi.softAPIP().toString(), 12, 185, 1);
  const char *status = "Hold touch 3s to cancel";
  if (setupPhase == SetupPhase::Testing) status = "Testing home Wi-Fi...";
  if (setupPhase == SetupPhase::Failed) status = "Try again on your phone";
  if (setupPhase == SetupPhase::Joined) status = "Saved. Restarting...";
  if (setupPhase == SetupPhase::Cancel) status = "Returning to device...";
  tft.setTextSize(1);
  tft.drawString(status, 12, 220, 1);
}

inline void drawClockFace() {
  struct tm lt;
  localTm(lt);
  const String& f = app.face;
  if (f == "analog")       faceAnalog(lt);
  else if (f == "rings")   faceRings(lt);
  else if (f == "minimal") faceMinimal(lt);
  else if (f == "modular") faceModular(lt);
  else if (f == "pixel")   facePixel(lt);
  else                     faceFlip(lt);
}

inline void render(bool animate = true) {
  AppGuard lk;   // 与网络任务共享 app 状态
  if (g_portalActive || !uiReady) return;
  unsigned long _rt0 = millis();

  static String lastKey;
  static unsigned long lastRenderAt = 0;
  String key = app.page + "|" + (app.page == "clock" ? app.face : "");
  bool changed = (key != lastKey) && lastKey.length();
  lastKey = key;
  if (changed) {
    LOGF("[page] %s rev=%d 间隔=%lums heap=%u\n", app.page.c_str(), app.rev,
                  lastRenderAt ? (millis() - lastRenderAt) : 0,
                  (unsigned)ESP.getFreeHeap());
  }
  lastRenderAt = millis();

  spr.fillSprite(C_BG);
  drawTopBar();

  String p = app.page;
  if (p == "clock")          drawClockFace();
  else if (p == "calendar")  pageCalendar();
  else if (p == "weather")   pageWeather();
  else if (p == "market")    pageMarket();
  else if (p == "todo")      pageTodo();
  else if (p == "timer")     pageTimer();
  else                       pageAgent();

  // 灾害预警条：有预警时压在底部，盖住页码点（有告警比页码重要）
  if (app.alertCount > 0 && app.alertEvent.length()) {
    uint16_t bg = (app.alertSev == "Extreme" || app.alertSev == "Severe") ? 0xA000 : 0xB3E0;
    spr.fillRect(0, 220, 240, 20, bg);
    spr.setTextDatum(ML_DATUM);
    spr.setTextColor(TFT_WHITE, bg);
    spr.setTextFont(1);
    String txt = app.alertEvent;
    if (app.alertCount > 1) txt += " +" + String(app.alertCount - 1);
    spr.drawString(txt, 8, 230, 1);
  } else {
    pageDots();
  }
  drawAlarmOverlay();

  if (animate && changed) {
    // 从上往下分 8 条揭开，避免整屏硬切（越少越快）
    for (int i = 0; i < 8; i++) {
      int y = i * 30;
      spr.pushSprite(0, y, 0, y, 240, 30);
      delay(2);
    }
  } else {
    spr.pushSprite(0, 0);
  }

  app.renderMs = millis() - _rt0;
  app.lastRenderMs = millis();
  app.renderPage = app.page;
  app.renderCount++;
}
