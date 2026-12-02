/*
 * 网络层 v2：WiFi、配网、后台同步、文案下发
 * 关键点：语言和时区都来自后台，固件里不写死任何中文
 */
#pragma once

#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <Update.h>
#include <WebServer.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <time.h>
#include <sys/time.h>
#include "config.h"

// ---------------- HTTPS ----------------
// 线上域名走 Cloudflare，证书由公共 CA 签发；设备不内置证书包，
// 默认跳过校验（只传页面/行情，不含凭据）。需要严格校验时把 TLS_VERIFY 置 1
// 并用 setCACert() 载入根证书。
#ifndef TLS_VERIFY
#define TLS_VERIFY 0
#endif

// 两个独立实例：长轮询任务和主循环的短请求并发跑，共用一个会把 mbedTLS 状态写坏
inline WiFiClientSecure &tlsClientLong() {
  static WiFiClientSecure c;
  return c;
}
inline WiFiClientSecure &tlsClientShort() {
  static WiFiClientSecure c;
  return c;
}
inline WiFiClientSecure &tlsClient() { return tlsClientLong(); }

volatile bool g_needRender = false;
unsigned long g_stallMs = 0;
String g_chimeReq = "";      // 后台"试听"下发的音色，主循环里播   // 本次同步中断多久（主循环负责上报）
String g_otaUrl = "";          // 非空则由主循环执行 OTA 并重启
size_t g_otaTotal = 0;         // 固件总字节数，由推送指令带上
SemaphoreHandle_t g_mutex = nullptr;

inline void appLock()   { if (g_mutex) xSemaphoreTakeRecursive(g_mutex, portMAX_DELAY); }
inline void appUnlock() { if (g_mutex) xSemaphoreGiveRecursive(g_mutex); }

// RAII：函数中途 return 也能解锁
struct AppGuard {
  AppGuard()  { appLock(); }
  ~AppGuard() { appUnlock(); }
};



// reuse=true 时保留连接（长轮询用，连接一直有数据、不会被 CDN 当空闲断掉）；
// reuse=false 时每次新建，短请求用它更稳。
inline bool httpBeginEx(HTTPClient &http, const String &url, bool reuse) {
  http.setReuse(reuse);
  String scheme = url.substring(0, 8);
  scheme.toLowerCase();
  if (scheme.startsWith("https")) {
    WiFiClientSecure &c = reuse ? tlsClientLong() : tlsClientShort();
    if (!reuse) c.stop();          // 丢掉上一次残留会话
    c.setTimeout(reuse ? 35 : 6);  // 长轮询要等 28 秒才回
    if (!TLS_VERIFY) c.setInsecure();
    return http.begin(c, url);
  }
  return http.begin(url);
}

inline bool httpBegin(HTTPClient &http, const String &url) {
  return httpBeginEx(http, url, false);
}

inline void httpClose(HTTPClient &http) {
  http.end();
  tlsClientShort().stop();   // 短请求用完即弃，别留半开 socket
}


struct DeviceConfig {
  String ssid, pass, backend;
};

struct MarketSym {
  String id, ticker, name, state, exch;
  float price = 0, prev = 0, pct = 0, chg = 0, hi = 0, lo = 0;
  float series[120];
  int n = 0;
  bool stale = false;
};

struct TodoItem {
  String text;
  bool done;
};

struct AppState {
  int rev = -1;
  String page = "clock";
  String agent = "idle";
  String title, detail;
  int brightness = 60, volume = 50;
  String city = "";
  int temp = 0;
  String wtext;
  int wlow = 0, whigh = 0;
  int humidity = 0, aqi = 0;
  String obsTime;
  TodoItem todos[4];
  int todoCount = 0;
  int timerRemain = 0, timerTotal = 0;
  bool timerRunning = false;
  String timerLabel;
  bool online = false;
  String wunit = "C";            // °C / °F，按城市所在国家决定
  // 灾害预警（NWS）
  String alertEvent, alertSev, alertHead, alertEnds;
  int alertCount = 0;
  // 整点报时
  bool chimeOn = false;
  int chimeVol = 60;
  String chimePreset = "westminster";   // 报时音色，见 audio.h
  bool localeEn = false;
  String timeFormat = "24h";
  String face = "flip";
  long tzOffset = 28800;

  // 日历
  int calYear = 0, calMonth = 0, calToday = 0;
  int calRows = 0;
  int8_t cal[6][7];

  // 闹钟
  MarketSym market[3];
  int marketCount = 0;
  int marketRev = -1;
  String marketRange = "1D";
  bool usColors = true;
  bool wantSelfTest = false;
  bool alarmActive = false;
  String alarmLabel, alarmTime;

  unsigned long lastOkMs = 0;
  unsigned long syncMs = 0;
  unsigned long renderMs = 0;
  unsigned long lastRenderMs = 0;
  unsigned long renderCount = 0;
  String renderPage = "";
};

static DeviceConfig cfg;
static AppState app;
static Preferences prefs;
static WebServer portal(80);

// 后台下发的文案，避免每帧解析
static DynamicJsonDocument I18N(4096);
static bool i18nReady = false;

inline const char* LS(const char* key, const char* fallback) {
  if (!i18nReady) return fallback;
  JsonObject st = I18N["states"].as<JsonObject>();
  if (st.isNull()) return fallback;
  const char* v = st[key] | (const char*)nullptr;
  return v ? v : fallback;
}

inline const char* LL(const char* key, const char* fallback) {
  if (!i18nReady) return fallback;
  JsonObject lb = I18N["labels"].as<JsonObject>();
  if (lb.isNull()) return fallback;
  const char* v = lb[key] | (const char*)nullptr;
  return v ? v : fallback;
}

inline const char* WD_SHORT(int i) {
  if (i < 0 || i > 6 || !i18nReady) return "";
  JsonArray a = I18N["weekdays"].as<JsonArray>();
  const char* v = a[i] | (const char*)nullptr;
  return v ? v : "";
}

inline const char* WD_FULL(int i) {
  if (i < 0 || i > 6 || !i18nReady) return "";
  JsonArray a = I18N["weekdays_full"].as<JsonArray>();
  const char* v = a[i] | (const char*)nullptr;
  return v ? v : "";
}

inline const char* MON_NAME(int m) {
  if (m < 1 || m > 12 || !i18nReady) return "";
  JsonArray a = I18N["months"].as<JsonArray>();
  const char* v = a[m - 1] | (const char*)nullptr;
  return v ? v : "";
}

static const char PORTAL_HTML[] PROGMEM = R"HTML(
<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TF-X1 Setup</title><style>
body{background:#0b0f14;color:#e6edf3;font-family:-apple-system,"Microsoft YaHei",sans-serif;padding:24px}
h2{font-size:18px;margin:0 0 18px}
label{display:block;font-size:13px;color:#8b949e;margin:14px 0 6px}
input{width:100%;padding:10px;border-radius:8px;border:1px solid #2a3140;background:#161b22;color:#e6edf3;font-size:15px;box-sizing:border-box}
button{width:100%;margin-top:22px;padding:12px;border-radius:8px;border:none;background:#39d0a8;color:#04150f;font-size:15px;font-weight:600}
.tip{font-size:12px;color:#5c6673;margin-top:16px;line-height:1.7}
</style></head><body>
<h2>TF-X1 WiFi Setup</h2>
<form action="/save" method="post">
  <label>WiFi SSID (2.4G only)</label><input name="ssid" value="%SSID%">
  <label>Password</label><input name="pass" type="password" value="%PASS%">
  <label>Backend URL</label><input name="backend" value="%BACKEND%">
  <button type="submit">Save &amp; Reboot</button>
</form>
<div class="tip">Backend looks like http://192.168.3.97:8080/api/v1</div>
</body></html>
)HTML";

inline void loadConfig() {
  prefs.begin("tfx1", false);
  cfg.ssid = prefs.getString("ssid", WIFI_DEFAULT_SSID);
  cfg.pass = prefs.getString("pass", WIFI_DEFAULT_PASS);
  cfg.backend = prefs.getString("backend", BACKEND_DEFAULT);
  app.brightness = prefs.getInt("bright", 60);
  app.volume = prefs.getInt("vol", 50);
  prefs.end();
}

inline void saveConfig() {
  prefs.begin("tfx1", false);
  prefs.putString("ssid", cfg.ssid);
  prefs.putString("pass", cfg.pass);
  prefs.putString("backend", cfg.backend);
  prefs.putInt("bright", app.brightness);
  prefs.putInt("vol", app.volume);
  prefs.end();
}

// ---------------- 配网 ----------------
inline String portalPage() {
  String html = FPSTR(PORTAL_HTML);
  html.replace("%SSID%", cfg.ssid);
  html.replace("%PASS%", cfg.pass);
  html.replace("%BACKEND%", cfg.backend);
  return html;
}

inline void startPortal() {
  static bool started = false;
  if (started) { portal.handleClient(); return; }
  started = true;

  String apSsid = String(DEVICE_NAME) + "-" + String((uint32_t)(ESP.getEfuseMac() & 0xFFFF), HEX);
  WiFi.mode(WIFI_AP);
  WiFi.softAP(apSsid.c_str());
  Serial.print("AP: ");
  Serial.print(apSsid);
  Serial.print("  http://");
  LOGLN(WiFi.softAPIP());

  portal.on("/", HTTP_GET, []() { portal.send(200, "text/html; charset=utf-8", portalPage()); });
  portal.on("/save", HTTP_POST, []() {
    if (portal.hasArg("ssid")) cfg.ssid = portal.arg("ssid");
    if (portal.hasArg("pass")) cfg.pass = portal.arg("pass");
    if (portal.hasArg("backend")) cfg.backend = portal.arg("backend");
    saveConfig();
    portal.send(200, "text/html; charset=utf-8",
                "<meta charset='utf-8'><body style='background:#0b0f14;color:#e6edf3;font-family:sans-serif;padding:40px'>"
                "<h2>Saved, rebooting...</h2></body>");
    delay(1200);
    ESP.restart();
  });
  portal.begin();
}

inline bool connectWiFi() {
  if (cfg.ssid.isEmpty()) return false;
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  // 路由器自带 DNS 解析境外域名常常 2-5 秒甚至卡死，指定公共 DNS 并缩短重试
  IPAddress dns1(223, 5, 5, 5);      // AliDNS
  IPAddress dns2(119, 29, 29, 29);   // DNSPod
  WiFi.config(INADDR_NONE, INADDR_NONE, INADDR_NONE, dns1, dns2);
  WiFi.begin(cfg.ssid.c_str(), cfg.pass.c_str());
  unsigned long t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < WIFI_TIMEOUT_MS) {
    delay(200);
    Serial.print(".");
  }
  LOGLN();
  if (WiFi.status() != WL_CONNECTED) return false;
  Serial.print("IP: ");
  LOGLN(WiFi.localIP());
  // 只对时，不加本地偏移——偏移由后台下发，换算在渲染层做
  configTime(0, 0, NTP_SERVER1, NTP_SERVER2);
  return true;
}

inline void servePortalLoop() {
  if (WiFi.getMode() == WIFI_AP) portal.handleClient();
}

// ---------------- 日历本地兜底（断网也能看） ----------------
inline bool isLeap(int y) { return (y % 4 == 0 && y % 100 != 0) || y % 400 == 0; }

inline int daysInMonth(int y, int m) {
  static const int d[12] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
  if (m == 2 && isLeap(y)) return 29;
  return d[(m - 1) % 12];
}

// 0 = 周一
inline int weekdayOf(int y, int m, int d) {
  static const int t[] = {0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4};
  if (m < 3) y -= 1;
  int w = (y + y / 4 - y / 100 + y / 400 + t[m - 1] + d) % 7;  // 0 = Sunday
  return (w + 6) % 7;
}

inline void buildLocalCalendar(int y, int m, int today) {
  app.calYear = y;
  app.calMonth = m;
  app.calToday = today;
  int lead = weekdayOf(y, m, 1);
  int dim = daysInMonth(y, m);
  int idx = 0;
  for (int r = 0; r < 6; r++)
    for (int c = 0; c < 7; c++) app.cal[r][c] = 0;
  for (int d = 1; d <= dim; d++) {
    int cell = lead + d - 1;
    app.cal[cell / 7][cell % 7] = d;
    idx = cell / 7;
  }
  app.calRows = idx + 1;
}

// ---------------- 行情（独立通道） ----------------
inline bool syncMarket() {
  static unsigned long lastTry = 0;
  static unsigned long lastErr = 0;

  if (app.page != "market") { lastTry = 0; return false; }   // 离开行情页就重置，回来立刻拉
  if (WiFi.status() != WL_CONNECTED) return false;
  unsigned long now = millis();
  if (now - lastTry < MARKET_INTERVAL_MS) return false;
  if (now - lastErr < 3000) return false;
  lastTry = now;

  String url = cfg.backend + "/device/market?rev=" + String(app.marketRev);
  HTTPClient http;
  http.setConnectTimeout(2500);
  http.setTimeout(3000);
  if (!httpBegin(http, url)) return false;
  int code = http.GET();
  if (code != 200) { httpClose(http); lastErr = millis(); return false; }
  String body = http.getString();
  httpClose(http);

  static DynamicJsonDocument mdoc(8192);
  mdoc.clear();
  DeserializationError err = deserializeJson(mdoc, body);
  if (err) {
    LOGF("[market] JSON 失败: %s  body=%u B\n", err.c_str(), (unsigned)body.length());
    lastErr = millis();
    return false;
  }

  AppGuard lk;            // 下面开始改 app.market*，与渲染/长轮询互斥
  app.marketRev = mdoc["rev"] | app.marketRev;
  if (!(mdoc["changed"] | false)) return false;

  app.marketRange = String((const char*)(mdoc["range"] | "1D"));
  app.marketCount = 0;
  JsonArray arr = mdoc["symbols"];
  if (!arr.isNull()) {
    for (JsonObject o : arr) {
      if (app.marketCount >= 3) break;
      MarketSym& m = app.market[app.marketCount];
      m.id = String((const char*)(o["id"] | ""));
      m.ticker = String((const char*)(o["ticker"] | ""));
      m.name = String((const char*)(o["name"] | ""));
      m.state = String((const char*)(o["state"] | ""));
      m.exch = String((const char*)(o["exchange"] | ""));
      m.price = o["price"] | 0.0f;
      m.chg = o["chg"] | 0.0f;
      m.prev = o["prev"] | 0.0f;
      m.pct = o["pct"] | 0.0f;
      m.hi = o["high"] | 0.0f;
      m.lo = o["low"] | 0.0f;
      m.stale = o["stale"] | false;
      m.n = 0;
      JsonArray ser = o["series"];
      if (!ser.isNull()) {
        for (JsonVariant v : ser) {
          if (m.n >= 120) break;
          m.series[m.n++] = v.as<float>();
        }
      }
      app.marketCount++;
    }
  }
  return true;
}

// 解析并应用一次同步载荷（短轮询与长轮询共用）
inline bool applySyncBody(String &body) {
  // 静态文档只分配一次，避免每秒 malloc 造成堆碎片
  static DynamicJsonDocument doc(6144);
  doc.clear();
  DeserializationError err = deserializeJson(doc, body);
  if (err) {
    LOGF("[sync] JSON 失败: %s  body=%u B\n", err.c_str(), (unsigned)body.length());
    return false;
  }

  app.rev = doc["rev"] | app.rev;

  long st = doc["server_time"] | 0;
  if (st > 1600000000L) {
    struct timeval tv = {(time_t)st, 0};
    settimeofday(&tv, nullptr);      // 系统时间统一用 UTC
  }
  app.tzOffset = doc["local"]["utc_offset"] | app.tzOffset;

  const char* tf = doc["time_format"] | "24h";
  app.timeFormat = tf;
  app.face = String((const char*)(doc["face"] | "flip"));

  // 文案：每次带回来都刷新，切语言不用重刷固件
  JsonObject i18n = doc["i18n"];
  if (!i18n.isNull()) {
    I18N.clear();
    I18N["states"] = i18n["states"];
    I18N["weekdays"] = i18n["weekdays"];
    I18N["weekdays_full"] = i18n["weekdays_full"];
    I18N["months"] = i18n["months"];
    I18N["labels"] = i18n["labels"];
    i18nReady = true;
    const char* loc = i18n["locale"] | "zh-CN";
    app.localeEn = (strcmp(loc, "en-US") == 0);
  }

  if (!(doc["changed"] | false)) return false;

  JsonObject s = doc["settings"];
  if (!s.isNull()) {
    app.brightness = s["brightness"] | app.brightness;
    app.volume = s["volume"] | app.volume;
  }

  JsonObject a = doc["agent"];
  if (!a.isNull()) {
    app.agent = String((const char*)(a["state"] | "idle"));
    app.title = String((const char*)(a["title"] | ""));
    app.detail = String((const char*)(a["detail"] | ""));
  }

  JsonObject p = doc["pages"];
  if (!p.isNull()) app.page = String((const char*)(p["current"] | "clock"));

  JsonObject w = doc["weather"];
  if (!w.isNull()) {
    app.city = String((const char*)(w["city"] | ""));
    app.temp = w["temp"] | 0;
    app.wtext = String((const char*)(w["text"] | ""));
    app.wlow = w["low"] | 0;
    app.whigh = w["high"] | 0;
    app.humidity = w["humidity"] | 0;
    app.aqi = w["aqi"] | 0;
    app.wunit = String((const char*)(w["unit"] | "C"));
    app.obsTime = String((const char*)(w["obs_time"] | ""));
  }

  JsonArray todos = doc["todos"];
  app.todoCount = 0;
  if (!todos.isNull()) {
    for (JsonObject t : todos) {
      if (app.todoCount >= 4) break;
      app.todos[app.todoCount].text = String((const char*)(t["text"] | ""));
      app.todos[app.todoCount].done = t["done"] | false;
      app.todoCount++;
    }
  }

  JsonArray timers = doc["timers"];
  if (!timers.isNull() && timers.size() > 0) {
    JsonObject t = timers[timers.size() - 1];
    app.timerRemain = t["live_remain"] | (t["remain_sec"] | 0);
    app.timerTotal = t["total_sec"] | 0;
    app.timerRunning = t["running"] | false;
    app.timerLabel = String((const char*)(t["label"] | ""));
  } else {
    app.timerRemain = 0;
    app.timerRunning = false;
  }

  // 日历
  JsonObject cal = doc["calendar"];
  if (!cal.isNull() && cal["rows"].size() > 0) {
    app.calYear = cal["year"] | 0;
    app.calMonth = cal["month"] | 0;
    app.calToday = cal["today"] | 0;
    app.calRows = 0;
    for (JsonArray row : cal["rows"].as<JsonArray>()) {
      if (app.calRows >= 6) break;
      int c = 0;
      for (JsonVariant v : row) {
        if (c >= 7) break;
        app.cal[app.calRows][c++] = (int8_t)(v.as<int>());
      }
      while (c < 7) app.cal[app.calRows][c++] = 0;
      app.calRows++;
    }
  }

  // 行情
  app.marketRange = String((const char*)(doc["market_range"] | "1D"));
  JsonObject stg = doc["settings"];
  if (!stg.isNull()) {
    const char* cs = stg["color_scheme"] | "us";
    app.usColors = (strcmp(cs, "cn") != 0);
  }
  // 闹钟
  JsonObject al = doc["alarm"];
  app.alarmActive = !al.isNull();
  if (app.alarmActive) {
    app.alarmLabel = String((const char*)(al["label"] | ""));
    app.alarmTime = String((const char*)(al["time"] | ""));
  }

  // 灾害预警
  JsonObject alertObj = doc["alert"];
  if (alertObj.isNull()) {
    app.alertEvent = "";
    app.alertCount = 0;
  } else {
    app.alertEvent = String((const char*)(alertObj["event"] | ""));
    app.alertSev = String((const char*)(alertObj["severity"] | ""));
    app.alertHead = String((const char*)(alertObj["headline"] | ""));
    app.alertEnds = String((const char*)(alertObj["ends"] | ""));
    app.alertCount = alertObj["count"] | 1;
  }

  // 整点报时开关
  JsonObject chime = doc["chime"];
  if (!chime.isNull()) {
    app.chimeOn = chime["enabled"] | false;
    app.chimeVol = chime["volume"] | 60;
    app.chimePreset = String((const char*)(chime["preset"] | "westminster"));
  }

  JsonArray cmds = doc["cmd"];
  if (!cmds.isNull()) {
    for (JsonVariant c : cmds) {
      String cmd = c.as<String>();
      if (cmd.startsWith("PAGE:")) app.page = cmd.substring(5);
      else if (cmd == "REBOOT") ESP.restart();
      else if (cmd == "SELFTEST") app.wantSelfTest = true;
      else if (cmd.startsWith("CHIME:")) g_chimeReq = cmd.substring(6);
      else if (cmd.startsWith("OTA:")) {
        String spec = cmd.substring(4);
        int hash = spec.indexOf('#');
        if (hash > 0) {
          g_otaTotal = (size_t)spec.substring(hash + 1).toInt();
          spec = spec.substring(0, hash);
        }
        g_otaUrl = spec;
      }
    }
  }

  return true;
}

// ---------------- 同步 ----------------
// ---------------- 常连接 HTTP 客户端 ----------------
// 为什么不用 HTTPClient：它每次 begin() 都新建一条 TLS 连接，设备一分钟要建 20 多条。
// 实测这条隧道约 7% 的新连接会直接失败，而失败的那条可能黑几分钟。
// 这里自己维护一条长连接，串行发 GET；出错就丢掉重连，绝不留半死 socket。
struct KaClient {
  WiFiClient *c = nullptr;      // 指向 WiFiClientSecure 或 WiFiClient
  bool tls = false;
  String host;
  int port = 0;
  int uses = 0;
};

static KaClient ka;

// 单次请求的整体预算：超过就丢连接，绝不让主循环陪着等
#ifndef KA_BUDGET_MS
#define KA_BUDGET_MS 6000
#endif

inline void kaClose() {
  if (ka.c) {
    ka.c->stop();
    delete ka.c;
    ka.c = nullptr;
  }
  ka.uses = 0;
}

// 解析 url → host / path（只支持 http/https 的 http:// 形式由调用方判断）
// url → host / port / path / tls。局域网调试用 http://192.168.x.x:18910 这种形式。
inline bool kaSplit(const String &url, String &host, int &port, String &path, bool &tls) {
  int p = url.indexOf("://");
  if (p < 0) return false;
  tls = url.substring(0, p) == "https";
  int sep = url.indexOf('/', p + 3);
  String hp = (sep < 0) ? url.substring(p + 3) : url.substring(p + 3, sep);
  path = (sep < 0) ? "/" : url.substring(sep);
  int colon = hp.indexOf(':');
  if (colon > 0) { host = hp.substring(0, colon); port = hp.substring(colon + 1).toInt(); }
  else { host = hp; port = tls ? 443 : 80; }
  if (port <= 0) port = tls ? 443 : 80;
  return host.length() > 0;
}

inline bool kaEnsure(const String &host, int port, bool tls) {
  if (ka.c && ka.c->connected() && ka.host == host && ka.port == port
      && ka.tls == tls && ka.uses < 200) return true;
  kaClose();
  if (tls) {
    WiFiClientSecure *s = new WiFiClientSecure();
    if (!TLS_VERIFY) s->setInsecure();
    s->setTimeout(1);      // 单次读最多 1 秒，整体另有截止时间
    ka.c = s;
  } else {
    WiFiClient *s = new WiFiClient();
    s->setTimeout(1);
    ka.c = s;
  }
  if (!ka.c->connect(host.c_str(), (uint16_t)port)) { kaClose(); return false; }
  ka.host = host;
  ka.port = port;
  ka.tls = tls;
  ka.uses = 0;
  return true;
}

// 返回 HTTP 状态码（0 = 网络层失败），body 写入 out
inline int kaGet(const String &url, String &out) {
  String host, path;
  int port = 443;
  bool tls = true;
  if (!kaSplit(url, host, port, path, tls)) return -1;

  for (int attempt = 0; attempt < 2; attempt++) {
    if (!kaEnsure(host, port, tls)) { delay(120); continue; }
    ka.uses++;

    unsigned long deadline = millis() + KA_BUDGET_MS;
    String req = "GET " + path + " HTTP/1.1\r\nHost: " + host +
                 "\r\nUser-Agent: AlterMater/" FW_VERSION +
                 "\r\nAccept: */*\r\nConnection: keep-alive\r\n\r\n";
    if (ka.c->print(req) == 0) { kaClose(); continue; }

    // 状态行
    String line = ka.c->readStringUntil('\n');
    if (!line.startsWith("HTTP/")) { kaClose(); continue; }
    int sp = line.indexOf(' ');
    int code = (sp > 0) ? line.substring(sp + 1).toInt() : 0;

    // 头
    int clen = -1;
    bool chunked = false;
    for (int i = 0; i < 24; i++) {
      if (millis() > deadline) { kaClose(); return 0; }
      String h = ka.c->readStringUntil('\n');
      if (h.length() == 0 || h == "\r") break;
      String hl = h;
      hl.toLowerCase();
      if (hl.startsWith("content-length:")) clen = hl.substring(15).toInt();
      else if (hl.indexOf("transfer-encoding:") == 0 && hl.indexOf("chunked") > 0) chunked = true;
    }

    out = "";
    if (code == 200 || code == 204) {
      if (clen >= 0) {
        out.reserve(clen);
        char buf[512];
        int left = clen;
        while (left > 0) {
          if (millis() > deadline) { kaClose(); return 0; }
          int want = left > (int)sizeof(buf) ? (int)sizeof(buf) : left;
          int n = ka.c->readBytes(buf, want);
          if (n <= 0) { kaClose(); return 0; }   // 读到一半断了：当作失败
          out.concat(buf, n);
          left -= n;
        }
      } else if (chunked) {
        kaClose();                                // 不用 chunked，遇到就重连
        return 0;
      }
    }
    return code;
  }
  return 0;
}

inline bool syncBackend() {
  if (WiFi.status() != WL_CONNECTED) { app.online = false; return false; }

  static unsigned long lastTry = 0, backoff = 0, failSince = 0;
  unsigned long now = millis();
  // 线上走 https：每次都要 TCP+TLS 握手，间隔放 400ms，别把 DNS/握手打爆；内网仍 150ms
  // https 每次都是新握手（跨洋 2 秒），间隔放 400ms；局域网 150ms
  unsigned long interval = cfg.backend.startsWith("https") ? 400 : SYNC_INTERVAL_MS;
  if (now - lastTry < interval + backoff) return false;
  lastTry = now;

  String url = cfg.backend + "/device/sync?mac=" + WiFi.macAddress() +
               "&fw=" + FW_VERSION + "&rev=" + String(app.rev) +
               "&page=" + app.page + "&heap=" + String(ESP.getFreeHeap()) +
               "&rc=" + String(app.renderCount) + "&rp=" + app.renderPage +
               "&rd=" + String(app.renderMs) + "&sd=" + String(app.syncMs) +
               "&ra=" + String(millis() - app.lastRenderMs) +
               "&rssi=" + String(WiFi.RSSI());

  // 走常连接（见 KaClient）：同一个 socket 反复用，握手几分钟才做一次
  unsigned long t0 = millis();
  String body;
  int code = kaGet(url, body);
  if (code != 200) {
    app.online = false;
    backoff = (backoff == 0) ? 300 : min(backoff * 2, 1500UL);
    if (!failSince) failSince = millis();

    // 这里原来做的是"连续 3 次失败就 WiFi.disconnect()+reconnect()"。
    // 实测反而更糟：L2 本来是好的，硬拉一次之后下一次 mbedTLS 握手会无界阻塞，
    // 主循环卡死 45 秒被看门狗重启 —— 现场看到的就是"离线三分钟"。
    //
    // 现在的策略：
    //   链路真的断了  → 才去 re-associate（此时拉是必要的）
    //   链路正常但 HTTP 一直失败 → 不碰 WiFi，攒够 60 秒直接整机重启（重启 8 秒即恢复）
    // 链路断开时只在每 10 秒拉一次；之前每个循环都 reconnect()，
    // 无线电一直处于"正在关联"状态，永远好不了，也轮不到下面的重启兜底。
    if (WiFi.status() != WL_CONNECTED) {
      static unsigned long lastWiFiTry = 0;
      if (millis() - lastWiFiTry > 10000UL) {
        lastWiFiTry = millis();
        LOGLN("[net] 链路断开，重新关联");
        WiFi.reconnect();
      }
    }

    // 兜底：不管 WiFi 状态如何，只要超过 60 秒没有一次成功，整机重启。
    // 重启到联网约 8 秒，比让用户干等几分钟强得多。
    unsigned long sinceOk = millis() - (app.lastOkMs ? app.lastOkMs : 0);
    if (sinceOk > 60000UL) {
      LOGLN("[net] 60s 无成功同步，重启");
      delay(100);
      esp_restart();
    }
    return false;
  }

  app.online = true;
  app.lastOkMs = now;
  app.syncMs = millis() - t0;
  backoff = 0;
  if (failSince) { g_stallMs = millis() - failSince; failSince = 0; }
  if (millis() - t0 > 300) {
    LOGF("[sync] 慢 %lums / %u B\n", millis() - t0, (unsigned)body.length());
  }

  return applySyncBody(body);
}

// ---------------- 长轮询 ----------------
// 挂住一个请求最多 25 秒，服务端 rev 一变立刻回；期间连接一直活跃，
// 不会被 CDN 当空闲连接掐掉，TLS 握手整场只做一次。
#ifndef LONG_POLL_SEC
#define LONG_POLL_SEC 25
#endif

inline bool syncWait() {
  if (WiFi.status() != WL_CONNECTED) { app.online = false; return false; }

  String url = cfg.backend + "/device/wait?mac=" + WiFi.macAddress() +
               "&fw=" + FW_VERSION + "&rev=" + String(app.rev) +
               "&page=" + app.page + "&heap=" + String(ESP.getFreeHeap()) +
               "&rc=" + String(app.renderCount) + "&rp=" + app.renderPage +
               "&rd=" + String(app.renderMs) + "&sd=" + String(app.syncMs) +
               "&ra=" + String(millis() - app.lastRenderMs) +
               "&rssi=" + String(WiFi.RSSI()) + "&t=" + String(LONG_POLL_SEC);

  HTTPClient http;
  http.setConnectTimeout(6000);
  http.setTimeout((LONG_POLL_SEC + 10) * 1000L);
  if (!httpBeginEx(http, url, true)) { app.online = false; return false; }

  unsigned long t0 = millis();
  int code = http.GET();
  if (code != 200) {
    http.end();
    tlsClientLong().stop();      // 连接坏了就丢掉
    app.online = false;
    return false;
  }
  String body = http.getString();
  http.end();                    // 保留 socket 给下一轮
  app.online = true;
  app.lastOkMs = millis();
  app.syncMs = millis() - t0;

  bool changed;
  {
    AppGuard lk;
    changed = applySyncBody(body);
  }
  if (changed) g_needRender = true;
  return true;
}

// 网络任务：只做长轮询，不画屏
inline void netTask(void *) {
  uint8_t fails = 0;
  delay(800);
  for (;;) {
    if (WiFi.status() != WL_CONNECTED) {
      app.online = false;
      delay(1000);
      continue;
    }
    if (syncWait()) {
      fails = 0;
      continue;
    }
    fails++;
    delay(fails > 3 ? 3000 : 1000);
    if (fails >= 8) {            // 约 1 分钟都没成功：重连 WiFi，清 DNS 与会话
      fails = 0;
      LOGLN("[net] 长轮询连续失败，重连 WiFi");
      WiFi.disconnect();
      delay(200);
      WiFi.reconnect();
    }
  }
}

// ---------------- OTA ----------------
// 从服务器下载整包固件写进另一个 app 分区，成功后重启由 bootloader 切过去。
// 失败不影响当前分区，设备继续用旧固件。
inline int otaRun(const String &url, size_t total, void (*progress)(int) = nullptr) {
  if (WiFi.status() != WL_CONNECTED) return 9;
  if (total == 0) return 3;
  if (!Update.begin(total)) return 4;

  // 2) 分块下载：每块一条独立连接，断了重试，块内断点续写
  const size_t CHUNK = 64 * 1024;   // 隧道单连接常只传 60-80KB 就断，块要小
  size_t done = 0;
  uint8_t buf[1024];
  while (done < total) {
    size_t end = done + CHUNK - 1;
    if (end >= total) end = total - 1;
    bool okChunk = false;
    for (int attempt = 0; attempt < 8 && !okChunk; attempt++) {
      if (attempt) delay(800);
      WiFiClientSecure &c = tlsClientShort();
      c.stop();
      c.setTimeout(20);
      if (!TLS_VERIFY) c.setInsecure();
      HTTPClient http;
      http.setConnectTimeout(8000);
      http.setTimeout(25000);
      String chunkUrl = url + "?r=" + String(done) + "-" + String(end);
      if (!http.begin(c, chunkUrl)) { c.stop(); continue; }
      int code = http.GET();
      if (code != 206) { http.end(); c.stop(); continue; }
      WiFiClient *st = http.getStreamPtr();
      size_t want = end - done + 1, got = 0;
      while (got < want) {
        size_t room = want - got;
        size_t n = st->readBytes(buf, room > sizeof(buf) ? sizeof(buf) : room);
        if (n == 0) break;
        if (Update.write(buf, n) != n) { Update.abort(); http.end(); c.stop(); return 5; }
        got += n;
        done += n;
        if (progress && (got & 0x3FFF) < n) progress((int)(done * 100 / total));
      }
      http.end();
      c.stop();
      okChunk = (got == want);
    }
    if (!okChunk) { Update.abort(); return 6; }
    if (progress) progress((int)(done * 100 / total));
  }

  if (done != total) { Update.abort(); return 6; }
  bool ok = Update.end() && Update.isFinished();
  return ok ? 0 : 7;
}

inline void postEvent(const String& type, const String& page) {
  if (WiFi.status() != WL_CONNECTED) return;
  HTTPClient http;
  if (!httpBegin(http, cfg.backend + "/device/event")) return;
  http.addHeader("Content-Type", "application/json");
  http.POST("{\"mac\":\"" + WiFi.macAddress() + "\",\"type\":\"" + type +
            "\",\"page\":\"" + page + "\"}");
  httpClose(http);
}

// 设备本地时间（UTC + 后台下发的偏移）
inline time_t localEpoch() { return time(nullptr) + app.tzOffset; }
