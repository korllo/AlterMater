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

#include "audio.h"
#include "device_policy.h"
#include "sync_policy.h"
#include <mbedtls/sha256.h>

// Arduino-ESP32 2.x links the IDF root certificate bundle in libmbedtls.
// setCACertBundle updates library-global state: configure all clients before
// starting either task, never replace the bundle during a TLS handshake.
extern const uint8_t caBundle[] asm("_binary_x509_crt_bundle_start");
class DeviceTLSClient : public WiFiClientSecure {
  static uint64_t stamp(int year, int month, int day, int hour, int minute, int second) {
    return (((((uint64_t)year * 100 + month) * 100 + day) * 100 + hour) * 100 + minute) * 100 + second;
  }
  static uint64_t stamp(const mbedtls_x509_time &t) {
    return stamp(t.year, t.mon, t.day, t.hour, t.min, t.sec);
  }
public:
  using WiFiClientSecure::connect;
  int connect(const char *host, uint16_t port) override {
    // The bundled SDK enables CA/hostname verification but compiles mbedTLS
    // without HAVE_TIME_DATE. Check the peer chain's validity periods here.
    time_t now = time(nullptr);
    struct tm utc{};
    if (now < 1600000000 || !gmtime_r(&now, &utc)) return 0;
    if (!WiFiClientSecure::connect(host, port)) return 0;
    uint64_t current = stamp(utc.tm_year + 1900, utc.tm_mon + 1, utc.tm_mday,
                             utc.tm_hour, utc.tm_min, utc.tm_sec);
    const mbedtls_x509_crt *cert = getPeerCertificate();
    if (cert) {
      for (; cert; cert = cert->next) {
        if (current < stamp(cert->valid_from) || current > stamp(cert->valid_to)) break;
      }
      if (!cert) return 1;
    }
    stop();
    return 0;
  }
};
inline WiFiClientSecure &tlsClientLong() { static DeviceTLSClient c; return c; }
inline WiFiClientSecure &tlsClientShort() { static DeviceTLSClient c; return c; }
inline WiFiClientSecure &tlsClientEvent() { static DeviceTLSClient c; return c; }

inline void setupTLS() {
  WiFiClientSecure *clients[] = {&tlsClientLong(), &tlsClientShort(), &tlsClientEvent()};
  for (auto *client : clients) {
    client->setCACertBundle(caBundle);
    client->setHandshakeTimeout(8);
  }
}

bool g_needRender = false;
unsigned long g_stallMs = 0;
volatile bool g_portalActive = false;
bool g_retrySavedWiFi = false;
String g_apSsid, g_apPassword;
volatile bool g_updating = false;
String g_ack, g_busyId, g_completedId;
String g_otaSpec, g_bootUpgrade;
bool g_reboot = false;
unsigned long g_retryCommandAt = 0;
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

    return http.begin(c, url);
  }
  return url.startsWith("http://") && http.begin(url);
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
  uint32_t timerAnchor = 0;
  bool nightMode = false;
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
inline int currentTimer() {
  return device_policy::timerSeconds(app.timerRemain, app.timerRunning, app.timerAnchor, millis());
}

inline bool saveCommandValue(const char *key, const String &value) {
  Preferences nvs;
  if (!nvs.begin("tfx1", false)) return false;
  return nvs.putString(key, value) == value.length();
}

inline bool persistAck(const String &id) {
  if (id.isEmpty()) return true;  // historical command without delivery ID
  if (!saveCommandValue("cmdAck", id)) return false;
  g_ack = id;
  return true;
}

inline void finishAudioRequest(const char *id, bool ok) {
  AppGuard lk;
  if (!ok) LOGF("[audio] %s\n", audioError);
  if (!*id) return;
  if (ok) {
    // Commit immediately after the final write, independently of UI activity.
    if (persistAck(id)) g_busyId = "";
    else g_completedId = id;
  } else {
    g_busyId = "";
    g_retryCommandAt = millis() + 5000;
  }
}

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
  <label>Password</label><input name="pass" type="password" autocomplete="new-password" placeholder="Leave blank to keep saved password">
  <label>Backend URL</label><input name="backend" value="%BACKEND%">
  <button type="submit">Save &amp; Reboot</button>
</form>
<div class="tip">Backend looks like http://192.168.3.97:8080/api/v1</div>
</body></html>
)HTML";

inline void loadConfig() {
  prefs.begin("tfx1", false);
  cfg.ssid = prefs.getString("ssid", "");
  cfg.pass = prefs.getString("pass", "");
  cfg.backend = prefs.getString("backend", BACKEND_DEFAULT);
  app.brightness = prefs.getInt("bright", 60);
  app.volume = prefs.getInt("vol", 50);
  g_ack = prefs.getString("cmdAck", "");
  g_bootUpgrade = prefs.getString("otaBoot", "");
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
inline String htmlValue(String value) {
  value.replace("&", "&amp;");
  value.replace("<", "&lt;");
  value.replace(">", "&gt;");
  value.replace("\"", "&quot;");
  return value;
}

inline String portalPage() {
  String html = FPSTR(PORTAL_HTML);
  html.replace("%SSID%", htmlValue(cfg.ssid));
  html.replace("%BACKEND%", htmlValue(cfg.backend));
  return html;
}

inline void startPortal(bool retrySavedWiFi = false) {
  if (g_portalActive) return;
  g_portalActive = true;
  g_retrySavedWiFi = retrySavedWiFi;
  WiFi.mode(retrySavedWiFi ? WIFI_AP_STA : WIFI_AP);
  g_apSsid = String(DEVICE_NAME) + "-" + String((uint32_t)(ESP.getEfuseMac() & 0xFFFF), HEX);
  static const char alphabet[] = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  g_apPassword = "";
  for (int i = 0; i < 12; ++i) g_apPassword += alphabet[esp_random() & 31];
  WiFi.softAP(g_apSsid.c_str(), g_apPassword.c_str());

  static bool routesInstalled = false;
  if (routesInstalled) { portal.begin(); return; }
  routesInstalled = true;
  portal.on("/", HTTP_GET, []() {
    if (portal.client().localIP() != WiFi.softAPIP()) { portal.send(403); return; }
    portal.send(200, "text/html; charset=utf-8", portalPage());
  });
  portal.on("/save", HTTP_POST, []() {
    if (portal.client().localIP() != WiFi.softAPIP()) { portal.send(403); return; }
    AppGuard lk;
    bool sameNetwork = cfg.ssid == portal.arg("ssid");
    cfg.ssid = portal.arg("ssid");
    if (!sameNetwork || portal.arg("pass").length()) cfg.pass = portal.arg("pass");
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
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  // 路由器自带 DNS 解析境外域名常常 2-5 秒甚至卡死，指定公共 DNS 并缩短重试
  IPAddress dns1(223, 5, 5, 5);      // AliDNS
  IPAddress dns2(119, 29, 29, 29);   // DNSPod
  WiFi.config(INADDR_NONE, INADDR_NONE, INADDR_NONE, dns1, dns2);
  if (cfg.ssid.isEmpty()) WiFi.begin();  // recover SDK-saved networks on upgrade
  else WiFi.begin(cfg.ssid.c_str(), cfg.pass.c_str());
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
  if (!g_portalActive) return;
  portal.handleClient();
  // During initial association failure keep provisioning available while
  // periodically trying the saved network. A manually opened portal stays open.
  if (!g_retrySavedWiFi) return;
  static unsigned long lastTry = 0;
  if (WiFi.status() == WL_CONNECTED) {
    portal.stop();
    WiFi.softAPdisconnect(true);
    WiFi.mode(WIFI_STA);
    configTime(0, 0, NTP_SERVER1, NTP_SERVER2);
    g_portalActive = false;
    g_apPassword = "";
    AppGuard lk;
    g_needRender = true;
  } else if (millis() - lastTry >= 10000UL) {
    lastTry = millis();
    WiFi.reconnect();
  }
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

  unsigned long now = millis();
  String url;
  {
    AppGuard lk;
    if (app.page != "market") { lastTry = 0; return false; }
    if (now - lastTry < MARKET_INTERVAL_MS || now - lastErr < 3000) return false;
    url = cfg.backend + "/device/market?mac=" + WiFi.macAddress() + "&rev=" + String(app.marketRev);
  }
  lastTry = now;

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

inline void acceptCommand(const String &cmd, const String &id) {
  if (g_bootUpgrade.startsWith(String(FW_VERSION) + "#") && !g_bootUpgrade.endsWith("#")) return;
  if (id.length() && (id == g_ack || g_busyId.length() ||
      (g_retryCommandAt && (int32_t)(millis() - g_retryCommandAt) < 0))) return;
  g_retryCommandAt = 0;
  if (cmd.startsWith("PAGE:")) app.page = cmd.substring(5);
  else if (cmd == "SELFTEST") {
    app.wantSelfTest = true;
    g_busyId = id;
    return;
  }
  else if (cmd == "REBOOT") {
    if (persistAck(id)) g_reboot = true;
    return;
  } else if (cmd == "BEEP:once" || cmd.startsWith("CHIME:")) {
    bool alarm = cmd == "BEEP:once";
    if (queueAudio(alarm ? 1 : 3, alarm ? String("beep") : cmd.substring(6),
                   alarm ? app.volume : app.chimeVol, id)) g_busyId = id;
    return;
  } else if (cmd.startsWith("OTA:")) {
    if (id.isEmpty() || g_updating || g_otaSpec.length()) return;
    g_otaSpec = cmd.substring(4);
    g_busyId = id;
    return;
  } else return;
  if (id.length()) {
    g_busyId = id;
    g_completedId = id;
  }
}

// 解析并应用一次同步载荷（短轮询与长轮询共用）
inline bool applySyncBody(String &body, bool &changed) {
  // 静态文档只分配一次，避免每秒 malloc 造成堆碎片
  static DynamicJsonDocument doc(24576);
  doc.clear();
  DeserializationError err = deserializeJson(doc, body);
  if (err || !device_policy::validSnapshot(doc.as<JsonObjectConst>())) {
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

  changed = doc["changed"].as<bool>();
  if (!changed) return true;
  device_policy::clockFields(doc.as<JsonObjectConst>(), app.face, app.timeFormat);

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


  JsonObject s = doc["settings"];
  if (!s.isNull()) {
    app.brightness = s["brightness"] | app.brightness;
    app.volume = s["volume"] | app.volume;
    app.nightMode = s["night_mode"] | app.nightMode;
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
    app.timerAnchor = millis();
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
    const char *id = doc["cmd_id"] | "";
    if (!doc.containsKey("cmd_id") || (device_policy::uuid(id) && cmds.size() == 1)) {
      for (JsonVariant item : cmds) {
        if (item.is<const char*>()) acceptCommand(item.as<String>(), id);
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
    ka.c = nullptr;
  }
  ka.uses = 0;
}

// 解析 url → host / path（只支持 http/https 的 http:// 形式由调用方判断）
// url → host / port / path / tls。局域网调试用 http://192.168.x.x:18910 这种形式。
inline bool kaSplit(const String &url, String &host, int &port, String &path, bool &tls) {
  int p = url.indexOf("://");
  if (p < 0) return false;
  if (!url.startsWith("https://") && !url.startsWith("http://")) return false;
  tls = url.startsWith("https://");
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
    ka.c = &tlsClientLong();
  } else {
    static WiFiClient plain;
    ka.c = &plain;
  }
  ka.c->setTimeout(1);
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

    unsigned long started = millis();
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
      if (millis() - started > KA_BUDGET_MS) { kaClose(); return 0; }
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
        if (clen > 32768 || !out.reserve(clen)) { kaClose(); return 0; }
        char buf[512];
        int left = clen;
        while (left > 0) {
          if (millis() - started > KA_BUDGET_MS) { kaClose(); return 0; }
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
    if (code != 200) kaClose();
    return code;
  }
  return 0;
}

inline String syncUrl(const char *endpoint) {
  AppGuard lk;
  return cfg.backend + endpoint + "?mac=" + WiFi.macAddress() +
         "&cap=ack1&ack=" + g_ack + "&fw=" FW_VERSION "&rev=" + String(app.rev) +
         "&page=" + app.page + "&heap=" + String(ESP.getFreeHeap()) +
         "&rc=" + String(app.renderCount) + "&rp=" + app.renderPage +
         "&rd=" + String(app.renderMs) + "&sd=" + String(app.syncMs) +
         "&ra=" + String(millis() - app.lastRenderMs) + "&rssi=" + String(WiFi.RSSI());
}

inline bool syncOnce() {
  String body;
  unsigned long t0 = millis();
#if USE_LONG_POLL
  HTTPClient http;
  http.setConnectTimeout(6000);
  http.setTimeout(35000);
  if (!httpBeginEx(http, syncUrl("/device/wait") + "&t=25", true)) return false;
  int code = http.GET();
  if (code == 200) body = http.getString();
  http.end();
  if (code != 200) { tlsClientLong().stop(); return false; }
#else
  if (kaGet(syncUrl("/device/sync"), body) != 200) return false;
#endif
  AppGuard lk;
  bool changed = false;
  if (!applySyncBody(body, changed)) return false;
  g_needRender |= changed || !app.online;
  app.online = true;
  app.lastOkMs = millis();
  app.syncMs = millis() - t0;
  return true;
}

inline void netTask(void *) {
  unsigned long lastAssociation = 0, failedAt = 0, backoff = 0;
  for (;;) {
    if (g_portalActive || g_updating) { delay(100); continue; }
    bool connected = WiFi.status() == WL_CONNECTED;
    if (!connected && millis() - lastAssociation >= 10000UL) {
      lastAssociation = millis();
      kaClose();
      WiFi.reconnect();
    }
    if (connected && syncOnce()) {
      if (failedAt) {
        AppGuard lk;
        g_stallMs = millis() - failedAt;
        failedAt = 0;
      }
      backoff = 0;
      if (syncMarket()) { AppGuard lk; g_needRender = true; }
    } else {
      AppGuard lk;
      g_needRender |= app.online;
      app.online = false;
      if (!failedAt) failedAt = millis();
      backoff = backoff ? min(backoff * 2, 3000UL) : 300;
    }
#if USE_LONG_POLL
    delay(backoff ? backoff : 5);
#else
    unsigned long interval;
    { AppGuard lk; interval = cfg.backend.startsWith("https://") ? 400 : SYNC_INTERVAL_MS; }
    delay(backoff + interval);
#endif
  }
}

// OTA sync commands can arrive over LAN HTTP. Release authorization always
// comes from a separately verified HTTPS manifest on the compiled origin.
struct FirmwareRelease {
  String url, digest, version;
  size_t size;
};

inline bool parseRelease(const String &spec, FirmwareRelease &r) {
  int a = spec.indexOf('#'), b = spec.indexOf('#', a + 1), c = spec.indexOf('#', b + 1);
  if (a < 1 || b <= a + 1 || c != b + 65) return false;
  r.url = spec.substring(0, a);
  r.digest = spec.substring(b + 1, c);
  r.version = spec.substring(c + 1);
  if (!device_policy::releaseTarget(OTA_ORIGIN, r.url.c_str(), r.digest.c_str(),
                                    r.version.c_str(), FW_VERSION)) return false;
  String sizeText = spec.substring(a + 1, b);
  if (sizeText.length() > 8) return false;
  for (char v : sizeText) if (!isdigit((unsigned char)v)) return false;
  r.size = sizeText.toInt();
  return r.size > 0 && r.size <= ESP.getFreeSketchSpace();
}

inline bool verifyManifest(const FirmwareRelease &r) {
  WiFiClientSecure &c = tlsClientEvent();
  c.stop();
  HTTPClient http;
  http.setTimeout(8000);
  http.setConnectTimeout(6000);
  if (!http.begin(c, OTA_ORIGIN "/firmware/manifest.json")) return false;
  StaticJsonDocument<1024> manifest;
  bool ok = http.GET() == 200 && http.getSize() > 0 && http.getSize() <= 4096 &&
            !deserializeJson(manifest, http.getStream()) &&
            device_policy::releaseManifest(manifest.as<JsonObjectConst>(), r.version.c_str(), r.size,
                                           r.digest.c_str(), r.url.c_str() + strlen(OTA_ORIGIN));
  http.end();
  c.stop();
  return ok;
}

inline int otaRun(const FirmwareRelease &r, const String &id, void (*progress)(int)) {
  if (!verifyManifest(r)) return 3;
  if (!Update.begin(r.size)) return 4;
  mbedtls_sha256_context hash;
  mbedtls_sha256_init(&hash);
  int rc = mbedtls_sha256_starts_ret(&hash, 0) ? 5 : 0;
  size_t done = 0;
  uint8_t buf[1024];
  while (done < r.size && !rc) {
    size_t end = min(done + 65536, r.size) - 1;
    for (int attempt = 0; attempt < 8 && done <= end && !rc; ++attempt) {
      if (attempt) delay(800);
      WiFiClientSecure &c = tlsClientEvent();
      c.stop();
      HTTPClient http;
      http.setConnectTimeout(6000);
      http.setTimeout(8000);
      if (!http.begin(c, r.url + "?r=" + String(done) + "-" + String(end))) continue;
      const char *headers[] = {"Content-Range"};
      http.collectHeaders(headers, 1);
      String range = "bytes " + String(done) + "-" + String(end) + "/" + String(r.size);
      if (http.GET() == 206 && http.header("Content-Range") == range &&
          http.getSize() == (int)(end - done + 1)) {
        WiFiClient *stream = http.getStreamPtr();
        while (done <= end) {
          size_t n = stream->readBytes(buf, min(sizeof(buf), end - done + 1));
          if (!n) break;
          if (mbedtls_sha256_update_ret(&hash, buf, n) || Update.write(buf, n) != n) {
            rc = 5;
            break;
          }
          done += n;
          if (progress && (done & 0x3fff) < n) progress(done * 100 / r.size);
        }
      }
      http.end();
      c.stop();
    }
    if (done <= end && !rc) rc = 6;
  }
  uint8_t bytes[32];
  if (!rc && mbedtls_sha256_finish_ret(&hash, bytes)) rc = 7;
  mbedtls_sha256_free(&hash);
  if (!rc) {
    char hex[65];
    for (size_t i = 0; i < sizeof(bytes); ++i) snprintf(hex + 2 * i, 3, "%02x", bytes[i]);
    if (r.digest != hex) rc = 7;
  }
  // Persist the expected boot before selecting the new partition. Only a boot
  // actually running that version can acknowledge this particular command.
  if (!rc && !saveCommandValue("otaBoot", r.version + "#" + id)) rc = 8;
  if (!rc && (!Update.end() || !Update.isFinished())) rc = 8;
  if (rc) Update.abort();
  return rc;
}

inline bool postEvent(const String &type, const String &page) {
  if (g_portalActive || WiFi.status() != WL_CONNECTED) return false;
  HTTPClient http;
  http.setConnectTimeout(4000);
  http.setTimeout(4000);
  WiFiClient plain;
  WiFiClientSecure &secure = tlsClientEvent(); // main task only
  secure.stop();
  String url = cfg.backend + "/device/event";
  WiFiClient &client = url.startsWith("https://") ? static_cast<WiFiClient &>(secure) : plain;
  if (!http.begin(client, url)) return false;
  http.addHeader("Content-Type", "application/json");
  StaticJsonDocument<384> event;
  event["mac"] = WiFi.macAddress();
  event["type"] = type;
  event["page"] = page;
  event["fw"] = FW_VERSION;
  if (type == "face_change") event["face"] = app.face;
  String body;
  serializeJson(event, body);
  int status = http.POST(body);
  http.end();
  secure.stop();
  return status >= 200 && status < 300;
}

inline time_t localEpoch() { return time(nullptr) + app.tzOffset; }
