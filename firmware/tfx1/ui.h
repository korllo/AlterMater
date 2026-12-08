/*
 * 界面层 v3：表盘库（翻页/指针/三环/极简/模块/像素）+ 状态/日历/天气/待办/倒计时
 * 所有表盘都是几何绘制，布局常量与 web/preview.js 对齐，预览即真机。
 */
#pragma once

#include <TFT_eSPI.h>
#include "config.h"
#include "net.h"
#include "font/font_main.h"
#include "clock_faces.h"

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

// ---------------- 时间与日期 ----------------
inline void localTm(struct tm& lt) {
  time_t t = localEpoch();
  gmtime_r(&t, &lt);
}

inline int wdMon(struct tm& lt) { return (lt.tm_wday + 6) % 7; }

// ---------------- 顶栏 ----------------
inline void drawTopBar() {
  spr.fillCircle(232, 6, 3, app.online ? C_DONE : C_ERR);
}

// Adapter for the 16-bit sprite. Thin masks, circles and round-ended strokes
// blend against the already composed pixel, including the flip card's two tones.
struct ClockCanvas {
  static uint16_t rgb(uint32_t c) {
    return ((c >> 8) & 0xf800) | ((c >> 5) & 0x07e0) | ((c >> 3) & 0x001f);
  }
  void fill(uint32_t color) { spr.fillSprite(rgb(color)); }
  void rect(int x,int y,int w,int h,uint32_t color) { spr.fillRect(x,y,w,h,rgb(color)); }
  void round(int x,int y,int w,int h,int radius,uint32_t color) {
    spr.fillSmoothRoundRect(x,y,w,h,radius,rgb(color));
  }
  void dot(float x,float y,float r,uint32_t color) { spr.drawSpot(x,y,r,rgb(color)); }
  void line(float x,float y,float ex,float ey,float w,uint32_t color) {
    spr.drawWideLine(x,y,ex,ey,w,rgb(color));
  }
  void arc(int cx,int cy,int radius,int width,int sweep,uint32_t color,uint32_t bg) {
    uint16_t ink=rgb(color);
    int outer=radius+width/2, inner=outer-width+1;
    if (sweep>=360) {
      spr.drawArc(cx,cy,outer,inner,0,360,ink,rgb(bg));
      return;
    }
    // TFT_eSPI's zero is six o'clock. A start angle larger than the end wraps.
    spr.drawArc(cx,cy,outer,inner,180,(180+sweep)%360,ink,rgb(bg));
    float a=sweep*PI_F/180;
    dot(cx,cy-radius,(width-1)*.5f,color);
    dot(cx+radius*sinf(a),cy-radius*cosf(a),(width-1)*.5f,color);
  }
  void text(const char *value,int x,int y,int maxWidth,clock_faces::Align align,
            uint32_t color,uint32_t bg) {
    if (!value || !*value) return;
    datum(align==clock_faces::Align::Left ? ML_DATUM :
          align==clock_faces::Align::Right ? MR_DATUM : MC_DATUM);
    spr.setTextColor(rgb(color),rgb(bg));
    DT(fitText(value,maxWidth),x,y);
  }
  void digit(int x,int y,const clock_numerals::FaceFont &font,int index,uint32_t color) {
    uint16_t ink=rgb(color);
    const uint8_t *run=font.runs+font.offsets[index];
    for (int row=0;row<font.h;++row) {
      for (int col=0;col<font.w;) {
        unsigned byte=*run++, n=(byte>>4)+1, alpha=byte&15;
        if (alpha==15) spr.drawFastHLine(x+col,y+row,n,ink);
        else if (alpha) {
          for (unsigned i=0;i<n;++i) {
            int px=x+col+i, py=y+row;
            spr.drawPixel(px,py,spr.alphaBlend(alpha*17,ink,spr.readPixel(px,py)));
          }
        }
        col+=n;
      }
    }
  }
};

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

inline const char *reminderName(reminders::Kind kind) {
  if (app.localeEn) return local_reminders::name(kind);
  return kind==reminders::Kind::Focus ? "专注" : kind==reminders::Kind::Timer ? "倒计时" : "闹钟";
}

inline void drawNextReminder() {
  int64_t utc=time(nullptr);
  auto e=local_reminders::upcoming();
  spr.drawFastHLine(14,174,212,C_SEAM2);
  datum(ML_DATUM);
  spr.setTextColor(C_DIM,C_BG);
  DT(app.localeEn?"Up next":"下一项",15,186);
  if (!local_reminders::allowed()) {
    datum(MR_DATUM); DT(app.localeEn?"Quiet":"免打扰",225,186);
  }
  datum(ML_DATUM); spr.setTextColor(C_TXT,C_BG);
  if (!reminders::clockReady(utc)) { DT(app.localeEn?"Waiting for clock":"等待校时",15,207); return; }
  if (e.kind==reminders::Kind::None) { DT(app.localeEn?"No reminders":"暂无提醒",15,207); return; }
  int minute=(e.due+app.tzOffset)%86400/60;
  char stamp[12]; snprintf(stamp,sizeof stamp,"%02d:%02d",minute/60,minute%60);
  const char *label=(!local_reminders::schedule.quiet.hideLabels && e.label && *e.label)
                      ? e.label:reminderName(e.kind);
  int minutes=(e.due-utc+59)/60;
  char relative[30];
  if (minutes>=1440) snprintf(relative,sizeof relative,app.localeEn?"in %dd %dh":"%d天%d小时后",minutes/1440,(minutes/60)%24);
  else if (minutes>=60) snprintf(relative,sizeof relative,app.localeEn?"in %dh %dm":"%d小时%d分后",minutes/60,minutes%60);
  else snprintf(relative,sizeof relative,app.localeEn?"in %dm":"%d分钟后",minutes);
  int limit=max(58,204-spacedWidth(relative));
  DT(fitText(String(stamp)+" "+label,limit),15,207);
  datum(MR_DATUM);spr.setTextColor(C_ACC,C_BG);DT(relative,225,207);
}

// ---------------- 日历 ----------------
inline void pageCalendar() {
  struct tm lt;
  localTm(lt);

  if (!reminders::clockReady(time(nullptr))) { drawNextReminder(); return; }
  int y=lt.tm_year+1900, m=lt.tm_mon+1, today=lt.tm_mday;
  if (!app.calRows || app.calYear!=y || app.calMonth!=m || app.calToday!=today)
    buildLocalCalendar(y,m,today);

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

  const int x0 = 20, cw = 29, y0 = 56, ch = 19;
  datum(MC_DATUM);
  for (int c = 0; c < 7; c++) {
    spr.setTextColor(C_FAINT, C_BG);
    DT(WD_SHORT(c), x0 + c * cw + cw / 2, 48);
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
  drawNextReminder();
}

// ---------------- 天气 ----------------
inline void pageWeather() {
  datum(TL_DATUM);
  spr.setTextColor(C_DIM, C_BG);
  DT(app.city.length() ? app.city : "—", 16, 14);

  if (app.aqi >= 0) {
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

  if(app.temp==INT_MIN) {
    spr.fillRoundRect(98,88,44,5,2,C_DIM);
  } else {
    char buf[12];
    snprintf(buf,sizeof(buf),"%d",app.temp);
    int tw=drawBigTime(buf,108,62,64,C_RUN);
    datum(ML_DATUM);
    spr.setTextColor(C_RUN,C_BG);
    DT(app.wunit=="F" ? "°F" : "°",108+tw/2+6,76);
  }

  datum(MC_DATUM);
  spr.setTextColor(C_TXT, C_BG);
  DT(app.wtext, 120, 152);

  if (app.humidity >= 0) {
    char hb[32];
    snprintf(hb, sizeof(hb), "%s %d%%", LL("humidity", ""), app.humidity);
    spr.setTextColor(C_DIM, C_BG);
    DT(hb, 120, 178);
  }

  String lh=(app.wlow==INT_MIN ? String("—") : String(app.wlow)+"°") + " / " +
            (app.whigh==INT_MIN ? String("—") : String(app.whigh)+"°");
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
  using reminders::Phase;
  const auto phase=local_reminders::focus.saved.phase;
  bool active=phase==Phase::Running || phase==Phase::Paused;
  bool showFocus=active || !app.timerTotal || (phase==Phase::Done && !app.timerRunning);
  bool running=showFocus ? phase==Phase::Running : app.timerRunning;
  datum(MC_DATUM); spr.setTextColor(C_DIM,C_BG);
  String title=showFocus ? (app.localeEn?"25 min focus":"25分钟专注") :
      ((!local_reminders::schedule.quiet.hideLabels && app.timerLabel.length()) ? app.timerLabel :
       String(app.localeEn?"Timer":"倒计时"));
  DT(fitText(title,210),120,37);
  int sec=showFocus?local_reminders::focus.left(millis()):currentTimer();
  char digits[16]; snprintf(digits,sizeof digits,"%02d:%02d",sec/60,sec%60);
  if (!showFocus && local_reminders::remoteWaiting) {
    datum(MC_DATUM);spr.setTextColor(C_DIM,C_BG);DT("--:--",120,96);
  } else drawBigTime(digits,120,70,strlen(digits)>5?42:58,running?C_DONE:C_TXT);
  spr.setTextColor(running?C_DONE:C_DIM,C_BG);
  const char *status=running ? (app.localeEn?"Running":"运行中") :
      (showFocus && phase==Phase::Done)?(app.localeEn?"Finished":"已完成"):
      (active || (!showFocus && app.timerTotal))?(app.localeEn?"Paused":"已暂停"):(app.localeEn?"Ready":"就绪");
  if ((showFocus && local_reminders::focus.waiting) || (!showFocus && local_reminders::remoteWaiting)) status=app.localeEn?"Waiting for clock":"等待校时";
  DT(status,120,153);
  const char *gesture=phase==Phase::Running ? (app.localeEn?"Hold 1s, release to pause":"按住1秒松开暂停") :
      phase==Phase::Paused ? (app.localeEn?"Hold 1s, release to resume":"按住1秒松开继续"):
      (app.localeEn?"Hold 1s, release for focus":"按住1秒松开启动专注");
  spr.setTextColor(C_ACC,C_BG);DT(fitText(gesture,222),120,187);
  if (!local_reminders::allowed()) {spr.setTextColor(C_DIM,C_BG);DT(app.localeEn?"Quiet":"免打扰",120,208);}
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
  DT(local_reminders::noticeKind!=reminders::Kind::None ? reminderName(local_reminders::noticeKind) :
     LL("alarm","ALARM"),120,136);
  spr.setTextColor(C_TXT, C_BG);
  DT(app.alarmTime, 120, 164);
  spr.setTextColor(C_DIM, C_BG);
  if (!local_reminders::schedule.quiet.hideLabels) DT(fitText(app.alarmLabel,206),120,190);
  if (local_reminders::noticeKind!=reminders::Kind::None) {
    String hint=app.localeEn?"Tap to dismiss":"轻点关闭";
    if(local_reminders::noticeQuiet) hint=String(app.localeEn?"Quiet | ":"免打扰 ")+hint;
    DT(hint,120,211);
  }
}

// ---------------- 页面指示点 ----------------
inline void pageDots() {
  int cur=navigation.order.position(navigation.current);
  int count=navigation.order.count;
  int gap=11, base=120-(count-1)*gap/2;
  for (int i=0;i<count;i++) {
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
  int titleWidth = tft.drawString("Wi-Fi setup", 12, 12, 1);
  ota_health::require(titleWidth > 0, "setup_font");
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
  bool valid=time(nullptr)>1600000000;
  static const char *const days[]={"Sun","Mon","Tue","Wed","Thu","Fri","Sat"};
  static const char *const months[]={"Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"};
  static const char *const weekdays[]={"周日","周一","周二","周三","周四","周五","周六"};
  char date[48]="";
  if (valid && app.localeEn)
    snprintf(date,sizeof date,"%s, %s %d",days[lt.tm_wday],months[lt.tm_mon],lt.tm_mday);
  else if (valid)
    snprintf(date,sizeof date,"%d月%d日 %s",lt.tm_mon+1,lt.tm_mday,weekdays[lt.tm_wday]);

  char weather[10]="--", utility[12]="--";
  bool hasWeather=app.temp!=INT_MIN;
  if (hasWeather) snprintf(weather,sizeof weather,"%d",app.temp);
  const char *unit=hasWeather ? (app.wunit=="F" ? "°F" : "°C") : "";
  const char *weatherLabel=app.city.length() ? app.city.c_str() : (app.localeEn ? "Weather":"天气");
  bool timer=app.timerRunning && currentTimer()>0;
  if (timer) {
    int sec=currentTimer();
    snprintf(utility,sizeof utility,"%d:%02d",sec/60,sec%60);
  } else if (app.todoOpenCount>=0) {
    snprintf(utility,sizeof utility,"%d",app.todoOpenCount);
  }
  const char *utilityLabel=timer ? (app.localeEn?"Timer":"计时") : (app.localeEn?"To-do":"待办");
  char upcomingLabel[32];
  if (app.face=="modular" && reminders::modularTile(local_reminders::upcoming(),time(nullptr),
          app.tzOffset,app.localeEn,upcomingLabel,utility)) {
    timer=true; // clock icon in the existing utility tile
    utilityLabel=upcomingLabel;
  }
  clock_faces::Data data{lt.tm_hour,lt.tm_min,lt.tm_sec,lt.tm_mon+1,lt.tm_mday,valid,
      app.timeFormat=="12h",timer,date,app.city.c_str(),weatherLabel,weather,unit,utilityLabel,utility};
  using clock_faces::Face;
  Face id=Face::Flip;
  if (app.face=="analog") id=Face::Analog;
  else if (app.face=="rings") id=Face::Rings;
  else if (app.face=="minimal") id=Face::Minimal;
  else if (app.face=="modular") id=Face::Modular;
  else if (app.face=="pixel") id=Face::Amber;
  ClockCanvas canvas;
  clock_faces::Painter<ClockCanvas>(canvas,data).draw(id);
}

#include "weather_card.h"

inline void render(bool animate = true) {
  AppGuard lk;   // 与网络任务共享 app 状态
  if (g_portalActive || (g_updating && !app.alarmActive) || !uiReady) return;
  unsigned long _rt0 = millis();
  if (!app.alarmActive) {
    weather_playback::Card card;
    uint32_t elapsed = 0;
    bool newCard = false;
    auto frame = weather_playback::frame(card, elapsed, newCard);
    if (frame == weather_playback::Frame::Hold) return;
    if (frame == weather_playback::Frame::Draw) {
      weather_card::draw(card, elapsed, newCard);
      app.renderMs = millis() - _rt0;
      app.lastRenderMs = millis();
      app.renderPage = "weather_alert";
      ++app.renderCount;
      return;
    }
  }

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
