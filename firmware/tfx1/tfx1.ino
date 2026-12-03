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
  percent = constrain(percent, 0, 100);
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
static const char* PAGES[] = {"agent", "clock", "calendar", "weather", "market", "todo", "timer"};
static const int PAGE_COUNT = 7;
static const char* FACES[] = {"flip", "analog", "rings", "minimal", "modular", "pixel"};
static const int FACE_COUNT = 6;

void nextPage() {
  int cur = 0;
  for (int i = 0; i < PAGE_COUNT; i++) if (app.page == PAGES[i]) cur = i;
  app.page = PAGES[(cur + 1) % PAGE_COUNT];
  render();
  postEvent("page_change", app.page);
}

void nextFace() {
  int cur = 0;
  for (int i = 0; i < FACE_COUNT; i++) if (app.face == FACES[i]) cur = i;
  app.face = FACES[(cur + 1) % FACE_COUNT];
  app.page = "clock";
  render();
  postEvent("face_change", app.page);
  Serial.printf("表盘: %s\n", app.face.c_str());
}

// ---------------- 串口命令 ----------------
void handleSerial() {
  static String buf;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      if (buf.length()) { handleCommand(buf); buf = ""; }
    } else if (buf.length() < 120) {
      buf += c;
    }
  }
}

void handleCommand(String cmd) {
  cmd.trim();
  String raw = cmd;        // 反序列化/串口原始大小写，URL 必须保留
  cmd.toUpperCase();

  if (cmd == "PING") { Serial.println("PONG:TFX1"); return; }
  if (cmd == "STATUS") {
    Serial.printf("STATUS:%s,REV:%d,PAGE:%s,FACE:%s,TOUCH:%ld,BASE:%ld,IP:%s,BACKEND:%s\n",
                  app.agent.c_str(), app.rev, app.page.c_str(), app.face.c_str(),
                  (long)touchRead(PIN_TOUCH), touchBase,
                  WiFi.localIP().toString().c_str(), cfg.backend.c_str());
    return;
  }
  if (cmd.startsWith("PAGE:")) {
    app.page = cmd.substring(5);
    app.page.toLowerCase();
    render();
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
  if (cmd == "CHIME") { audioBegin(); chimePlayPreset(3, app.chimePreset); return; }
  if (cmd.startsWith("CHIME:")) {          // 试听：CHIME:westminster / bigben / school / digital / marimba
    audioBegin();
    chimePlayPreset(3, cmd.substring(6));
    return;
  }
  if (cmd == "I2CSCAN") { audioScan(); return; }
  if (cmd == "MICTEST") { audioBegin(); micTest(4000); return; }
  if (cmd == "MUTE:0" || cmd == "MUTE:1") {
    audioBegin();
    es8311Mute(cmd == "MUTE:1");
    Serial.printf("MUTE %s, reg31=0x%02X\n", cmd.c_str() + 5, esRead(0x31));
    return;
  }
  if (cmd == "LOOPBACK") {
    audioBegin();
    Serial.printf("LOOPBACK: 一致率 %d%%\n", loopbackTest());
    return;
  }
  if (cmd == "ACOUSTIC") { audioBegin(); acousticTest(); return; }
  if (cmd == "ACOUSTIC2") { audioBegin(); acousticToggle(); return; }
  if (cmd == "PROBE") { audioBegin(); toneProbe(); return; }
  if (cmd == "VOLSWEEP") { audioBegin(); volumeSweep(); return; }
  if (cmd.startsWith("CLKCFG:")) {   // CLKCFG:pre_multi_hex,dac_osr_hex
    if (!audioReady) audioBegin();
    int comma = cmd.indexOf(',');
    if (comma > 0) {
      uint8_t a = (uint8_t)strtol(cmd.substring(7, comma).c_str(), nullptr, 16);
      uint8_t b = (uint8_t)strtol(cmd.substring(comma + 1).c_str(), nullptr, 16);
      esWrite(0x02, a);
      esWrite(0x04, b);
      Serial.printf("CLKCFG: reg02=0x%02X reg04=0x%02X (读回 %02X %02X)\n",
                    a, b, esRead(0x02), esRead(0x04));
    }
    return;
  }
  if (cmd.startsWith("REG0D:")) {   // 运行期改模拟上电寄存器，便于对比
    if (!audioReady) audioBegin();
    uint8_t v = (uint8_t)strtol(cmd.substring(6).c_str(), nullptr, 16);
    esWrite(0x0D, v);
    Serial.printf("REG0D=0x%02X (读回 %02X)\n", v, esRead(0x0D));
    return;
  }
  if (cmd == "TONE") {
    // 连续 3 秒 1kHz，方便人耳确认
    audioBegin();
    es8311Volume(95);
    digitalWrite(PIN_PA_EN, HIGH);
    Serial.println("TONE: 3s 1kHz");
    for (int i = 0; i < 3; i++) playNote(1000.0f, 1000, 0.55f, 0.2f);
    digitalWrite(PIN_PA_EN, LOW);
    Serial.println("TONE: done");
    return;
  }
  if (cmd == "LOOPTEST") {
    audioBegin();
    int base = micTest(1500);
    int a = loopTest(1000.0f, 1200, 1, true);    // PA 高，放音
    int b = loopTest(1000.0f, 1200, 0, true);    // PA 低，放音
    Serial.printf("LOOPTEST: 静音底噪 rms=%d | PA高 rms=%d | PA低 rms=%d\n", base, a, b);
    return;
  }
  if (cmd.startsWith("PINS:")) {
    int a[5] = {0}, idx = 0;
    String rest = cmd.substring(5);
    while (rest.length() && idx < 5) {
      int comma = rest.indexOf(',');
      String t = comma < 0 ? rest : rest.substring(0, comma);
      a[idx++] = t.toInt();
      rest = comma < 0 ? "" : rest.substring(comma + 1);
    }
    if (idx < 5) { Serial.println("PINS: 需要 5 个数字 mck,bck,ws,dout,din"); return; }
    audioReady = false;
    bool ok = i2sReconfig(a[0], a[1], a[2], a[3], a[4]);
    audioReady = ok;
    Serial.printf("PINS: %d,%d,%d,%d,%d -> %s\n", a[0], a[1], a[2], a[3], a[4], ok ? "ok" : "fail");
    if (ok) { es8311Init(); micTest(2000); }
    return;
  }
  if (cmd == "REGS") {
    audioBegin();
    for (uint8_t r = 0x00; r <= 0x45; r += 8) {
      Serial.printf("REGS %02X:", r);
      for (uint8_t k = 0; k < 8 && r + k <= 0x45; k++) Serial.printf(" %02X", esRead(r + k));
      Serial.println();
    }
    return;
  }
  if (cmd == "PATEST") {
    // 功放使能有的板子是高有效，有的是低有效。两段各 0.6 秒，听哪段有声。
    audioBegin();
    es8311Volume(90);
    Serial.println("PATEST: A) PA=HIGH");
    digitalWrite(PIN_PA_EN, HIGH);
    playNote(880.0f, 700, 0.6f, 1.2f);
    digitalWrite(PIN_PA_EN, LOW);
    delay(700);
    Serial.println("PATEST: B) PA=LOW");
    digitalWrite(PIN_PA_EN, LOW);
    playNote(880.0f, 700, 0.6f, 1.2f);
    Serial.println("PATEST: done");
    return;
  }
  if (cmd == "I2STEST") {
    bool ok = audioI2sOnly();
    Serial.printf("I2STEST: i2s=%d mck=%d bck=%d ws=%d dout=%d\n",
                  ok, PIN_I2S_MCK, PIN_I2S_BCK, PIN_I2S_WS, PIN_I2S_DI);
    if (ok) {
      digitalWrite(PIN_PA_EN, HIGH);
      int16_t buf[128];
      for (int k = 0; k < 128; k++) buf[k] = (int16_t)(sinf(2 * PI * 1000 * k / 16000.0f) * 12000);
      size_t w = 0;
      for (int r = 0; r < 20; r++) i2s_write(I2S_NUM_0, buf, sizeof(buf), &w, 1000);
      digitalWrite(PIN_PA_EN, LOW);
      Serial.println("I2STEST: tone sent");
    }
    return;
  }
  if (cmd == "AUDB?") {
    audioBegin();       // 之前没初始化就读书寄存器，读到的 0xFF 是"总线还没开"，不是 codec 不在
    Serial.printf("AUDB: ready=%d stage=%d reg00=0x%02X reg01=0x%02X reg31=0x%02X reg32=0x%02X\n",
                  audioReady ? 1 : 0, g_audioStage,
                  esRead(0x00), esRead(0x01), esRead(0x31), esRead(0x32));
    return;
  }

  if (cmd == "IDLE" || cmd == "THINKING" || cmd == "WRITING" || cmd == "RUNNING" ||
      cmd == "DONE" || cmd == "ERROR" || cmd == "NEED_CONFIRM" || cmd == "OFF") {
    app.agent = cmd;
    app.agent.toLowerCase();
    if (app.agent == "need_confirm") app.agent = "confirm";
    app.page = "agent";
    render();
    Serial.printf("状态: %s\n", app.agent.c_str());
    return;
  }

  if (cmd == "PORTAL") { startPortal(); return; }

  Serial.println("未知命令: " + cmd);
}

// ---------------- 主流程 ----------------
// ---------------- 软件看门狗 ----------------
// 主循环一旦卡在网络调用里（TLS/DNS 无界阻塞），这里能把它拉回来。
// 阈值放 100 秒：正常一次同步 2-3 秒，绝不会误触发。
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
      Serial.flush();
      esp_restart();
    }

    // 另一条保险：循环活着但网络死了（WiFi 掉了/切不回来）。
    // 没有这条，设备会一直"在线但不工作"，只能等人去拔电。
    // lastOkMs==0 表示开机后就没成功同步过，同样要救（之前这个洞会一直挂着）
    if ((app.lastOkMs ? (millis() - app.lastOkMs > 180000UL) : (millis() > 180000UL))) {
      Serial.println("[wdt] 网络中断 >3min，重启");
      Serial.flush();
      esp_restart();
    }
  }
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("\n=== TF-X1 自写固件 " FW_VERSION " ===");

  xTaskCreatePinnedToCore(heartbeatTask, "hb", 3072, nullptr, 1, nullptr, 0);

  // 状态互斥 + 常连接任务：长轮询阻塞在 core 0，渲染和触摸不受影响
  g_mutex = xSemaphoreCreateRecursiveMutex();
#if USE_LONG_POLL
  xTaskCreatePinnedToCore(netTask, "net", 16384, nullptr, 2, nullptr, 0);
#endif

  pinMode(PIN_PA_EN, OUTPUT);
  digitalWrite(PIN_PA_EN, LOW);

  tft.init();
  tft.setRotation(0);
  tft.fillScreen(C_BG);

  uiBegin();

  loadConfig();
  applyBrightness(app.brightness);
  Serial.printf("后台: %s\n", cfg.backend.c_str());

  bool ok = connectWiFi();
  if (!ok) {
    // 连不上就给个配网入口，屏幕也能看
    app.agent = "error";
    app.title = LL("no_wifi", "No WiFi");
    app.detail = LL("long_press_hint", "Hold touch to configure");
    app.page = "agent";
    render();
    startPortal();
  } else {
    postEvent("boot", app.page);
  }

  calibrateTouch();
  app.page = "agent";
  render();
}

void loop() {
  g_beat++;
  servePortalLoop();

  // 串口
  handleSerial();

  if (app.wantSelfTest) {
    app.wantSelfTest = false;
    drawSelfTest();
    delay(8000);
    render(false);
  }

#if USE_LONG_POLL
  // 长轮询跑在 netTask（core 0）；主循环只负责"有新状态就重绘"
  if (g_needRender) {
    g_needRender = false;
    applyBrightness(app.brightness);
    render();
  }
#else
  if (syncBackend()) {
    applyBrightness(app.brightness);
    render();
  }
#endif

  // 后台推送的固件升级：下完写另一个分区，重启后生效
  if (g_otaUrl.length()) {
    String u = g_otaUrl;
    size_t total = g_otaTotal;
    g_otaUrl = "";
    g_otaTotal = 0;
    tft.fillScreen(C_BG);
    tft.setTextColor(TFT_WHITE, C_BG);
    tft.setTextDatum(MC_DATUM);
    tft.drawString("Updating firmware", 120, 96, 2);
    tft.drawString("0%", 120, 132, 4);
    int rc = otaRun(u, total, [](int pct) {
      g_beat++;                    // 下载期间喂看门狗，别让它中途重启
      tft.fillRect(60, 126, 120, 24, C_BG);
      tft.drawString(String(pct) + "%", 120, 138, 4);
    });
    if (rc == 0) {
      postEvent("ota_ok", "0.3.4");
      tft.fillScreen(C_BG);
      tft.drawString("Done, restarting", 120, 120, 2);
      delay(600);
      ESP.restart();
    }
    postEvent("ota_fail_" + String(rc), FW_VERSION);
    app.agent = "error";
    app.title = "Update failed";
    app.detail = "code " + String(rc);
    render();
  }

  // 后台"试听"：播一次短版本，不影响整点报时
  if (g_chimeReq.length()) {
    String id = g_chimeReq;
    g_chimeReq = "";
    audioBegin();
    chimePlayPreset(3, id);
  }

  // 同步中断超过 5 秒就往后台报一条，排查不用再插串口
  if (g_stallMs > 5000) {
    postEvent("net_stall_" + String(g_stallMs / 1000), app.page);
    g_stallMs = 0;
  }

  // 行情走独立短请求：只在行情页拉，慢也不拖累翻页
  if (syncMarket()) render();

  // 整点报时：本地时间过整点敲钟（默认关闭，音量取自后台）
  {
    static int lastHour = -1;
    time_t nowTs = time(nullptr);
    if (nowTs > 1600000000L) {
      struct tm lt;
      time_t local = nowTs + app.tzOffset;
      gmtime_r(&local, &lt);
      if (app.chimeOn && lt.tm_min == 0 && lt.tm_sec < 4 && lastHour != lt.tm_hour) {
        lastHour = lt.tm_hour;
        audioBegin();
        chimePlayPreset(lt.tm_hour, app.chimePreset);
        render();
      } else if (lt.tm_min != 0) {
        lastHour = -1;
      }
    }
  }

  // 时钟页每秒重绘
  static unsigned long lastClock = 0;
  if (millis() - lastClock > 1000) {
    lastClock = millis();
    if (app.page == "clock") render();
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
    } else if (!now && touchDown) {
      touchDown = false;
      unsigned long held = millis() - downAt;
      if (held >= TOUCH_LONG_MS) {
        awaitingSecond = false;
        Serial.println("长按 → 配网");
        startPortal();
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

    if (awaitingSecond && millis() - lastTapAt >= 420) {
      awaitingSecond = false;
      nextPage();
    }
  }

  delay(5);
}
