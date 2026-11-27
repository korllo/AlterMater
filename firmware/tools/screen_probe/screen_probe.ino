/*
 * TF-X1 屏幕引脚探针 (screen_probe)
 *
 * 用途：厂商未公开这块板子的引脚，先用本程序确认屏幕能点亮、并锁定正确引脚。
 * 现象：屏幕上出现 红/绿/蓝/白 四条色带 + 四个角标，即引脚正确。
 *
 * 用法：
 *   1. Arduino IDE 选 ESP32S3 Dev Module / Flash 8MB / PSRAM 打开
 *   2. 改下面 PIN_* 五个宏（先试第一组候选），上传
 *   3. 屏幕不对就换下一组候选，重新上传
 *   4. 成功后在串口看到 "PINS OK"，把值抄进 tfx1/config.h
 *
 * 不依赖 TFT_eSPI，直接操作 SPI，避免库配置干扰判断。
 */

#include <SPI.h>

// ---------------- 候选引脚（按嫌疑度排序） ----------------
// 第一组：SD2/SD3 系（SCK3 MOSI19 RST18 DC2 BL1）
#define PIN_SCK   3
#define PIN_MOSI  19
#define PIN_DC    2
#define PIN_RST   18
#define PIN_CS    -1      // -1 = 不接 CS（屏常选）
#define PIN_BL    1

#define LCD_W     240
#define LCD_H     240
#define LCD_OFFX  0
#define LCD_OFFY  0

static SPIClass *spi = nullptr;

static inline void wrCmd(uint8_t c) {
  digitalWrite(PIN_DC, LOW);
  if (PIN_CS >= 0) digitalWrite(PIN_CS, LOW);
  spi->transfer(c);
  if (PIN_CS >= 0) digitalWrite(PIN_CS, HIGH);
}

static inline void wrData8(uint8_t d) {
  digitalWrite(PIN_DC, HIGH);
  if (PIN_CS >= 0) digitalWrite(PIN_CS, LOW);
  spi->transfer(d);
  if (PIN_CS >= 0) digitalWrite(PIN_CS, HIGH);
}

static inline void wrData16(uint16_t d) {
  digitalWrite(PIN_DC, HIGH);
  if (PIN_CS >= 0) digitalWrite(PIN_CS, LOW);
  spi->transfer16(d);
  if (PIN_CS >= 0) digitalWrite(PIN_CS, HIGH);
}

static void setWindow(uint16_t x0, uint16_t y0, uint16_t x1, uint16_t y1) {
  x0 += LCD_OFFX; x1 += LCD_OFFX;
  y0 += LCD_OFFY; y1 += LCD_OFFY;
  wrCmd(0x2A);
  wrData16(x0); wrData16(x1);
  wrCmd(0x2B);
  wrData16(y0); wrData16(y1);
  wrCmd(0x2C);
}

static void fillRect(int x, int y, int w, int h, uint16_t color) {
  setWindow(x, y, x + w - 1, y + h - 1);
  digitalWrite(PIN_DC, HIGH);
  if (PIN_CS >= 0) digitalWrite(PIN_CS, LOW);
  for (long i = 0; i < (long)w * h; i++) spi->transfer16(color);
  if (PIN_CS >= 0) digitalWrite(PIN_CS, HIGH);
}

static void st7789Init() {
  pinMode(PIN_DC, OUTPUT);
  pinMode(PIN_RST, OUTPUT);
  if (PIN_CS >= 0) { pinMode(PIN_CS, OUTPUT); digitalWrite(PIN_CS, HIGH); }
  pinMode(PIN_BL, OUTPUT);

  digitalWrite(PIN_BL, HIGH);            // 背光常亮，方便观察
  digitalWrite(PIN_RST, HIGH); delay(20);
  digitalWrite(PIN_RST, LOW);  delay(20);
  digitalWrite(PIN_RST, HIGH); delay(120);

  wrCmd(0x01); delay(120);               // SWRESET
  wrCmd(0x11); delay(120);               // SLPOUT
  wrCmd(0x3A); wrData8(0x55);            // COLMOD 16bit
  wrCmd(0x36); wrData8(0x00);            // MADCTL
  wrCmd(0x21);                           // INVON（多数 1.54 模块需要）
  wrCmd(0x13);                           // NORON
  wrCmd(0x29); delay(20);                // DISPON
}

void setup() {
  Serial.begin(115200);
  delay(600);
  Serial.println();
  Serial.println("=== TF-X1 screen probe ===");
  Serial.printf("SCK=%d MOSI=%d DC=%d RST=%d CS=%d BL=%d\n",
                PIN_SCK, PIN_MOSI, PIN_DC, PIN_RST, PIN_CS, PIN_BL);

  spi = new SPIClass(FSPI);
  spi->begin(PIN_SCK, -1, PIN_MOSI, PIN_CS);
  spi->beginTransaction(SPISettings(40000000, MSBFIRST, SPI_MODE0));

  st7789Init();

  fillRect(0,   0, LCD_W, 60, 0xF800);   // 红
  fillRect(0,  60, LCD_W, 60, 0x07E0);   // 绿
  fillRect(0, 120, LCD_W, 60, 0x001F);   // 蓝
  fillRect(0, 180, LCD_W, 60, 0xFFFF);   // 白
  fillRect(0,   0, 20,  20, 0x0000);     // 左上角黑标
  fillRect(LCD_W - 20, LCD_H - 20, 20, 20, 0x0000);

  Serial.println("已刷色带：红/绿/蓝/白 + 左上右下黑角标");
  Serial.println("看到色带 -> PINS OK，把这组引脚写进 config.h");
  Serial.println("全黑/花屏 -> 改 PIN_* 重新上传");
}

void loop() {
  delay(3000);
  Serial.printf("alive  SCK=%d MOSI=%d DC=%d RST=%d CS=%d BL=%d\n",
                PIN_SCK, PIN_MOSI, PIN_DC, PIN_RST, PIN_CS, PIN_BL);
}
