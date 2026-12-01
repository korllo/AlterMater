/*
 * TF-X1 固件配置
 * 引脚来源：S3天气预报电路图 + TFT_eSPI User_Setup.h（两处交叉验证一致）
 * 如需改后台地址，只改 BACKEND_DEFAULT 一行，或长按触摸键进配网页修改。
 */
#pragma once

#define FW_VERSION "tfx1-0.3.4"
#define DEVICE_NAME "TF-X1"

// ---------------- 屏幕 ST7789 240x240 (4线 SPI) ----------------
#define PIN_LCD_MOSI   1
#define PIN_LCD_SCLK   18
#define PIN_LCD_DC     17
#define PIN_LCD_RST    6
#define PIN_LCD_BL     2

// ---------------- 触摸键 TP_KEY (ESP32-S3 电容触摸) ----------------
#define PIN_TOUCH      5

// ---------------- 音频 ES8311 + NS4150B ----------------
// 以 S3天气预报电路图.pdf 为准（ES8311 引脚）：
//   I2S_MCK -> CCLK(1)   I2S_BCK -> SCLK(6)   I2S_WS -> LRCK(8)
//   I2S_DI  -> ASDOUT(7)  codec 的输出，进 ESP（RX）
//   I2S_DO  -> DSDIN(9)   ESP 的输出，进 codec（TX）
// 之前的注释把 DI/DO 当成"ESP 视角"，接反了：数据灌进了 codec 的输出脚，
// 读的却是它的输入脚 —— 表现为麦克风全 0、喇叭完全没声。
#define PIN_I2S_MCK    38
#define PIN_I2S_BCK    16
#define PIN_I2S_WS     7
#define PIN_I2S_DI     15   // codec ASDOUT -> ESP RX
#define PIN_I2S_DO     4    // ESP TX -> codec DSDIN
#define PIN_I2S_TX     PIN_I2S_DO
#define PIN_I2S_RX     PIN_I2S_DI
#define PIN_I2C_SDA    40
#define PIN_I2C_SCL    39
#define PIN_PA_EN      8
#define ES8311_ADDR    0x18

// ---------------- 首次启动的默认 WiFi ----------------
// 刷机后不用配网就能直接连上；NVS 里一旦保存过就以 NVS 为准
#define WIFI_DEFAULT_SSID "krohw24g"
#define WIFI_DEFAULT_PASS "Fei18602116016"

// ---------------- 后台 ----------------
// 线上地址（Cloudflare 隧道 + HTTPS，末尾不带斜杠）。
// 局域网调试时在配网页把 Backend URL 改成 http://<内网IP>:8080/api/v1 即可，会存进 NVS。
// 只在主机打开串口时才打印：没人收的 USB CDC 数据会塞满发送缓冲，
// write() 就会反复等 100ms，长期累积会把主循环拖垮（表现为设备"离线"）。
// SERIAL_LOG=0 时日志在编译期就被去掉，现场部署不受 USB CDC 影响。
// 需要看日志时改成 1 重刷，并保持串口监视器打开。
#define SERIAL_LOG 0
#define LOG_ON() (SERIAL_LOG && (bool)Serial)
#define LOGF(...) do { if (LOG_ON()) Serial.printf(__VA_ARGS__); } while (0)
#define LOGLN(x)  do { if (LOG_ON()) Serial.println(x); } while (0)

#define BACKEND_DEFAULT "https://altermater.spotairpod.com/api/v1"

// 1=长轮询（常连接）  0=短轮询（已验证稳定）
#define USE_LONG_POLL 0

#define SYNC_INTERVAL_MS   150      // 页面/状态轮询（局域网 150ms；广域网受 RTT 限制约 0.4-1.5s）
#define MARKET_INTERVAL_MS 15000    // 行情单独拉取，不上关键路径
#define SYNC_TIMEOUT_MS    4000     // 广域 + TLS 握手比局域网慢，给足余量
#define WIFI_TIMEOUT_MS    15000
#define NTP_SERVER1        "ntp6.aliyun.com"
#define NTP_SERVER2        "ntp.aliyun.com"
#define TZ_OFFSET_HOURS    8

// ---------------- 交互 ----------------
#define TOUCH_TAP_MS       60       // 判定为点击的最短按压
#define TOUCH_LONG_MS      3000     // 长按进配网
#define TOUCH_THRESHOLD    0.03f    // 相对基线下降 3% 视为按下

// ---------------- 配色（RGB565） ----------------
#define C_BG        0x0861   // #0B0F14 深底
#define C_TXT       0xEF7D   // 近白
#define C_DIM       0x8410
#define C_IDLE      0x5D9F   // 蓝
#define C_THINK     0xA31F   // 紫
#define C_WRITE     0x3D9F   // 青
#define C_RUN       0xFD20   // 琥珀
#define C_DONE      0x3E8E   // 绿
#define C_ERR       0xF9C6   // 红
#define C_CONFIRM   0xDB60   // 橙
#define C_OFF       0x4208
#define C_CARD      0x10C4   // #141B24 翻页卡片
#define C_EDGE      0x2167   // #232C38 卡片描边
#define C_SEAM      0x0841   // #080B0F 翻缝
#define C_SEAM2     0x1905   // #1B232E 进度条底
#define C_ACC       0x3E95   // #39D0A8 强调色
#define C_FAINT     0x4AAC   // #4D5763 次要文字
