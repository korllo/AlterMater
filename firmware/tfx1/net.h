/*
 * 网络层 v2：WiFi、配网、后台同步、文案下发
 * 关键点：语言和时区都来自后台，固件里不写死任何中文
 */
#pragma once

#include <WiFi.h>
#include <DNSServer.h>
#include <esp_wifi.h>
#include <esp_ota_ops.h>
#include <atomic>
#include <WiFiClientSecure.h>
#include <Update.h>
#include <WebServer.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <time.h>
#include <esp_sntp.h>
#include <esp_timer.h>
#include "sync_http.h"
#include <sys/time.h>
#include "config.h"

#include "audio.h"
#include "device_policy.h"
#include "sync_policy.h"
#include "page_layout.h"
#include "ota_receipt.h"
#include "ota_transfer.h"
#include "boot_report.h"
#include "ota_health.h"
#include "device_credential.h"
#include <mbedtls/sha256.h>
#include <mbedtls/md.h>
#include <esp_heap_caps.h>

// Arduino-ESP32 2.x links the IDF root certificate bundle in libmbedtls.
// setCACertBundle updates library-global state: configure all clients before
// starting either task, never replace the bundle during a TLS handshake.
extern const uint8_t caBundle[] asm("_binary_x509_crt_bundle_start");
// Keep the TLS validity clock independent of configurable LAN snapshot timestamps.
static portMUX_TYPE clockMux=portMUX_INITIALIZER_UNLOCKED;
static int64_t sntpBase=0;
inline void networkTimeSample(struct timeval *tv) {
  if(!tv || tv->tv_sec<=1600000000) return;
  int64_t base=tv->tv_sec-esp_timer_get_time()/1000000;
  portENTER_CRITICAL(&clockMux); sntpBase=base; portEXIT_CRITICAL(&clockMux);
}
inline time_t certificateTime() {
  portENTER_CRITICAL(&clockMux); int64_t base=sntpBase; portEXIT_CRITICAL(&clockMux);
  return base ? time_t(base+esp_timer_get_time()/1000000) : 0;
}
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
    time_t now = certificateTime();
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

inline WiFiClientSecure &tlsClientSpeech() { static DeviceTLSClient c; return c; }

inline void setupTLS() {
  WiFiClientSecure *clients[] = {&tlsClientLong(), &tlsClientShort(), &tlsClientEvent(), &tlsClientSpeech()};
  for (auto *client : clients) {
    client->setCACertBundle(caBundle);
    client->setHandshakeTimeout(8);
  }
}

bool g_needRender = false;
volatile bool g_portalActive = false;
bool g_retrySavedWiFi = false;
String g_apSsid, g_apPassword;
std::atomic<bool> g_updating{false};
std::atomic<int> g_otaPercent{0};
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
static char deviceKey[65]{};
static String setupPairingCode;

inline void updateSetupPairingCode() {
  setupPairingCode = "";
  if (!deviceKey[0]) return;
  constexpr char domain[] = "TF-X1 setup pairing v1";
  constexpr char alphabet[] = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  uint8_t tag[32];
  const auto *sha = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
  if (!sha || mbedtls_md_hmac(sha, reinterpret_cast<const uint8_t *>(deviceKey), 64,
                              reinterpret_cast<const uint8_t *>(domain), sizeof(domain) - 1, tag)) return;
  uint32_t value = (uint32_t(tag[0]) << 24) | (uint32_t(tag[1]) << 16) |
                   (uint32_t(tag[2]) << 8) | uint32_t(tag[3]);
  char code[7]{};
  for (int i = 0; i < 6; ++i) code[i] = alphabet[(value >> (27 - 5 * i)) & 31];
  setupPairingCode = code;
}

inline String trustedDeviceKey(const String &url) {
  if(!device_credential::headerAllowed(OTA_ORIGIN,url.c_str())) return "";
  AppGuard lk;
  return deviceKey;
}
inline void deviceHttpHeaders(HTTPClient &http,const String &url) {
  http.setFollowRedirects(HTTPC_DISABLE_FOLLOW_REDIRECTS);
  String key=trustedDeviceKey(url);
  if(key.length()) http.addHeader("X-TFX-Device-Key",key);
}
inline bool httpBeginEx(HTTPClient &http, const String &url, bool reuse) {
  http.setReuse(reuse);
  String scheme = url.substring(0, 8);
  scheme.toLowerCase();
  if (scheme.startsWith("https")) {
    WiFiClientSecure &c = reuse ? tlsClientLong() : tlsClientShort();
    if (!reuse) c.stop();          // 丢掉上一次残留会话
    c.setTimeout(reuse ? 35 : 6);  // 长轮询要等 28 秒才回

    if(!http.begin(c,url)) return false;
    deviceHttpHeaders(http,url);
    return true;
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
  String id, ticker, state, quality, exch;
  float price = 0, prev = 0, pct = 0;
  float series[120];
  int n = 0;
  bool stale = false;
};

struct MarketCandle {
  float open, high, low, close;
};

struct TodoItem {
  String text;
  bool done;
};

struct AppState {
  int rev = -1;
  String page = "agent";
  String agent = "idle";
  String title, detail, deviceName;
  String pairingCode;
  time_t pairingExpires = 0;
  bool pairingBound = false;
  bool agentHook = false;
  int brightness = 60, volume = 50;
  String city = "";
  int temp = INT_MIN;
  String wtext;
  int wlow = INT_MIN, whigh = INT_MIN;
  int humidity = INT_MIN, aqi = INT_MIN;
  String obsTime;
  TodoItem todos[4];
  int todoCount = 0, todoOpenCount = -1;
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
  bool voiceMode = true;
  int chimeVol = 60;
  String chimePreset = "westminster";   // 报时音色，见 audio.h
  bool localeEn = true;
  String timeFormat = "24h";
  String face = "flip";
  long tzOffset = 28800;

  // 日历
  int calYear = 0, calMonth = 0, calToday = 0;
  int calRows = 0;
  int8_t cal[6][7];

  enum class MarketChart { Line, Area, Candles };
  MarketSym market[3];
  MarketCandle marketCandles[30];
  int marketCandleCount = 0;
  int marketCount = 0;
  int marketRev = -1;
  String marketRange = "30D";
  MarketChart marketChart = MarketChart::Line;
  bool marketDetail = false;
  bool marketClockActive = false, marketFetchFailed = false;
  uint32_t marketLastOk = 0;
  bool showMarketClock() const {
    return page == "market" && marketClockActive && online && !marketFetchFailed &&
           millis() - marketLastOk < 90000;
  }

  // 闹钟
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
  String speechResult, speechId, speechSha;
};

static DeviceConfig cfg;
static AppState app;
static page_layout::Navigation navigation;
inline bool selectPage(const char *requested) {
  if(!navigation.select(requested)) return false;
  app.page=navigation.name();
  return true;
}
inline void savePageLayout(bool immediately=false) {
  static uint32_t lastTry=0;
  if(!navigation.dirty || (!immediately && millis()-lastTry<10000)) return;
  lastTry=millis();
  Preferences storage;
  if(storage.begin("tfx1",false) &&
     storage.putBytes("pageOrder", &navigation.order,sizeof navigation.order)==sizeof navigation.order)
    navigation.dirty=false;
}
#include "reminder_runtime.h"
inline bool hasOfflineHome() {
  AppGuard lk;
  return navigation.configured || local_reminders::offlineHome();
}
inline bool quietForPlayback(const AudioRequest &job) {
  if(job.use==AudioUse::Manual) return false;
  AppGuard lk;
  bool severe=job.alert && (!strcasecmp(job.alert->severity,"Severe") || !strcasecmp(job.alert->severity,"Extreme"));
  return !local_reminders::allowed(job.alert && job.alert->preview,severe);
}
inline int currentTimer() {
  int64_t utc=time(nullptr);
  if(app.timerRunning && local_reminders::schedule.displayDue && reminders::clockReady(utc)) {
    int64_t left=local_reminders::schedule.displayDue-utc;
    return left<=0 ? 0 : left>INT32_MAX ? INT32_MAX : (int)left;
  }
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

inline bool fetchSpeechClip(const char *digest, speech::Format format, uint8_t *&pcm, size_t &bytes) {
  if (!speech::digestId(digest) || g_portalActive || g_updating || WiFi.status() != WL_CONNECTED)
    return false;
  String url;
  { AppGuard lk; url = cfg.backend + "/device/voice/" + digest; }
  const bool tls = url.startsWith("https://");
  if (!tls && !url.startsWith("http://")) return false;
  String path = url.substring(url.indexOf('/', url.indexOf("://") + 3));
  WiFiClient plain;
  WiFiClient &client = tls ? static_cast<WiFiClient &>(tlsClientSpeech()) : plain;
  client.stop();
  HTTPClient http;
  http.setReuse(true);
  http.setConnectTimeout(3500);
  http.setTimeout(4000);
  if (!http.begin(client, url)) return false;
  const char *headers[] = {"X-Voice-Size"};
  http.collectHeaders(headers, 1);

  unsigned long started = millis();
  int total = 0;
  size_t offset = 0;
  uint8_t *data = nullptr;
  bool complete = false;
  do {
    if (g_portalActive || g_updating || millis() - started > 75000 ||
        !http.setURL(path + "?offset=" + String(offset)) || http.GET() != 200) break;
    String sizeText = http.header("X-Voice-Size");
    int declared = sizeText.toInt(), count = http.getSize();
    if (String(declared) != sizeText || !speech::validChunk(format, declared, total, offset, count)) break;
    if (!data) {
      total = declared;
      data = (uint8_t *)heap_caps_malloc(total, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
      if (!data) break;
    }
    size_t end = offset + count;
    unsigned long progress = millis();
    while (offset < end && millis() - progress < 4000 && millis() - started < 75000 &&
           !g_portalActive && !g_updating) {
      int available = client.available();
      if (available <= 0) {
        if (!client.connected()) break;
        delay(2);
        continue;
      }
      int n = client.read(data + offset, min((size_t)available, end - offset));
      if (n <= 0) break;
      offset += n;
      progress = millis();
    }
    if (offset != end) break;
    complete = offset == (size_t)total;
  } while (!complete);
  http.end();
  client.stop();
  if (complete) {
    uint8_t hash[32];
    if (!mbedtls_sha256_ret(data, total, hash, 0)) {
      char hex[65];
      for (int i = 0; i < 32; ++i) snprintf(hex + 2*i, 3, "%02x", hash[i]);
      if (strcmp(hex, digest) == 0) {
        pcm = data;
        bytes = total;
        return true;
      }
    }
  }
  free(data);
  return false;
}

inline void finishAudioRequest(const AudioRequest &job, const char *result, bool ok) {
  AppGuard lk;
  const char *id = job.commandId;
  app.speechResult = result;
  app.speechId = id;
  app.speechSha = job.digest;
  if (Serial) Serial.printf("SPEECH:%s,id=%s,sha=%s\n", result, id, job.digest);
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
  if (i < 0 || i > 6) return "";
  static const char *const en[]={"Mo","Tu","We","Th","Fr","Sa","Su"};
  static const char *const zh[]={"一","二","三","四","五","六","日"};
  if (!i18nReady) return app.localeEn ? en[i] : zh[i];
  JsonArray a = I18N["weekdays"].as<JsonArray>();
  const char* v = a[i] | (const char*)nullptr;
  return v ? v : "";
}

inline const char* WD_FULL(int i) {
  if (i < 0 || i > 6) return "";
  if (!i18nReady) return WD_SHORT(i);
  JsonArray a = I18N["weekdays_full"].as<JsonArray>();
  const char* v = a[i] | (const char*)nullptr;
  return v ? v : "";
}

inline const char* MON_NAME(int m) {
  if (m < 1 || m > 12) return "";
  static const char *const en[]={"Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"};
  if (!i18nReady) return en[m-1];
  JsonArray a = I18N["months"].as<JsonArray>();
  const char* v = a[m - 1] | (const char*)nullptr;
  return v ? v : "";
}

// Phone setup is served entirely by the screen, including captive DNS.
static DNSServer setupDNS;
enum class SetupPhase { Ready, Testing, Failed, Joined, Cancel };
static SetupPhase setupPhase = SetupPhase::Ready;
inline const char *setupPhaseName() {
  switch (setupPhase) {
    case SetupPhase::Ready:   return "READY";
    case SetupPhase::Testing: return "TESTING";
    case SetupPhase::Failed:  return "FAILED";
    case SetupPhase::Joined:  return "JOINED";
    case SetupPhase::Cancel:  return "CANCEL";
  }
  return "UNKNOWN";
}
static String setupSsid, setupPass, setupMessage, setupToken;
static unsigned long setupSince, setupRetryAt;
static bool suppressAutoSetup = false;
static std::atomic<uint32_t> stationIpGeneration{0};
static std::atomic<uint32_t> stationNetworkGeneration{0};
static std::atomic<uint32_t> stationDisconnects{0};
static std::atomic<unsigned> stationDisconnectReason{0};
static std::atomic<uint32_t> stationRecoveryAttempts{0};
static device_policy::StationRecovery stationRecovery;
static uint32_t testedGeneration = 0;
static bool candidateStarted = false;

inline String setupRandom(unsigned length) {
  static const char alphabet[] = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  String out;
  out.reserve(length);
  while (length--) out += alphabet[esp_random() & 31];
  return out;
}

inline bool legacyLanBackend(const String &url) {
  int scheme = url.indexOf("://");
  if (scheme < 0) return false;
  String host = url.substring(scheme + 3);
  int slash = host.indexOf('/');
  if (slash >= 0) host.remove(slash);
  int port = host.indexOf(':');
  if (port >= 0) host.remove(port);
  host.toLowerCase();
  IPAddress ip;
  if (!ip.fromString(host)) return host == "localhost" || host.endsWith(".local") || host.indexOf('.') < 0;
  return ip[0] == 10 || ip[0] == 127 || (ip[0] == 192 && ip[1] == 168) ||
         (ip[0] == 172 && ip[1] >= 16 && ip[1] <= 31) || (ip[0] == 169 && ip[1] == 254);
}

inline bool writeNetworkProfile(Preferences &nvs, const DeviceConfig &profile) {
  StaticJsonDocument<1024> record;
  record["ssid"] = profile.ssid;
  record["pass"] = profile.pass;
  record["backend"] = profile.backend;
  String json;
  if (record.overflowed() || !serializeJson(record, json)) return false;
  return nvs.putString("netProfile", json) == json.length();
}

inline void loadConfig() {
  Preferences cred;
  uint8_t storedKey[device_credential::bytes];
  if(cred.begin("tfx-auth",true) && cred.getBytesLength("key")==sizeof storedKey &&
     cred.getBytes("key",storedKey,sizeof storedKey)==sizeof storedKey)
    device_credential::encode(storedKey,deviceKey);
  cred.end();
  updateSetupPairingCode();
  prefs.begin("tfx1", false);
  StaticJsonDocument<1024> record;
  if (!deserializeJson(record, prefs.getString("netProfile", "")) &&
      record["ssid"].is<const char *>() && record["pass"].is<const char *>()) {
    cfg.ssid = record["ssid"].as<String>();
    cfg.pass = record["pass"].as<String>();
    cfg.backend = record["backend"] | BACKEND_DEFAULT;
  } else {
    cfg.ssid = prefs.getString("ssid", "");
    cfg.pass = prefs.getString("pass", "");
    cfg.backend = prefs.getString("backend", BACKEND_DEFAULT);
  }
  page_layout::Order cached{};
  if(prefs.getBytesLength("pageOrder")==sizeof cached &&
     prefs.getBytes("pageOrder",&cached,sizeof cached)==sizeof cached) navigation.restore(cached);
  app.page=navigation.name();
  app.brightness = prefs.getInt("bright", 60);
  app.volume = prefs.getInt("vol", 50);
  app.deviceName = prefs.getString("displayName", "");
  g_ack = prefs.getString("cmdAck", "");
  g_bootUpgrade = prefs.getString("otaBoot", "");
  prefs.end();
}

inline void saveConfig() {
  prefs.begin("tfx1", false);
  if (prefs.isKey("netProfile")) writeNetworkProfile(prefs, cfg);
  else prefs.putString("backend", cfg.backend);
  prefs.putInt("bright", app.brightness);
  prefs.putInt("vol", app.volume);
  prefs.end();
}

inline String htmlValue(String value) {
  value.replace("&", "&amp;"); value.replace("<", "&lt;");
  value.replace(">", "&gt;"); value.replace("\"", "&quot;");
  return value;
}

static const char SETUP_HEAD[] PROGMEM = R"HTML(<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>TF-X1 · Wi-Fi Setup</title><style>
*{box-sizing:border-box}body{margin:0;background:#f4f6f8;color:#17272c;font:16px/1.55 system-ui,sans-serif}main{max-width:30rem;margin:auto;padding:32px 20px}
h1{font-size:26px;margin:0 0 4px}p{margin:8px 0 18px}label{display:block;margin-top:16px;font-weight:600}input,select,button{width:100%;font:inherit;padding:11px;border:1px solid #839598;border-radius:8px;background:white;color:inherit}button{margin-top:16px;background:#105950;color:white;border:0;font-weight:600}button.quiet{background:white;color:#105950;border:1px solid #839598}
small{color:#425457}p[role=status]{padding:12px;background:#fff;border-left:3px solid #14776b}
</style></head><body><main><h1>Connect to Wi-Fi</h1>)HTML";

inline void sendSetupPage() {
  String page = FPSTR(SETUP_HEAD);
  if (setupPhase == SetupPhase::Testing || setupPhase == SetupPhase::Joined || setupPhase == SetupPhase::Cancel) {
    page += "<p role=status>" + htmlValue(setupMessage) + "</p>";
    if (setupPhase == SetupPhase::Testing) page += "<script>setTimeout(()=>location.replace('/'),1800)</script><noscript><a href='/'>Refresh connection status</a></noscript>";
  } else {
    page += "<p>Choose a 2.4 GHz network. If your phone says the hotspot has no internet access, stay connected.</p>";
    if (setupMessage.length()) page += "<p role=status>" + htmlValue(setupMessage) + "</p>";
    page += R"HTML(<form method="post" action="/save"><label for="network">Available networks</label>
<select id="network" name="network"><option value="">Enter a network manually</option></select>
<small id="scan">Scanning for nearby networks…</small>
<label for="ssid">Network name (for manual setup)</label><input id="ssid" name="ssid" maxlength="32" autocapitalize="off" spellcheck="false">
<label for="pass">Wi-Fi password</label><input id="pass" name="pass" type="password" maxlength="64" autocomplete="new-password">
<small>Leave the password blank for an open network. Settings are saved after the display connects.</small>)HTML";
    page += "<input type=hidden name=token value=\"" + setupToken + "\"><button>Test and Save</button></form>";
    page += R"HTML(<script>
const pick=document.querySelector('#network'), manual=document.querySelector('#ssid'), note=document.querySelector('#scan');
pick.onchange=()=>{ manual.disabled=!!pick.value; if(pick.value) manual.value=''; };
async function networks(){try{let r=await fetch('/networks',{cache:'no-store'}), d=await r.json();
if(d.busy){setTimeout(networks,900);return}
for(const n of d.names)pick.add(new Option(n,n));
note.textContent=d.names.length?'If your network is missing, enter its name manually.':'No networks found. Enter your network name manually.';
}catch(e){note.textContent='Scan unavailable. Enter your network name manually.'}}networks();
</script>)HTML";
  }
  if (setupPhase != SetupPhase::Joined && setupPhase != SetupPhase::Cancel)
    page += "<form method=post action=/cancel><input type=hidden name=token value=\"" + setupToken +
            "\"><button class=quiet>Cancel Setup</button></form>";
  page += "</main></body></html>";
  portal.send(200, "text/html; charset=utf-8", page);
}

inline bool setupRequest(bool writing = false) {
  portal.sendHeader("Cache-Control", "no-store");
  portal.sendHeader("Referrer-Policy", "no-referrer");
  if (portal.client().localIP() != WiFi.softAPIP() ||
      (writing && (portal.hostHeader() != WiFi.softAPIP().toString() &&
                   portal.hostHeader() != WiFi.softAPIP().toString() + ":80")) ||
      (writing && portal.arg("token") != setupToken)) {
    portal.send(403, "text/plain", "Open the setup address on the device.");
    return false;
  }
  return true;
}

inline void beginSavedNetwork() {
  if (cfg.ssid.length()) WiFi.begin(cfg.ssid.c_str(), cfg.pass.length() ? cfg.pass.c_str() : nullptr);
  else WiFi.disconnect(false, false);
}

inline void startPortal(bool retrySavedWiFi = false) {
  if (g_portalActive || g_updating) return;
  g_portalActive = true;
  WiFi.mode(WIFI_AP_STA);
  // Refuse trials if the SDK cannot keep candidate credentials out of flash.
  if (esp_wifi_set_storage(WIFI_STORAGE_RAM) != ESP_OK) {
    WiFi.mode(WIFI_STA);
    g_portalActive = false;
    return;
  }
  WiFi.setAutoReconnect(false);
  g_apSsid = String(DEVICE_NAME) + "-" + String((uint32_t)(ESP.getEfuseMac() & 0xFFFF), HEX);
  char digits[9];
  constexpr uint32_t decimalRange = 100000000;
  uint32_t randomValue;
  do { randomValue = esp_random(); } while (randomValue >= UINT32_MAX - UINT32_MAX % decimalRange);
  snprintf(digits, sizeof(digits), "%08lu", (unsigned long)(randomValue % decimalRange));
  g_apPassword = digits;
  if (!WiFi.softAP(g_apSsid.c_str(), g_apPassword.c_str())) {
    WiFi.mode(WIFI_STA);
    g_portalActive = false;
    return;
  }
  g_retrySavedWiFi = retrySavedWiFi;
  setupSince = setupRetryAt = millis();
  setupPhase = SetupPhase::Ready;
  setupToken = setupRandom(24);
  setupMessage = "";
  setupDNS.start(53, "*", WiFi.softAPIP());
  WiFi.scanDelete();
  WiFi.scanNetworks(true);

  static bool routesInstalled = false;
  if (!routesInstalled) {
    routesInstalled = true;
    portal.on("/", HTTP_GET, []() {
      if (!setupRequest()) return;
      if (portal.hostHeader() != WiFi.softAPIP().toString() && portal.hostHeader() != WiFi.softAPIP().toString() + ":80") {
        portal.sendHeader("Location", "http://" + WiFi.softAPIP().toString() + "/");
        portal.send(302);
        return;
      }
      g_retrySavedWiFi = false;
      sendSetupPage();
    });
    portal.on("/networks", HTTP_GET, []() {
      if (!setupRequest()) return;
      DynamicJsonDocument doc(4096);
      int found = WiFi.scanComplete();
      doc["busy"] = found == WIFI_SCAN_RUNNING;
      JsonArray names = doc.createNestedArray("names");
      for (int i = 0; i < found && names.size() < 40; ++i) {
        String ssid = WiFi.SSID(i);
        if (!ssid.length()) continue;
        bool seen = false;
        for (JsonVariant name : names) if (ssid == name.as<const char *>()) { seen = true; break; }
        if (!seen) names.add(ssid);
      }
      String body;
      serializeJson(doc, body);
      portal.send(200, "application/json", body);
    });
    portal.on("/save", HTTP_POST, []() {
      if (!setupRequest(true)) return;
      if (setupPhase == SetupPhase::Ready || setupPhase == SetupPhase::Failed) {
        setupSsid = portal.arg("network");
        if (!setupSsid.length()) setupSsid = portal.arg("ssid");
        setupPass = portal.arg("pass");
        bool validPsk = true;
        if (setupPass.length() == 64) {
          for (size_t i = 0; i < 64; ++i)
            if (!isxdigit(static_cast<unsigned char>(setupPass[i]))) { validPsk = false; break; }
        }
        if (!validPsk || !setupSsid.length() || setupSsid.length() > 32 || setupPass.length() > 64 ||
            (setupPass.length() && setupPass.length() < 8)) {
          setupPass = "";
          setupPhase = SetupPhase::Failed;
          setupMessage = "Use a network name of 1–32 bytes and a password of 8–63 characters or a 64-digit hexadecimal key.";
        } else {
          esp_wifi_scan_stop();
          WiFi.scanDelete();
          WiFi.disconnect(false, false);
          candidateStarted = false;
          g_retrySavedWiFi = false;
          setupSince = millis();
          setupPhase = SetupPhase::Testing;
          setupMessage = "Checking Wi-Fi and waiting for an IP address. This can take up to 25 seconds. If the hotspot disconnects, reconnect and refresh this page.";
        }
      }
      portal.sendHeader("Location", "/");
      portal.send(303);
    });
    portal.on("/cancel", HTTP_POST, []() {
      if (!setupRequest(true)) return;
      if (setupPhase != SetupPhase::Joined) {
        setupPhase = SetupPhase::Cancel;
        setupSince = millis();
        setupMessage = "Setup canceled. The display will return to its previous network.";
      }
      sendSetupPage();
    });
    portal.onNotFound([]() {
      if (!setupRequest()) return;
      portal.sendHeader("Location", "http://" + WiFi.softAPIP().toString() + "/");
      portal.send(302);
    });
  }
  portal.begin();
}

inline void startNetworkClock() {
  // SNTP runs asynchronously; TLS clients reject handshakes until UTC is usable.
  sntp_set_time_sync_notification_cb(networkTimeSample);
  configTime(0, 0, NTP_SERVER2, "pool.ntp.org", "time.cloudflare.com");
}

inline bool connectWiFi(void (*serviceBootUsb)()) {
  WiFi.onEvent([](WiFiEvent_t event, WiFiEventInfo_t info) {
    if (event == ARDUINO_EVENT_WIFI_STA_GOT_IP) {
      ++stationIpGeneration;
      ++stationNetworkGeneration;
    } else if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) {
      stationDisconnectReason = info.wifi_sta_disconnected.reason;
      ++stationDisconnects;
      ++stationNetworkGeneration;
    } else if (event == ARDUINO_EVENT_WIFI_STA_LOST_IP) {
      ++stationNetworkGeneration;
    }
  });
  // The network worker schedules retries and gives DHCP time to finish.
  WiFi.setAutoReconnect(false);
  WiFi.mode(WIFI_STA);
  // Recover an older SDK-only profile before placing all trial Wi-Fi settings in RAM.
  if (!cfg.ssid.length()) {
    wifi_config_t old{};
    if (esp_wifi_get_config(WIFI_IF_STA, &old) == ESP_OK && old.sta.ssid[0]) {
      char ssid[33]{}, pass[65]{};
      memcpy(ssid, old.sta.ssid, sizeof old.sta.ssid);
      memcpy(pass, old.sta.password, sizeof old.sta.password);
      cfg.ssid = ssid;
      cfg.pass = pass;
    }
  }
  if (esp_wifi_set_storage(WIFI_STORAGE_RAM) != ESP_OK) return false;
  WiFi.setSleep(false);
  if (!cfg.ssid.length()) return false;
  beginSavedNetwork();
  unsigned long started = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - started < WIFI_TIMEOUT_MS) {
    serviceBootUsb();
    delay(25);
  }
  if (WiFi.status() != WL_CONNECTED) return false;
  return true; // netTask starts SNTP on the first association.
}

// Called only by the network worker, including during OTA.
inline bool maintainStation() {
  bool hasIp = WiFi.status() == WL_CONNECTED;
  if (!cfg.ssid.length()) return hasIp;
  wifi_ap_record_t ap{};
  bool associated = !hasIp && esp_wifi_sta_get_ap_info(&ap) == ESP_OK;
  auto action = stationRecovery.poll(millis(), hasIp, associated);
  if (action == device_policy::StationAction::Connect) {
    ++stationRecoveryAttempts;
    esp_wifi_connect();
  } else if (action == device_policy::StationAction::Renew) {
    ++stationRecoveryAttempts;
    esp_wifi_disconnect();
  }
  return hasIp;
}

inline void stopSetup() {
  portal.stop();
  setupDNS.stop();
  WiFi.scanDelete();
  WiFi.softAPdisconnect(false);
  WiFi.mode(WIFI_STA);
  setupPass = setupToken = g_apPassword = "";
  g_portalActive = false;
  AppGuard lk;
  g_needRender = true;
}

inline void servePortalLoop() {
  static unsigned long lostSince = 0;
  if (!g_portalActive) {
    if (WiFi.status() == WL_CONNECTED) {
      lostSince = 0;
      suppressAutoSetup = false;
    } else if (!lostSince) {
      lostSince = millis();
    } else if (!suppressAutoSetup && !hasOfflineHome() && millis() - lostSince >= 60000) {
      startPortal(true);
      lostSince = millis();
    }
    return;
  }
  setupDNS.processNextRequest();
  portal.handleClient();
  if (setupPhase == SetupPhase::Cancel && millis() - setupSince >= 1200) {
    WiFi.disconnect(false, false);
    beginSavedNetwork();
    suppressAutoSetup = true;
    stopSetup();
    return;
  }
  if (setupPhase == SetupPhase::Joined && millis() - setupSince >= 10000) ESP.restart();
  if (setupPhase == SetupPhase::Testing) {
    // Even when re-entering the same SSID, require a fresh association and DHCP event.
    // Otherwise a cached WL_CONNECTED/IP from the previous password could pass the trial.
    if (!candidateStarted && WiFi.status() != WL_CONNECTED) {
      wifi_ap_record_t previous{};
      if (esp_wifi_sta_get_ap_info(&previous) != ESP_OK) {
        testedGeneration = stationIpGeneration.load();
        WiFi.begin(setupSsid.c_str(), setupPass.length() ? setupPass.c_str() : nullptr);
        candidateStarted = true;
      }
    }
    bool joined = candidateStarted && stationIpGeneration.load() != testedGeneration &&
                  WiFi.status() == WL_CONNECTED && WiFi.SSID() == setupSsid && uint32_t(WiFi.localIP());
    if (joined) {
      DeviceConfig next{setupSsid, setupPass, legacyLanBackend(cfg.backend) ? String(BACKEND_DEFAULT) : cfg.backend};
      Preferences nvs;
      bool saved = nvs.begin("tfx1", false) && writeNetworkProfile(nvs, next);
      nvs.end();
      setupPass = "";
      setupSince = millis();
      setupPhase = saved ? SetupPhase::Joined : SetupPhase::Failed;
      setupMessage = saved ? "Connected. Wi-Fi settings saved. The display will restart within 10 seconds. You can reconnect your phone to your usual network." :
                             "Connected, but the display could not save the network. The previous settings are still saved. Please try again.";
      if (!saved) beginSavedNetwork();
    } else if (millis() - setupSince >= 25000) {
      setupMessage = WiFi.status() == WL_NO_SSID_AVAIL ? "Network not found. Check the 2.4 GHz network name and try again." :
          "Could not connect or obtain an IP address. Check the password, 2.4 GHz settings, and DHCP, then try again. The previous settings are still saved.";
      setupPhase = SetupPhase::Failed;
      setupPass = "";
      WiFi.disconnect(false, false);
      beginSavedNetwork();
    }
  } else if (g_retrySavedWiFi && setupPhase == SetupPhase::Ready) {
    if (WiFi.status() == WL_CONNECTED) {
      stopSetup();
      startNetworkClock();
    } else if (cfg.ssid.length() && millis() - setupRetryAt >= 15000) {
      setupRetryAt = millis();
      beginSavedNetwork();
    }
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
struct SyncAllocator {
  void *allocate(size_t n) {
    void *p=heap_caps_malloc(n,MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT);
    return p ? p : malloc(n);
  }
  void deallocate(void *p) {free(p);}
  void *reallocate(void *p,size_t n) {return realloc(p,n);}
};

// HTTPClient decodes chunked and fixed-length bodies into the same bounded sink.
struct MarketBody : Stream {
  static constexpr size_t limit=16384;
  char *data;
  size_t used=0;
  uint32_t started=millis();
  explicit MarketBody(char *buffer):data(buffer) {}
  int available() override {return 0;}
  int read() override {return -1;}
  int peek() override {return -1;}
  void flush() override {}
  size_t write(uint8_t value) override {return write(&value,1);}
  size_t write(const uint8_t *bytes,size_t size) override {
    if(size>limit-used || millis()-started>=6000) return 0;
    memcpy(data+used,bytes,size);
    used+=size;
    return size;
  }
};

inline bool marketError() {
  AppGuard lk;
  bool changed=!app.marketFetchFailed;
  app.marketFetchFailed=true;
  return changed;
}

inline bool marketNumber(JsonVariantConst value,float &out) {
  if(!value.is<float>()) return false;
  out=value.as<float>();
  return isfinite(out);
}

inline bool applyMarketBody(char *data,size_t bytes) {
  static BasicJsonDocument<SyncAllocator> mdoc(16384);
  mdoc.clear();
  DeserializationError err=deserializeJson(mdoc,data,bytes,DeserializationOption::NestingLimit(5));
  bool changed=mdoc["changed"] | false;
  JsonArrayConst symbols=mdoc["symbols"].as<JsonArrayConst>();
  if(err || !mdoc["rev"].is<int>() || !mdoc["changed"].is<bool>() || (changed && symbols.isNull())) {
    LOGF("[market] JSON: %s  body=%u B\n",err ? err.c_str() : "schema",(unsigned)bytes);
    return marketError();
  }

  AppGuard lk;
  int rev=mdoc["rev"].as<int>();
  if(rev<0 || (!changed && rev!=app.marketRev)) return marketError();
  bool wasClock=app.showMarketClock();
  bool recovered=app.marketFetchFailed;
  app.marketLastOk=millis();
  app.marketFetchFailed=false;
  app.marketClockActive=mdoc["clock_active"] | false;
  if(!changed) return recovered || wasClock!=app.showMarketClock();

  app.marketRev=rev;
  app.marketRange=String(mdoc["range"] | "1D").substring(0,5);
  const char *chart=mdoc["chart"] | "line";
  app.marketChart=!strcmp(chart,"candles") ? AppState::MarketChart::Candles :
                  !strcmp(chart,"area") ? AppState::MarketChart::Area : AppState::MarketChart::Line;
  app.marketDetail=mdoc["layout"] == "detail";
  app.marketCount=0;
  app.marketCandleCount=0;
  for(JsonObjectConst o : symbols) {
    if(app.marketCount>=3) break;
    if(o.isNull()) continue;
    MarketSym &m=app.market[app.marketCount];
    m.id=String(o["id"] | "").substring(0,24);
    m.ticker=String(o["ticker"] | "").substring(0,24);
    m.state=String(o["state"] | "").substring(0,12);
    m.quality=String(o["quality"] | "").substring(0,8);
    m.exch=String(o["exchange"] | "").substring(0,24);
    m.price=o["price"] | 0.0f;
    m.prev=o["prev"] | 0.0f;
    if(!marketNumber(o["pct"],m.pct)) m.pct=NAN;
    m.stale=o["stale"] | false;
    m.n=0;
    for(JsonVariantConst value : o["series"].as<JsonArrayConst>()) {
      if(m.n>=120) break;
      float sample;
      if(marketNumber(value,sample)) m.series[m.n++]=sample;
    }
    if(app.marketCount==0) {
      for(JsonArrayConst row : o["candles"].as<JsonArrayConst>()) {
        if(app.marketCandleCount>=30) break;
        MarketCandle candle;
        if(row.size()!=5 || !row[0].is<uint32_t>() || !row[0].as<uint32_t>() ||
           !marketNumber(row[1],candle.open) || !marketNumber(row[2],candle.high) ||
           !marketNumber(row[3],candle.low) || !marketNumber(row[4],candle.close) ||
           candle.low>min(candle.open,candle.close) || candle.high<max(candle.open,candle.close)) continue;
        app.marketCandles[app.marketCandleCount++]=candle;
      }
    }
    ++app.marketCount;
  }
  return true;
}

inline bool syncMarket() {
  static uint32_t lastTry=0;
  static bool attempted=false;

  uint32_t now=millis();
  String url;
  {
    AppGuard lk;
    if(app.page!="market") {attempted=false; return false;}
    if(attempted && now-lastTry<(app.marketFetchFailed ? 3000 : MARKET_INTERVAL_MS)) return false;
    url=cfg.backend+"/device/market?mac="+WiFi.macAddress()+"&rev="+String(app.marketRev)+"&v=2";
  }
  lastTry=now;
  attempted=true;

  static char *buffer=nullptr;
  if(!buffer) buffer=static_cast<char *>(SyncAllocator().allocate(MarketBody::limit));
  if(!buffer) return marketError();

  HTTPClient http;
  http.setConnectTimeout(2500);
  http.setTimeout(3000);
  if(!httpBegin(http,url)) return marketError();
  int code=http.GET(), expected=http.getSize();
  MarketBody body(buffer);
  int received=code==200 && expected<=(int)MarketBody::limit ? http.writeToStream(&body) : -1;
  httpClose(http);
  if(received<=0 || body.used!=(size_t)received || (expected>=0 && received!=expected)) return marketError();
  return applyMarketBody(body.data,body.used);
}

// Keep truncated strings valid UTF-8, including place names.
template<size_t N> inline void copyAlertField(char (&dest)[N], const char *src) {
  size_t len = strnlen(src, N);
  if (len == N) {
    len = N - 1;
    while (len && (static_cast<unsigned char>(src[len]) & 0xc0) == 0x80) --len;
  }
  memcpy(dest, src, len);
  dest[len] = 0;
}

struct SyncResult {
  const char *io="none", *json="unread";
  int status=0, expected=-1;
  unsigned request=0, bytes=0, ms=0;
};
static SyncResult lastSync,lastError,lastFull;
static unsigned syncPasses=0,syncFailures=0;
static std::atomic<const char*> syncPhase{"idle"};
static const char *otaDecision="unseen";
inline void printNetworkStatus() {
  AppGuard lk;
  Serial.printf("NET:STATUS wifi=%d utc=%d phase=%s io=%s http=%d req=%u len=%d rx=%u ms=%u json=%s "
                "ok=%u fail=%u last_err=%s err_http=%d err_rx=%u err_json=%s full_rx=%u "
                "ota=%s receipt=%d busy=%d wifi_drops=%lu wifi_reason=%u wifi_retries=%lu uptime_ms=%lu reset=%d\n",
    int(WiFi.status()==WL_CONNECTED),int(certificateTime()!=0),syncPhase.load(),lastSync.io,
    lastSync.status,lastSync.request,lastSync.expected,lastSync.bytes,lastSync.ms,lastSync.json,
    syncPasses,syncFailures,lastError.io,lastError.status,lastError.bytes,lastError.json,lastFull.bytes,
    otaDecision,int(g_bootUpgrade.length()!=0),int(g_busyId.length()!=0),
    (unsigned long)stationDisconnects.load(),stationDisconnectReason.load(),
    (unsigned long)stationRecoveryAttempts.load(),millis(),int(esp_reset_reason()));
}

inline void acceptCommand(const String &cmd, const String &id, JsonObjectConst metadata) {
  const bool ota=cmd.startsWith("OTA:");
  if (g_bootUpgrade.length()) {if(ota) otaDecision="prior_receipt"; return;}
  if(ota) {
    if(id.isEmpty()) {otaDecision="missing_id"; return;}
    if(id==g_ack) {otaDecision="already_acked"; return;}
    if(g_updating || g_busyId.length() || g_otaSpec.length()) {otaDecision="busy"; return;}
    if(g_retryCommandAt && (int32_t)(millis()-g_retryCommandAt)<0) {otaDecision="backoff"; return;}
  }
  if (id.length() && (id == g_ack || g_busyId.length() ||
      (g_retryCommandAt && (int32_t)(millis() - g_retryCommandAt) < 0))) return;
  g_retryCommandAt = 0;
  weather_playback::Card card{};
  if (!metadata.isNull() && (cmd.startsWith("VOICE:") || cmd.startsWith("VOICE16:") ||
                             cmd == "ALERT:beep" || cmd == "ALERT:voice")) {
    copyAlertField(card.event, metadata["event"] | "");
    copyAlertField(card.severity, metadata["severity"] | "");
    copyAlertField(card.area, metadata["area"] | "");
    copyAlertField(card.ends, metadata["ends"] | "");
    copyAlertField(card.id, id.c_str());
    card.preview = metadata["preview"] | false;
  }
  if (cmd.startsWith("PAGE:")) selectPage(cmd.c_str()+5); // consume stale commands for hidden pages
  else if (cmd == "SELFTEST") {
    app.wantSelfTest = true;
    g_busyId = id;
    return;
  }
  else if (cmd == "REBOOT") {
    if (persistAck(id)) g_reboot = true;
    return;
  } else if (cmd.startsWith("CHIME:")) {
    if (queueAudio(app.voiceMode ? AudioKind::Preview : AudioKind::Tone, 3, app.chimeVol,
                   cmd.substring(6), id)) g_busyId = id;
    return;
  } else if (cmd == "BEEP:once" || cmd == "TIMER:done" || cmd == "ALERT:beep" || cmd == "ALERT:voice") {
    AudioKind kind = AudioKind::Tone;
    if (cmd == "ALERT:voice") kind = AudioKind::Alert;
    else if (app.voiceMode && cmd == "BEEP:once") kind = AudioKind::Alarm;
    else if (app.voiceMode && cmd == "TIMER:done") kind = AudioKind::Timer;
    bool weather = cmd.startsWith("ALERT:");
    if (!weather && local_reminders::schedule.local) {
      // Previous-protocol deliveries can still be in flight while upgrading.
      if (persistAck(id)) g_busyId="";
    } else if (queueAudio(kind, 1, app.volume, "beep", id, "", speech::Format::Pcm8, &card,
                          weather ? AudioUse::Weather : AudioUse::Routine)) g_busyId = id;
    return;
  } else if (cmd.startsWith("VOICE:") || cmd.startsWith("VOICE16:")) {
    bool wide = cmd.startsWith("VOICE16:");
    if (queueAudio(AudioKind::Dynamic, 1, app.volume, "", id, cmd.substring(wide ? 8 : 6),
                   wide ? speech::Format::MuLaw16 : speech::Format::Pcm8, &card, AudioUse::Weather)) g_busyId = id;
    return;
  } else if (ota) {
    otaDecision="accepted";
    g_otaSpec = cmd; // keep even an empty/malformed spec for a correlated failure report
    g_busyId = id;
    return;
  } else return;
  if (id.length()) {
    g_busyId = id;
    g_completedId = id;
  }
}

// 解析并应用一次同步载荷（短轮询与长轮询共用）
inline bool applySyncBody(const char *body, bool &changed, SyncResult &result) {
  // 静态文档只分配一次，避免每秒 malloc 造成堆碎片
  static BasicJsonDocument<SyncAllocator> doc(49152);
  doc.clear();
  DeserializationError err = deserializeJson(doc, body,result.bytes);
  if (err || !device_policy::validSnapshot(doc.as<JsonObjectConst>())) {
    result.json=err ? err.c_str() : "schema";
    LOGF("[sync] JSON 失败: %s  body=%u B\n", err.c_str(), result.bytes);
    return false;
  }

  result.json="accepted";
  app.rev = doc["rev"] | app.rev;

  long st = doc["server_time"] | 0;
  if (st > 1600000000L && labs(st-time(nullptr))>1) {
    struct timeval tv = {(time_t)st, 0};
    settimeofday(&tv, nullptr);      // 系统时间统一用 UTC
  }
  app.tzOffset = doc["local"]["utc_offset"] | app.tzOffset;

  String pairingCode = doc["pairing_code"] | "";
  bool validPairing = pairingCode.length() == 4;
  for (unsigned i = 0; validPairing && i < 4; ++i) {
    validPairing = pairingCode[i] >= 'A' && pairingCode[i] <= 'Z';
  }
  validPairing |= setupPairingCode.length() && pairingCode == setupPairingCode;
  bool pairingBound = doc["pairing_bound"] | false;
  time_t pairingExpires = doc["pairing_expires"] | 0L;
  if (!validPairing || pairingBound || pairingExpires <= time(nullptr)) pairingCode = "";
  if (app.pairingCode != pairingCode || app.pairingBound != pairingBound) {
    app.pairingCode = pairingCode;
    app.pairingBound = pairingBound;
    g_needRender = true;
  }
  app.pairingExpires = pairingCode.length() ? pairingExpires : 0;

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
    const char* loc = i18n["locale"] | "en-US";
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
    app.agentHook = a["slot"] == "Hook";
  }
  const char *displayName = doc["device_name"] | (const char *)nullptr;
  if (displayName && strlen(displayName) <= 64 && app.deviceName != displayName) {
    app.deviceName = displayName;
    Preferences names;
    if (names.begin("tfx1", false)) {
      names.putString("displayName", displayName);
      names.end();
    }
  }

  JsonObject p = doc["pages"];
  navigation.snapshot(p);
  app.page=navigation.name();
  savePageLayout(true);

  JsonObject w = doc["weather"];
  if (!w.isNull()) {
    app.city = String((const char*)(w["city"] | ""));
    app.temp = device_policy::weatherNumber(w, "temp");
    app.wtext = String((const char*)(w["text"] | ""));
    app.wlow = device_policy::weatherNumber(w, "low");
    app.whigh = device_policy::weatherNumber(w, "high");
    app.humidity = device_policy::weatherNumber(w, "humidity");
    app.aqi = device_policy::weatherNumber(w, "aqi");
    app.wunit = String((const char*)(w["unit"] | "C"));
    app.obsTime = String((const char*)(w["obs_time"] | ""));
  }

  JsonArray todos = doc["todos"];
  app.todoOpenCount = device_policy::openTodoCount(todos);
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
  JsonObject stg = doc["settings"];
  if (!stg.isNull()) {
    const char* cs = stg["color_scheme"] | "us";
    app.usColors = (strcmp(cs, "cn") != 0);
  }
  // 闹钟
  if (local_reminders::noticeKind == reminders::Kind::None) {
    JsonObject al = doc["alarm"];
    app.alarmActive = !(doc["local_reminders"]|false) && !al.isNull();
    if (app.alarmActive) {
      app.alarmLabel = (doc["quiet"]["hide_labels"]|true) ? "" : (al["label"] | "");
      app.alarmTime = al["time"] | "";
    }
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
    app.voiceMode = strcmp(chime["mode"] | "voice", "tone") != 0;
    app.chimeVol = chime["volume"] | 60;
    app.chimePreset = String((const char*)(chime["preset"] | "westminster"));
  }

  local_reminders::snapshot(doc.as<JsonObjectConst>());
  local_reminders::tick(true);

  JsonArray cmds = doc["cmd"];
  if (!cmds.isNull()) {
    const char *id = doc["cmd_id"] | "";
    if(cmds.size() && cmds[0].is<const char*>() && !strncmp(cmds[0].as<const char*>(),"OTA:",4) &&
        (!device_policy::uuid(id) || cmds.size()!=1)) otaDecision="bad_envelope";
    if (!doc.containsKey("cmd_id") || (device_policy::uuid(id) && cmds.size() == 1)) {
      for (JsonVariant item : cmds) {
        if (item.is<const char*>()) acceptCommand(item.as<String>(), id,
            cmds.size() == 1 ? doc["cmd_alert"].as<JsonObjectConst>() : JsonObjectConst());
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
  ka.c->setTimeout(5);
  if (!ka.c->connect(host.c_str(), (uint16_t)port)) { kaClose(); return false; }
  ka.host = host;
  ka.port = port;
  ka.tls = tls;
  ka.uses = 0;
  return true;
}

// 返回 HTTP 状态码（0 = 网络层失败），body 写入 out
inline bool kaGet(const String &url,char *out,SyncResult &result,uint32_t firstByteMs) {
  String host,path; int port; bool tls;
  if(!kaSplit(url,host,port,path,tls)) {result.io="url"; return false;}
  if(tls && !certificateTime()) {result.io="await_utc"; return false;}
  syncPhase="connect";
  if(!kaEnsure(host,port,tls)) {result.io="connect"; return false;}
  ++ka.uses;
  String req="GET "+path+" HTTP/1.1\r\nHost: "+host;
  if(port!=(tls ? 443 : 80)) req+=":"+String(port);
  req+="\r\nUser-Agent: AlterMater/" FW_VERSION "\r\nAccept: application/json\r\nAccept-Encoding: identity\r\nConnection: keep-alive\r\n";
  String key=trustedDeviceKey(url);
  if(key.length()) req+="X-TFX-Device-Key: "+key+"\r\n";
  req+="\r\n";
  result.request=req.length();
  syncPhase="write";
  if(ka.c->print(req)!=req.length()) {result.io="write"; kaClose(); return false;}

  sync_http::Response response;
  const uint32_t start=millis();
  sync_http::Budget budget{start,start,firstByteMs};
  char data[768];
  syncPhase="read";
  while(!response.done()) {
    if(budget.expired(millis())) {response.fail("timeout"); break;}
    int available=ka.c->available();
    if(available>0) {
      int n=ka.c->read(reinterpret_cast<uint8_t*>(data),min(available,int(sizeof data)));
      if(n<0) {response.fail("read"); break;}
      if(n>0) {
        budget.advanced(millis());
        if(!response.feed(data,n,[&](const char *p,size_t count){
          memcpy(out+response.bytes,p,count);
          return true;
        })) break;
        continue;
      }
    }
    if(!ka.c->connected()) {response.eof(); break;}
    delay(3);
  }
  result.status=response.code; result.expected=response.length; result.bytes=response.bytes;
  bool ok=response.done() && response.code==200;
  result.io=!response.done() ? response.error : ok ? "ok" : "http";
  if(!ok || response.close) kaClose();
  return ok;
}

inline String syncUrl(const char *endpoint) {
  AppGuard lk;
  return cfg.backend + endpoint + "?mac=" + WiFi.macAddress() +
         weather_playback::report() + "&page_layout=1&cap=ack1&speech=1&voice16=1&reminders=1&pairing=1" +
          (setupPairingCode.length() ? "&offline_pairing=1" : "") + "&focus_state=" + local_reminders::stateName() +
         "&focus_remain=" + String(local_reminders::focus.left(millis())) +
         "&focus_due=" + String((long)local_reminders::focus.saved.due) + "&speech_result=" + app.speechResult + "&speech_id=" + app.speechId +
         "&speech_sha=" + app.speechSha + "&ack=" + g_ack + "&fw=" FW_VERSION "&rev=" + String(app.rev) +
         "&page=" + app.page + "&heap=" + String(ESP.getFreeHeap()) +
         "&rc=" + String(app.renderCount) + "&rp=" + app.renderPage +
         "&rd=" + String(app.renderMs) + "&sd=" + String(app.syncMs) +
         "&ra=" + String(millis() - app.lastRenderMs) + "&rssi=" + String(WiFi.RSSI());
}

inline bool syncOnce() {
  static char *body=nullptr;
  if(!body) body=static_cast<char*>(SyncAllocator().allocate(sync_http::maxBody));
  if(!body) {
    AppGuard lk; lastSync=SyncResult{}; lastSync.io="memory"; lastError=lastSync; ++syncFailures;
    return false;
  }
  uint32_t t0=millis();
  SyncResult result;
#if USE_LONG_POLL
  String url=syncUrl("/device/wait")+"&t=25";
  bool received=kaGet(url,body,result,35000);
#else
  bool received=kaGet(syncUrl("/device/sync"),body,result,12000);
#endif
  syncPhase="apply";
  AppGuard lk;
  bool changed=false;
  bool applied=received && applySyncBody(body,changed,result);
  result.ms=millis()-t0;
  lastSync=result;
  syncPhase="idle";
  if(!applied) {lastError=result; ++syncFailures; return false;}
  ++syncPasses;
  if(changed) lastFull=result;
  g_needRender |= changed || !app.online;
  app.online = true;
  app.lastOkMs = millis();
  app.syncMs = millis() - t0;
  return true;
}

inline bool serviceUpgrade();
inline void finishUpgradeReport();
inline bool postDeviceEvent(const String &type,const String &page,const char *id,const char *target,
                            int code,int percent,bool fromUpdater=false);
inline void netTask(void *) {
  ota_health::workerStarted();
  while (ota_health::pending()) delay(20);
  unsigned long failedAt = 0, backoff = 0;
  bool syncInterrupted = false, hadLink = false;
  uint32_t networkGeneration = stationNetworkGeneration.load();
  uint32_t lastStallReport=0;
  device_policy::BootReport boot;
  for (;;) {
    if (g_portalActive) {
      kaClose();
      stationRecovery = {};
      stationRecovery.lastAttempt = millis();
      hadLink = false;
      delay(100);
      continue;
    }
    bool connected = maintainStation();
    uint32_t currentGeneration = stationNetworkGeneration.load();
    bool linkChanged = currentGeneration != networkGeneration || connected != hadLink;
    networkGeneration = currentGeneration;
    if (linkChanged) {
      kaClose();
      if (connected) startNetworkClock();
    }
    hadLink = connected;
    if (serviceUpgrade()) continue;
    if(connected) finishUpgradeReport();
    if (connected && syncOnce()) {
      if(serviceUpgrade()) continue;
      boot.afterSync(millis(),[](){
        String page;
        { AppGuard lk; page=app.page; }
        kaClose();
        return postDeviceEvent("boot",page,nullptr,nullptr,0,-1,true);
      });
      if (syncInterrupted) {
        uint32_t now=millis(), stalled=now-failedAt;
        syncInterrupted=false;
        if(stalled>5000 && (!lastStallReport || now-lastStallReport>=60000)) {
          lastStallReport=now;
          String page;
          { AppGuard lk; page=app.page; }
          kaClose();
          postDeviceEvent("net_stall_"+String(stalled/1000),page,nullptr,nullptr,0,-1,true);
        }
      }
      backoff = 0;
      if (syncMarket()) { AppGuard lk; g_needRender = true; }
    } else {
      AppGuard lk;
      uint32_t now = millis();
      if (!syncInterrupted) {
        failedAt = now;
        syncInterrupted = true;
      }
      if (device_policy::syncOffline(now, failedAt)) {
        g_needRender |= app.online;
        app.online = false;
        app.marketClockActive = false;
      }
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
  return r.size > 0;
}

inline int verifyManifest(const FirmwareRelease &r) {
  WiFiClientSecure &client=tlsClientLong();
  for(int attempt=0;attempt<3;++attempt) {
    client.stop();
    HTTPClient http;
    http.setTimeout(8000);
    http.setConnectTimeout(6000);
    if (!http.begin(client, OTA_ORIGIN "/firmware/manifest.json")) continue;
    int status=http.GET();
    int size=http.getSize();
    StaticJsonDocument<1024> manifest;
    if(status==200 && size>0 && size<=4096) {
      if(!deserializeJson(manifest,http.getStream())) {
        bool valid=device_policy::releaseManifest(manifest.as<JsonObjectConst>(),r.version.c_str(),
             r.size,r.digest.c_str(),r.url.c_str()+strlen(OTA_ORIGIN));
        http.end();client.stop();
        return valid ? device_ota::Ok : device_ota::Invalid;
      }
    }
    http.end();client.stop();
    if(status>=400 && status<500 && status!=408 && status!=429) return device_ota::Invalid;
    if(attempt<2) delay(500);
  }
  return device_ota::Transfer;
}

inline int otaRun(const FirmwareRelease &r,const String &id,const String &page) {
  const int manifest=verifyManifest(r);
  if(manifest) return manifest;
  const esp_partition_t *running=esp_ota_get_running_partition();
  const esp_partition_t *next=esp_ota_get_next_update_partition(nullptr);
  if(!running || !next || running->address==next->address || r.size>next->size ||
     !ota_health::hasFallbackForUpdate() || !Update.begin(r.size))
    return device_ota::Partition;
  device_ota::TransferWindow transfer(millis());
  int reported=0;
  mbedtls_sha256_context hash;
  mbedtls_sha256_init(&hash);
  int rc=mbedtls_sha256_starts_ret(&hash,0) ? device_ota::Write : device_ota::Ok;
  uint8_t buf[1024];
  WiFiClientSecure &client=tlsClientLong(); // exclusively used by the network task
  HTTPClient http;
  http.setReuse(true);
  http.setFollowRedirects(HTTPC_DISABLE_FOLLOW_REDIRECTS);
  http.setConnectTimeout(6000);
  http.setTimeout(10000);
  const char *headers[]={"Content-Range"};
  http.collectHeaders(headers,1);
  uint32_t networkGeneration = stationNetworkGeneration.load();
  while(transfer.offset<r.size && !rc) {
    if(transfer.expired(millis())) {rc=device_ota::Transfer;break;}
    bool connected = maintainStation();
    uint32_t currentGeneration = stationNetworkGeneration.load();
    if (currentGeneration != networkGeneration) {
      client.stop();
      networkGeneration = currentGeneration;
    }
    if (!connected) {delay(200);continue;}
    size_t begin=transfer.offset,end=transfer.end(r.size);
    String range=String(begin)+"-"+String(end);
    bool opened=http.begin(client,r.url+"?r="+range);
    if(opened && http.GET()==206 && http.header("Content-Range")=="bytes "+range+"/"+String(r.size) &&
       http.getSize()==(int)(end-begin+1)) {
      auto stream=http.getStreamPtr();
      uint32_t lastByte=millis();
      while(transfer.offset<=end && !transfer.expired(millis()) && millis()-lastByte<12000) {
        int available=stream->available();
        if(available<=0) { if(!stream->connected()) break; delay(2); continue; }
        int n=stream->read(buf,min((size_t)available,min(sizeof buf,end-transfer.offset+1)));
        if(n<=0) break;
        if(mbedtls_sha256_update_ret(&hash,buf,n) || Update.write(buf,n)!=(size_t)n) {
          rc=device_ota::Write;break;
        }
        lastByte=millis();
        transfer.wrote(n,lastByte);
        g_otaPercent=transfer.offset*100/r.size;
      }
    }
    bool full=transfer.offset>end;
    transfer.complete(full,transfer.offset>begin);
    if(!full) client.stop(); // unread bytes must never be read as the next response
    http.end();
    int checkpoint=g_otaPercent.load()/25*25;
    if(!rc && checkpoint>reported && checkpoint<100) {
      reported=checkpoint;
      postDeviceEvent("ota_progress",page,id.c_str(),r.version.c_str(),0,checkpoint,true);
    }
    if(!full && !rc) delay(transfer.backoff());
  }
  client.stop();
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

inline bool postDeviceEvent(const String &type,const String &page,const char *id,const char *target,
                            int code,int percent,bool fromUpdater) {
  if (g_portalActive || ota_health::pending() || WiFi.status() != WL_CONNECTED) return false;
  HTTPClient http;
  http.setConnectTimeout(4000);
  http.setTimeout(4000);
  WiFiClient plain;
  WiFiClientSecure &secure=fromUpdater ? tlsClientLong() : tlsClientEvent();
  secure.stop();
  String url,face;
  int rev;
  { AppGuard lk; url=cfg.backend+"/device/event";rev=app.rev;face=app.face; }
  WiFiClient &client = url.startsWith("https://") ? static_cast<WiFiClient &>(secure) : plain;
  if (!http.begin(client, url)) return false;
  deviceHttpHeaders(http,url);
  http.addHeader("Content-Type", "application/json");
  StaticJsonDocument<512> event;
  event["mac"] = WiFi.macAddress();
  event["type"] = type;
  event["page"] = page;
  event["fw"] = FW_VERSION;
  if (type == "ota_ok") event["boot_validated"] = ota_health::validated();
  event["rev"] = rev;
  if(type=="boot") event["reset_reason"]=static_cast<int>(esp_reset_reason());
  if(id) {
    event["cmd_id"]=id;
    event["target_version"]=target;
    const esp_partition_t *running=esp_ota_get_running_partition();
    if(running) event["partition"]=running->label;
    event["code"]=code;
    if(percent>=0) event["progress"]=percent;
  }
  if (type == "face_change") event["face"] = face;
  String body;
  serializeJson(event, body);
  int status = http.POST(body);
  http.end();
  secure.stop();
  return status >= 200 && status < 300;
}

inline bool serviceUpgrade() {
  String spec,id,page;
  {
    AppGuard lk;
    if(g_portalActive || !g_otaSpec.length()) return false;
    spec=g_otaSpec.substring(4);id=g_busyId;page=app.page;
    g_otaPercent=0;
    g_updating=true;
    g_needRender=true;
  }
  // Release the sync connection before using this task's TLS client for firmware.
  kaClose();tlsClientLong().stop();
  FirmwareRelease release;
  bool valid=parseRelease(spec,release);
  unsigned parts[3];
  String target=device_policy::version(release.version.c_str(),parts)?release.version:String("");
  String receipt=target+"#"+id;
  int rc=device_ota::Invalid;
  if(!saveCommandValue("otaBoot",receipt+"#9")) rc=device_ota::Activate;
  else if(valid) {
    postDeviceEvent("ota_start",page,id.c_str(),target.c_str(),0,0,true);
    rc=otaRun(release,id,page);
  }
  if(!rc) {ESP.restart();return true;}
  String failure=receipt+"#"+String(rc);
  saveCommandValue("otaBoot",failure);
  {
    AppGuard lk;
    g_bootUpgrade=failure;
    app.agent="error";app.title="Update failed";app.detail="code "+String(rc);
    g_otaSpec="";g_busyId="";
    g_updating=false;
    g_needRender=true;
  }
  return true;
}

inline bool postEvent(const String &type,const String &page) {
  return postDeviceEvent(type,page,nullptr,nullptr,0,-1);
}

inline void finishUpgradeReport() {
  if(!g_bootUpgrade.length()) return;
  static uint32_t lastTry=0;
  if(lastTry && millis()-lastTry<10000) return;
  lastTry=millis();
  auto erase=[]() {
    Preferences nvs;
    return nvs.begin("tfx1",false) && (!nvs.isKey("otaBoot") || nvs.remove("otaBoot"));
  };
  device_ota::Receipt result;
  if(!device_ota::read(g_bootUpgrade.c_str(),FW_VERSION,result)) {
    // Old firmware could leave a version-only marker after it acknowledged
    // the command. It no longer contains a reliable command identity.
    if(erase()) {AppGuard lk; g_bootUpgrade="";}
    return;
  }
  if(result.code==device_ota::Ok) {
    const esp_partition_t *running=esp_ota_get_running_partition();
    const esp_partition_t *selected=esp_ota_get_boot_partition();
    if(!running || !selected || running->address!=selected->address)
      result.code=device_ota::Interrupted;
  }
  if(device_ota::finish(result,[](const device_ota::Receipt &r){
    String type=r.code ? String("ota_fail_")+r.code : String("ota_ok");
    String page;
    { AppGuard lk; page=app.page; }
    kaClose();
    return postDeviceEvent(type,page,r.id,r.version,r.code,r.code?-1:100,true);
  },[](const char *id){AppGuard lk; return g_ack==id || persistAck(id);},erase)) {
    AppGuard lk; g_bootUpgrade="";
  }
}

inline time_t localEpoch() { return time(nullptr) + app.tzOffset; }
