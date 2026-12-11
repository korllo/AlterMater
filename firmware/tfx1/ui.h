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
  if (spacedWidth("..") > maxW) return "";
  while (s.length()) {
    int cut = s.length() - 1;
    while (cut > 0 && (s[cut] & 0xC0) == 0x80) cut--;
    s.remove(cut);
    if (spacedWidth(s + "..") <= maxW) return s + "..";
  }
  return "..";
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
#include "desktop_pages.h"
using desktop_pages::pageAgent;
using desktop_pages::pageCalendar;
using desktop_pages::pageWeather;
using desktop_pages::pageTodo;
using desktop_pages::pageTimer;
using desktop_pages::pageMarket;
using desktop_pages::reminderName;

// ---------------- 闹钟覆盖层 ----------------
inline void drawAlarmOverlay() {
  if (!app.alarmActive) return;
  const uint16_t bg=0x18e3, face=0x31c7, amber=0xf5b0;
  spr.fillSprite(bg);
  spr.fillSmoothCircle(120,65,34,face,bg);
  spr.drawArc(120,65,28,28,0,360,amber,face);
  for (int i=0;i<12;i++) {
    float a=i*PI_F/6, x=sinf(a), y=-cosf(a);
    spr.drawWideLine(120+22*x,65+22*y,120+25*x,65+25*y,1.3f,amber);
  }
  spr.drawWideLine(120,50,120,65,2.6f,C_TXT);
  spr.drawWideLine(120,65,130,71,2.6f,C_TXT);
  spr.drawSpot(120,65,2,amber);

  datum(MC_DATUM);
  spr.setTextColor(amber,bg);
  DT(local_reminders::noticeKind!=reminders::Kind::None ? reminderName(local_reminders::noticeKind) :
     LL("alarm","ALARM"),120,117);
  spr.setTextColor(C_TXT,bg);
  if (app.alarmTime.length()) {
    const char *time=app.alarmTime.c_str();
    if (app.alarmTime.length()<=5 && strspn(time,"0123456789:")==app.alarmTime.length()) {
      const auto &font=clock_numerals::metric;
      desktop_pages::figure(time,font,120-desktop_pages::figureWidth(time,font)/2,148-font.h/2,0xf2ebdc);
    } else DT(fitText(app.alarmTime,200),120,149);
  }
  spr.setTextColor(0xce37,bg);
  if (!local_reminders::schedule.quiet.hideLabels) DT(fitText(app.alarmLabel,206),120,182);
  if (local_reminders::noticeKind!=reminders::Kind::None) {
    String hint=app.localeEn?"Tap to dismiss":"轻点关闭";
    if(local_reminders::noticeQuiet) hint=String(app.localeEn?"Quiet | ":"免打扰 ")+hint;
    spr.drawFastHLine(88,202,64,face);
    DT(hint,120,220);
  }
}

// ---------------- 页面指示点 ----------------
inline void pageDots() {
  int cur=navigation.order.position(navigation.current);
  int count=navigation.order.count;
  if (count < 2) return;
  const bool paper=app.page=="clock" && app.face=="minimal";
  const bool amber=app.page=="clock" && app.face=="pixel";
  uint16_t active=paper?0x3b2a:(amber?0xf60e:0x9694);
  uint16_t inactive=paper?0x9cec:(amber?0x6a64:0x4249);
  int base=120-(8+(count-1)*3+(count-1)*6)/2;
  for (int i=0;i<count;i++) {
    int w=i==cur?8:3;
    if (i==cur) spr.drawWideLine(base+1,231,base+w-2,231,3,active);
    else spr.drawSpot(base+1,231,1.5f,inactive);
    base+=w+6;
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
  const uint16_t channels[]={TFT_RED,TFT_GREEN,TFT_BLUE,TFT_WHITE};
  for (int i=0;i<4;++i) spr.fillRoundRect(76+i*23,180,19,5,2,channels[i]);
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
  tft.setTextSize(1);
  tft.fillSmoothCircle(120,69,29,C_CARD,C_BG);
  for (int r=10;r<=21;r+=5)
    tft.drawArc(120,80,r,r-1,140,220,C_ACC,C_CARD);
  tft.fillCircle(120,80,2,C_ACC);
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(TFT_WHITE, C_BG);
  tft.drawString("TF-X1",120,123,4);
  tft.setTextColor(0xc616,C_BG);
  tft.drawString("Connecting to Wi-Fi",120,155,2);
  tft.drawFastHLine(101,181,38,C_EDGE);
  if (setupPairingCode.length()) {
    tft.drawString("Pairing code: " + setupPairingCode,120,201,2);
  } else if (!deviceKey[0]) {
    tft.drawString("USB enrollment required",120,201,2);
  }
  tft.drawString("Hold touch 3s for Wi-Fi setup",120,224,2);
}

inline void drawWifiSetup() {
  // The hotspot password and account pairing code are separate credentials.
  tft.fillScreen(C_BG);
  tft.setTextDatum(TL_DATUM);
  tft.setTextSize(1);
  tft.setTextColor(TFT_WHITE,C_BG);
  int titleWidth=tft.drawString("Wi-Fi setup",12,8,4);
  ota_health::require(titleWidth > 0, "setup_font");
  tft.setTextColor(0xc616,C_BG);
  tft.drawString("1. Join this network on your phone",12,40,2);
  tft.setTextColor(TFT_WHITE,C_BG);
  tft.drawString(g_apSsid,12,59,4);
  tft.fillRoundRect(5,88,230,52,10,C_CARD);
  tft.setTextColor(0xc616,C_CARD);
  tft.drawString("Hotspot password",12,90,2);
  tft.setTextColor(0xa6f8,C_CARD);
  tft.setTextSize(3);
  tft.drawString(g_apPassword,12,112,1);
  tft.setTextSize(1);
  tft.setTextColor(0xc616,C_BG);
  tft.drawString("2. Open in your phone browser",12,144,2);
  tft.setTextColor(TFT_WHITE,C_BG);
  tft.drawString("http://" + WiFi.softAPIP().toString(),12,164,2);
  tft.drawFastHLine(12,185,216,C_EDGE);
  tft.setTextColor(0xc616,C_BG);
  tft.drawString(app.pairingBound ? "Pairing code (paired)" : "Pairing code",12,190,2);
  tft.setTextDatum(TR_DATUM);
  tft.setTextColor(TFT_WHITE,C_BG);
  if (setupPairingCode.length()) tft.drawString(setupPairingCode,228,187,4);
  else tft.drawString(deviceKey[0] ? "Unavailable" : "Needs enrollment",228,190,2);
  tft.setTextDatum(TL_DATUM);
  const char *status = "Hold touch 3s to cancel";
  if (setupPhase == SetupPhase::Testing) status = "Testing home Wi-Fi...";
  if (setupPhase == SetupPhase::Failed) status = "Try again on your phone";
  if (setupPhase == SetupPhase::Joined) status = "Saved. Restarting...";
  if (setupPhase == SetupPhase::Cancel) status = "Returning to device...";
  tft.setTextSize(1);
  tft.drawFastHLine(12,214,216,C_EDGE);
  tft.setTextColor(setupPhase==SetupPhase::Failed ? 0xf5b0 : 0xc616,C_BG);
  tft.drawString(status,12,218,2);
}

inline void drawOtaProgress(int percent,bool first) {
  constexpr uint16_t mint=0x9694;
  if (first) {
    tft.fillScreen(C_BG);
    tft.setTextSize(1);
    tft.setTextDatum(MC_DATUM);
    tft.setTextColor(TFT_WHITE,C_BG);
    tft.drawString("Firmware update",120,40,4);
    tft.setTextColor(0xc616,C_BG);
    tft.drawString("Keep the screen powered",120,206,2);
  }
  int p=constrain(percent,0,100);
  tft.drawArc(120,122,47,43,0,360,C_EDGE,C_BG);
  if (p) tft.drawArc(120,122,47,43,p==100 ? 0 : 180,p==100 ? 360 : (180+p*360/100)%360,mint,C_BG);
  tft.fillRect(83,102,74,37,C_BG);
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(TFT_WHITE,C_BG);
  tft.drawString(String(p)+"%",120,122,4);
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

  if (!app.alarmActive && app.pairingCode.length()) {
    spr.fillSprite(C_BG);
    datum(MC_DATUM);
    spr.setTextColor(TFT_WHITE, C_BG);
    DT("Wi-Fi setup", 120, 30);
    DT("Connected. Pair your display", 120, 56);
    constexpr uint16_t pairingCard = 0x2128;
    spr.fillRoundRect(20, 72, 200, 84, 16, pairingCard);
    DT("Enter the code in My Devices", 120, 177);
    DT("altermater.aitouchdeck.com", 120, 204);
    spr.pushSprite(0, 0);
    tft.setTextDatum(MC_DATUM);
    tft.setTextColor(TFT_WHITE, pairingCard);
    tft.setTextSize(2);
    tft.drawString(app.pairingCode, 120, 114, 4);
    tft.setTextSize(1);
    tft.setTextDatum(TL_DATUM);
    app.lastRenderMs = millis();
    app.renderMs = app.lastRenderMs - _rt0;
    app.renderPage = "pairing";
    ++app.renderCount;
    return;
  }

  static String lastKey;
  static unsigned long lastRenderAt = 0;
  bool marketClock=app.showMarketClock();
  bool clockFace=app.page=="clock" || marketClock;
  String key = app.page + "|" + (clockFace ? app.face : "");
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
  if (clockFace)             drawClockFace();
  else if (p == "calendar")  pageCalendar();
  else if (p == "weather")   pageWeather();
  else if (p == "market")    pageMarket();
  else if (p == "todo")      pageTodo();
  else if (p == "timer")     pageTimer();
  else                       pageAgent();

  if (app.online && app.agentHook) {
    spr.fillCircle(232, 7, 6, C_BG);
    spr.fillCircle(232, 7, 4, ClockCanvas::rgb(desktop_pages::stateInk(app.agent)));
  }

  // 灾害预警条：有预警时压在底部，盖住页码点（有告警比页码重要）
  if (app.alertCount > 0 && app.alertEvent.length()) {
    bool severe=app.alertSev=="Extreme" || app.alertSev=="Severe";
    uint16_t bg=severe?0x50e4:0x39c5, ink=severe?0xfbcf:0xf650;
    spr.fillRect(0, 220, 240, 20, bg);
    spr.drawFastHLine(0,220,240,ink);
    spr.fillTriangle(9,234,14,224,19,234,ink);
    spr.drawFastVLine(14,228,3,bg);
    spr.drawPixel(14,232,bg);
    datum(ML_DATUM);
    spr.setTextColor(TFT_WHITE,bg);
    String more=app.alertCount>1 ? String("+")+String(app.alertCount-1) : String();
    DT(fitText(app.alertEvent,205-(more.length()?spacedWidth(more)+8:0)),26,230);
    if (more.length()) {
      datum(MR_DATUM);
      spr.setTextColor(ink,bg);
      DT(more,231,230);
    }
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
  app.renderPage = marketClock ? "clock" : app.page;
  app.renderCount++;
}
