/*
 * TF-X1 自写固件 v0.1
 * 硬件：ESP32-S3 + ST7789 1.54" 240x240 + 电容触摸键 + ES8311 音频
 * 数据：本机/局域网后台（见 docs/protocol-v1.md），可整体替换
 *
 * 交互：轻触切换页面 / 长按 3 秒进配网 / 串口命令调试
 */

#include <TFT_eSPI.h>

TFT_eSPI tft = TFT_eSPI();

#include "config.h"
#include "net.h"
#include "lan_discovery.h"
#include "ui.h"
#include "audio.h"

// ---------------- 触摸 ----------------
static long touchBase = 0;
static bool touchDown = false;
static unsigned long downAt = 0;
static unsigned long lastTapAt = 0;
static bool awaitingSecond = false;
static unsigned long lastTouchSample = 0;

void calibrateTouch() {
  long sum = 0;
  for (int i = 0; i < 32; i++) {
    sum += touchRead(PIN_TOUCH);
    delay(6);
  }
  touchBase = sum / 32;
  Serial.printf("触摸基线: %ld  阈值: %ld\n", touchBase, (long)max(120L, (long)(touchBase * 0.02f)));
}

inline long touchThreshold() { return max(120L, (long)(touchBase * 0.02f)); }

bool touchPressed() {
  long v = touchRead(PIN_TOUCH);
  long d = v - touchBase;
  if (d < 0) d = -d;
  return d > touchThreshold();
}

// ---------------- 背光 ----------------
void applyBrightness(int percent) {
  time_t now = time(nullptr);
  int hour = now > 1600000000 ? ((now + app.tzOffset) / 3600) % 24 : -1;
  percent = g_portalActive ? max(70, constrain(percent, 0, 100)) :
                             device_policy::brightness(constrain(percent, 0, 100), app.nightMode, hour);
  static int previous = -1;
  if (previous == percent) return;
  previous = percent;
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  static bool inited = false;
  if (!inited) {
    ledcAttach(PIN_LCD_BL, 5000, 8);
    inited = true;
  }
  ledcWrite(PIN_LCD_BL, percent * 255 / 100);
#else
  static bool inited = false;
  if (!inited) {
    ledcSetup(0, 5000, 8);
    ledcAttachPin(PIN_LCD_BL, 0);
    inited = true;
  }
  ledcWrite(0, percent * 255 / 100);
#endif
}

// ---------------- 翻页 / 换表盘 ----------------
static const char* FACES[] = {"flip", "analog", "rings", "minimal", "modular", "pixel"};
static const int FACE_COUNT = 6;

void nextPage() {
  if (!navigation.advance()) return;
  app.page=navigation.name();
  render();
  postEvent("page_change", app.page);
}

void nextFace() {
  if (!selectPage("clock")) return;
  int cur = 0;
  for (int i = 0; i < FACE_COUNT; i++) if (app.face == FACES[i]) cur = i;
  app.face = FACES[(cur + 1) % FACE_COUNT];
  render();
  postEvent("face_change", app.page);
  Serial.printf("表盘: %s\n", app.face.c_str());
}

// ---------------- 串口命令 ----------------
void handleSerial(bool booting) {
  static String buf;
  static String pending[8];
  static size_t count = 0;
  if (!booting) {
    for (size_t i = 0; i < count; ++i) {
      handleCommand(pending[i]);
      pending[i] = "";
    }
    count = 0;
  }
  for (unsigned remaining = 256; remaining && Serial.available() > 0; --remaining) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      buf.trim();
      if (!buf.length()) continue;
      bool probe = buf.equalsIgnoreCase("PING") || buf.equalsIgnoreCase("USB:STATUS") ||
                   buf.equalsIgnoreCase("NET:STATUS") || buf.equalsIgnoreCase("DISPLAY:STATUS") ||
                   buf == "PROVISION:ID";
      if (!booting || probe) handleCommand(buf);
      else if (count < sizeof pending / sizeof pending[0]) pending[count++] = buf;
      else Serial.println("USB:BUSY booting");
      buf = "";
    } else if (buf.length() < 120) {
      buf += c;
    }
  }
}

void serviceBootUsb() { handleSerial(true); }

void handleCommand(String cmd) {
  cmd.trim();
  if(!strncasecmp(cmd.c_str(),"PROVISION",9)) {
    AppGuard lk;
    if(cmd=="PROVISION:ID") {
      uint8_t mac[6];
      if(esp_read_mac(mac,ESP_MAC_WIFI_STA)==ESP_OK)
        Serial.printf("PROVISION:ID=%02X:%02X:%02X:%02X:%02X:%02X\n",mac[0],mac[1],mac[2],mac[3],mac[4],mac[5]);
      else Serial.println("PROVISION:ERROR");
      return;
    }
    Preferences cred;
    const char *answer=cmd.startsWith("PROVISION:KEY=") ?
      device_credential::provision(cred,cmd.c_str()+14,deviceKey) : "PROVISION:INVALID";
    updateSetupPairingCode();
    Serial.println(answer);
    return;
  }
  String raw = cmd;        // 反序列化/串口原始大小写，URL 必须保留
  cmd.toUpperCase();

  if (cmd == "NET:STATUS") { printNetworkStatus(); return; }
  if (cmd == "PING") { Serial.println("PONG:TFX1"); return; }
  if (cmd == "OTA:STATUS") { ota_health::printStatus(); return; }
  if (cmd == "USB:STATUS") {
    uint8_t mac[6];
    if (esp_read_mac(mac, ESP_MAC_WIFI_STA) != ESP_OK) {
      Serial.println("USB:ERROR=MAC");
      return;
    }
    AppGuard guard;
    const char *pairing = !deviceKey[0] ? "needs-enrollment" :
                          !setupPairingCode.length() ? "unavailable" : "ready";
    Serial.printf("USB:VERSION=%s MAC=%02X:%02X:%02X:%02X:%02X:%02X PAIRING=%s\n",
                  FW_VERSION, mac[0], mac[1], mac[2], mac[3], mac[4], mac[5], pairing);
    return;
  }
  if (cmd == "DISPLAY:STATUS") {
    AppGuard guard;
    Serial.printf("DISPLAY:VERSION=%s NAME=%s HOOK=%d STATE=%s\n", FW_VERSION,
                  app.deviceName.c_str(), int(app.agentHook), app.agent.c_str());
    return;
  }
  if (cmd == "STATUS") {
    Serial.printf("STATUS:%s,REV:%d,PAGE:%s,FACE:%s,TOUCH:%ld,BASE:%ld,IP:%s,BACKEND:%s\n",
                  app.agent.c_str(), app.rev, app.page.c_str(), app.face.c_str(),
                  (long)touchRead(PIN_TOUCH), touchBase,
                  WiFi.localIP().toString().c_str(), cfg.backend.c_str());
    return;
  }
  if (cmd == "WIFISETUP:INFO") {
    if (!g_portalActive) { Serial.println("WIFISETUP:INACTIVE"); return; }
    Serial.printf("WIFISETUP:INFO SSID=%s AP_PASS=%s URL=http://%s/ PHASE=%s\n",
                  g_apSsid.c_str(), g_apPassword.c_str(), WiFi.softAPIP().toString().c_str(), setupPhaseName());
    return;
  }
  if(g_updating) { Serial.println("OTA:BUSY"); return; }
  if (cmd == "WIFISETUP" || cmd == "PORTAL") {
    if (g_updating || g_otaSpec.length() || g_reboot) { Serial.println("WIFISETUP:BUSY"); return; }
    startPortal();
    if (g_portalActive) {
      g_retrySavedWiFi = false;
      applyBrightness(app.brightness);
      drawWifiSetup();
    }
    Serial.println(g_portalActive ? "WIFISETUP:READY (see screen)" : "WIFISETUP:FAILED");
    return;
  }
  if (g_portalActive) {
    Serial.println("WIFISETUP:BUSY");
    return;
  }
  if (cmd.startsWith("PAGE:")) {
    String requested=cmd.substring(5);
    requested.toLowerCase();
    if (selectPage(requested.c_str())) render();
    else Serial.println("PAGE:UNAVAILABLE");
    return;
  }
  if (cmd.startsWith("BRIGHTNESS:")) {
    app.brightness = constrain(cmd.substring(11).toInt(), 0, 100);
    applyBrightness(app.brightness);
    saveConfig();
    render();
    return;
  }
  if (cmd.startsWith("CFG:BACKEND=")) {
    cfg.backend = raw.substring(12);   // 用原始大小写，否则 /api/v1 会变成 /API/V1 而 404
    saveConfig();
    Serial.println("后台地址已保存，重启生效");
    delay(300);
    ESP.restart();
    return;
  }
  if (cmd == "REBOOT") { ESP.restart(); return; }
  // ---------- 音频（重构后只留这几条，其余归 selftest 里） ----------
  bool diagnostic = cmd == "AUDTEST" || cmd == "ADSCAN" || cmd.startsWith("HOLD") ||
                    cmd == "AUDDBG" || cmd == "TONE" || cmd.startsWith("PA:") ||
                    cmd.startsWith("REGW:") || cmd == "I2CSCAN";
  struct DiagnosticLock {
    bool held;
    ~DiagnosticLock() { if (held) xSemaphoreGive(audioHardware); }
  } lock{diagnostic && audioHardware && xSemaphoreTake(audioHardware, 0) == pdTRUE};
  if (diagnostic && (!lock.held || aud::g_holdActive)) {
    Serial.println("Audio diagnostic busy");
    return;
  }
  if (cmd == "AUDTEST") { audioSelfTest(); return; }
  if (cmd == "ADSCAN") { if (audioBegin()) aud::powerScan(); return; }
  if (cmd.startsWith("HOLD")) {      // HOLD 或 HOLD:300 秒 —— 持续 700Hz
    if (!audioBegin()) { Serial.printf("HOLD 失败: %s\n", audioError); return; }
    int secs = 120;
    if (cmd.indexOf(':') > 0) secs = cmd.substring(cmd.indexOf(':') + 1).toInt();
    if (secs <= 0) secs = 120;
    aud::holdStart(secs, 700.0f);
    Serial.printf("HOLD: 700Hz 持续 %ds，可量 CN1 / 拍照\n", secs);
    return;
  }
  if (cmd == "STOP") { aud::holdStop(); Serial.println("STOP"); return; }
  if (cmd == "AUDDBG") {
    audioBegin();
    Serial.printf("AUDDBG: ready=%d err=%s\n", audioReady ? 1 : 0, audioError);
    es8311::dump(Serial);
    return;
  }
  if (cmd == "CHIME" || cmd.startsWith("CHIME:")) {
    String id = cmd == "CHIME" ? app.chimePreset : cmd.substring(6);
    id.toLowerCase();
    if (!queueAudio(app.voiceMode ? AudioKind::Preview : AudioKind::Tone, 3, app.chimeVol, id)) Serial.println("CHIME queue unavailable");
    return;
  }
  if (cmd == "TONE") {                 // 2 秒 700Hz，方便人耳/万用表
    if (!audioBegin()) { Serial.printf("TONE 失败: %s\n", audioError); return; }
    es8311::volume(100);
    digitalWrite(PIN_PA_EN, HIGH);
    bool ok = aud::tone(700.0f, 2000, 0.95f);
    digitalWrite(PIN_PA_EN, LOW);
    Serial.println(ok ? "TONE: done" : "TONE: PCM write failed");
    return;
  }
  if (cmd.startsWith("PA:")) {         // PA:1 / PA:0 手动开关功放
    audioBegin();
    pinMode(PIN_PA_EN, OUTPUT);
    digitalWrite(PIN_PA_EN, cmd.substring(3) == "1" ? HIGH : LOW);
    Serial.printf("PA=%d\n", digitalRead(PIN_PA_EN));
    return;
  }
  if (cmd.startsWith("REGW:")) {       // REGW:0D,FA 直接写寄存器
    audioBegin();
    int comma = cmd.indexOf(',');
    if (comma > 0) {
      uint8_t reg = (uint8_t)strtol(cmd.substring(5, comma).c_str(), nullptr, 16);
      uint8_t val = (uint8_t)strtol(cmd.substring(comma + 1).c_str(), nullptr, 16);
      es8311::write(reg, val);
      Serial.printf("reg%02X=0x%02X (读回 %02X)\n", reg, val, es8311::read(reg));
    }
    return;
  }
  if (cmd == "I2CSCAN") {
    Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
    int found = 0;
    for (uint8_t a = 0x08; a < 0x78; a++) {
      Wire.beginTransmission(a);
      if (Wire.endTransmission() == 0) { Serial.printf("[i2c] 0x%02X\n", a); found++; }
    }
    Serial.printf("[i2c] %d device(s)\n", found);
    return;
  }

  if (cmd == "IDLE" || cmd == "THINKING" || cmd == "WRITING" || cmd == "RUNNING" ||
      cmd == "DONE" || cmd == "ERROR" || cmd == "NEED_CONFIRM" || cmd == "OFF") {
    AppGuard guard;
    if (app.agentHook && app.online) return;
    app.agent = cmd;
    app.agent.toLowerCase();
    if (app.agent == "need_confirm") app.agent = "confirm";
    if (selectPage("agent")) render();
    Serial.printf("状态: %s\n", app.agent.c_str());
    return;
  }

  Serial.println("未知命令");
}

// ---------------- 主流程 ----------------
// ---------------- 软件看门狗 ----------------
// 主循环一旦卡在网络调用里（TLS/DNS 无界阻塞），这里能把它拉回来。
// 阈值放 45 秒：正常一次同步 2-3 秒，绝不会误触发。
volatile uint32_t g_beat = 0;

static void heartbeatTask(void *) {
  uint32_t last = 0;
  uint32_t lastAt = millis();
  for (;;) {
    vTaskDelay(pdMS_TO_TICKS(2000));
    if (g_beat != last) {
      last = g_beat;
      lastAt = millis();
    } else if (millis() - lastAt > 45000UL) {
      Serial.println("[wdt] 主循环卡死 >45s，重启");
      esp_restart();
    }
  }
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("TFX1_RELEASE=" FW_VERSION);

  bool heartbeatReady = xTaskCreatePinnedToCore(heartbeatTask, "hb", 3072, nullptr, 1, nullptr, 0) == pdPASS;
  ota_health::require(heartbeatReady, "heartbeat");

  // 状态互斥 + 常连接任务：长轮询阻塞在 core 0，渲染和触摸不受影响
  g_mutex = xSemaphoreCreateRecursiveMutex();
  ota_health::require(g_mutex != nullptr, "state_mutex");
  setupTLS();
  startAudioWorker();
  ota_health::require(audioQueue != nullptr, "audio_worker");

  pinMode(PIN_PA_EN, OUTPUT);
  digitalWrite(PIN_PA_EN, LOW);

  tft.init();
  tft.setRotation(0);
  tft.fillScreen(C_BG);

  uiBegin();
  ota_health::require(uiReady && tft.width() == 240 && tft.height() == 240, "display");

  loadConfig();
  local_reminders::restore();
  applyBrightness(app.brightness);
  Serial.printf("后台: %s\n", cfg.backend.c_str());

  drawWifiBoot();
  const unsigned long bootScreenSince = millis();
  bool ok = connectWiFi(serviceBootUsb);
  // Keep the local pairing code readable even when a saved network connects immediately.
  while (ok && setupPairingCode.length() && millis() - bootScreenSince < 3000) {
    serviceBootUsb();
    delay(25);
  }
  if (!ok) {
    // 连不上就给个配网入口，屏幕也能看
    app.agent = "error";
    app.title = LL("no_wifi", "No WiFi");
    app.detail = LL("long_press_hint", "Hold touch to configure");
    render();
    if (!hasOfflineHome() || cfg.ssid.isEmpty()) startPortal(true);
  }

  calibrateTouch();
  render();
  bool netReady = xTaskCreatePinnedToCore(netTask, "net", 16384, nullptr, 2, nullptr, 0) == pdPASS;
  ota_health::require(netReady, "net_worker");
}

void loop() {
  g_beat++;
  if(g_updating) delay(5);
  lan_discovery::tick(!g_portalActive && !g_updating);
  { AppGuard lk; local_reminders::tick(); savePageLayout(); }
  servePortalLoop();

  static bool showingPortal = false;
  static SetupPhase displayedPhase = SetupPhase::Ready;
  static String displayedSetupCode;
  static bool displayedPaired = false;
  static bool releaseSeen = false;
  static unsigned long cancelPressAt = 0;
  if (g_portalActive) {
    {
      AppGuard lk;
      if (!showingPortal || displayedPhase != setupPhase ||
          displayedSetupCode != setupPairingCode || displayedPaired != app.pairingBound) {
        if (!showingPortal) {
          releaseSeen = false;
          cancelPressAt = 0;
        }
        applyBrightness(app.brightness);
        drawWifiSetup();
        displayedPhase = setupPhase;
        displayedSetupCode = setupPairingCode;
        displayedPaired = app.pairingBound;
        showingPortal = true;
      }
    }
    if (!touchPressed()) { releaseSeen = true; cancelPressAt = 0; }
    else if (releaseSeen && setupPhase != SetupPhase::Joined && setupPhase != SetupPhase::Cancel) {
      if (!cancelPressAt) cancelPressAt = millis();
      if (millis() - cancelPressAt >= TOUCH_LONG_MS) {
        setupPhase = SetupPhase::Cancel;
        setupSince = millis();
        setupMessage = "Setup canceled. The display will return to its previous network.";
        releaseSeen = false;
      }
    }
    handleSerial(false);
    ota_health::afterFrame(showingPortal && uiReady);
    delay(5);
    return;
  }
  if (showingPortal) applyBrightness(app.brightness);
  showingPortal = false;
  {
    AppGuard lk;  // synchronization only applies complete snapshots between UI iterations
    handleSerial(false);
    if (g_portalActive) return;
    if (g_completedId.length() && persistAck(g_completedId)) {
      g_completedId = "";
      g_busyId = "";
    }
    if (g_reboot) ESP.restart();


    static device_policy::HourlyClock hourly;
    time_t utc = time(nullptr);
    if (app.pairingCode.length() && utc >= app.pairingExpires) {
      app.pairingCode = "";
      g_needRender = true;
    }
    if (hourly.due(utc, app.tzOffset, app.chimeOn)) {
      int64_t hour = (utc + app.tzOffset) / 3600;
      if (!local_reminders::allowed() || queueAudio(app.voiceMode ? AudioKind::Hour : AudioKind::Tone,
            hour % 24, app.chimeVol, app.chimePreset, "", "", speech::Format::Pcm8, nullptr, AudioUse::Routine))
        hourly.lastPlayed = hour;
    }

    applyBrightness(app.brightness);
    static int shownPercent=-1;
    if(g_updating && !app.alarmActive) {
      int percent=g_otaPercent.load();
      if(percent!=shownPercent) {
        drawOtaProgress(percent,shownPercent<0);
        shownPercent=percent;
      }
      return;
    }
    shownPercent=-1;
    static unsigned long lastClock = 0, selfTestAt = 0;
    static int lastTimer = -1;
    static bool lastMarketClock = false;
    if (app.wantSelfTest) {
      app.wantSelfTest = false;
      selfTestAt = millis();
      drawSelfTest();
      if (g_busyId.length()) g_completedId = g_busyId;
    }
    if (selfTestAt && millis() - selfTestAt >= 8000) { selfTestAt = 0; g_needRender = true; }
    int remaining = local_reminders::focus.saved.phase==reminders::Phase::Running ? local_reminders::focus.left(millis()) : currentTimer();
    bool alertFrame = !app.alarmActive && weather_playback::due(millis());
    bool marketClock = app.showMarketClock();
    if (!selfTestAt && (g_needRender || alertFrame || marketClock != lastMarketClock ||
                        ((app.page == "clock" || app.page == "calendar" || marketClock) && millis() - lastClock >= 1000) ||
                        (app.page == "timer" && lastTimer != remaining))) {
      g_needRender = false;
      lastTimer = remaining;
      lastClock = millis();
      lastMarketClock = marketClock;
      render();
    }

    // 触摸手势：单击翻页 / 双击换表盘 / 长按配网
    if (millis() - lastTouchSample > 12) {
      lastTouchSample = millis();
      long v = touchRead(PIN_TOUCH);
      long d = v - touchBase;
      if (d < 0) d = -d;
      bool now = d > touchThreshold();

      if (now && !touchDown) {
        touchDown = true;
        downAt = millis();
      } else if (now && touchDown && millis() - downAt >= TOUCH_LONG_MS) {
        awaitingSecond = false;
        touchDown = false;
        startPortal();
      } else if (!now && touchDown) {
        touchDown = false;
        unsigned long held = millis() - downAt;
        if (held >= TOUCH_LONG_MS) {
          awaitingSecond = false;
          Serial.println("长按 → 配网");
          startPortal();
        } else if (local_reminders::noticeKind!=reminders::Kind::None && held>=40) {
          awaitingSecond=false;
          local_reminders::dismiss();
        } else if (app.page=="timer" && held>=600) {
          awaitingSecond=false;
          local_reminders::touchFocus();
        } else if (held >= 40) {
          if (awaitingSecond && (millis() - lastTapAt) < 420) {
            awaitingSecond = false;
            nextFace();
          } else {
            awaitingSecond = true;
            lastTapAt = millis();
          }
        }
      } else if (!now && !touchDown) {
        touchBase += (v - touchBase) / 64;     // 基线慢速跟随，抵消温漂
      }

      if (!touchDown && awaitingSecond && millis() - lastTapAt >= 420) {
        awaitingSecond = false;
        nextPage();
      }
    }
  }
  if (ota_health::pending() && uiReady && app.renderCount > 0) {
    // The ST7789 has no readback wire. Check the framebuffer actually sent to
    // the panel for visible content, including very fine clock hands and text.
    static bool visibleFrame = false;
    if (!visibleFrame) {
      uint16_t background = spr.readPixel(0, 0);
      for (int y = 0; y < spr.height() && !visibleFrame; ++y)
        for (int x = 0; x < spr.width(); ++x)
          if (spr.readPixel(x, y) != background) { visibleFrame = true; break; }
      ota_health::require(visibleFrame, "empty_frame");
    }
    ota_health::afterFrame(visibleFrame);
  }
  delay(5);
}
