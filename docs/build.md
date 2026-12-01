# TF-X1 自写固件 · 编译与烧录

本机已经装好整套命令行工具链，**编译已验证通过**（1,198,217 字节 / 35% Flash / RAM 14%）。

## 一、最快路径：双击脚本

```
firmware\编译.bat      → 编译，产物在 firmware\build\tfx1.ino.bin
firmware\烧录.bat      → 烧到 COM6（可传参换端口，如 烧录.bat COM3）
firmware\回滚原厂.bat  → 用 8MB 备份恢复厂商固件
```

烧录前先关掉占用串口的程序（厂商上位机、串口助手）。若提示连接失败：按住触摸键再上电进下载模式，然后重跑。

## 二、命令行等价写法

```bat
set CLI=D:\开发资料\tfx1\tools\arduino-cli\arduino-cli.exe
set FQBN=esp32:esp32:esp32s3:FlashSize=8M,PartitionScheme=default_8MB,PSRAM=opi,CDCOnBoot=cdc,USBMode=hwcdc

"%CLI%" compile --fqbn "%FQBN%" --build-path "D:\开发资料\tfx1\firmware\build" "D:\开发资料\tfx1\firmware\tfx1"
"%CLI%" upload  --fqbn "%FQBN%" -p COM6 --input-dir "D:\开发资料\tfx1\firmware\build" "D:\开发资料\tfx1\firmware\tfx1"
"%CLI%" monitor -p COM6 -c baudrate=115200
```

参数含义：

| 参数 | 值 | 为什么 |
|---|---|---|
| FlashSize | 8M | 芯片实测 8MB |
| PartitionScheme | default_8MB | 3MB APP，跟原厂分区一致 |
| PSRAM | opi | 芯片带 8MB PSRAM（OPI） |
| CDCOnBoot | cdc | 用原生 USB 看串口日志 |
| USBMode | hwcdc | 硬件 CDC + JTAG（可继续用 esptool 烧） |

## 三、环境已经装好的东西

| 组件 | 位置 |
|---|---|
| arduino-cli 1.6.0 | `tfx1\tools\arduino-cli\arduino-cli.exe` |
| ESP32 核心 2.0.12 | `%LOCALAPPDATA%\Arduino15\packages\esp32` |
| 用户库目录 | `tfx1\tools\arduino-user\libraries`（已设到 arduino-cli 配置里） |
| TFT_eSPI 2.5.43 | 同上，`User_Setup.h` 已按本板配好引脚 |
| ArduinoJson 6.17.2 | 同上 |

> TFT_eSPI 必须是这份 2.5.43 + 本板 `User_Setup.h`。用别的版本要确认 `TFT_MOSI 1 / TFT_SCLK 18 / TFT_DC 17 / TFT_RST 6 / TFT_BL 2`、`ST7789_2_DRIVER`、`240×240`、`SPI_FREQUENCY 27000000`。

## 四、也可以用 Arduino IDE（离线包装好即可）

`D:\开发资料\arduino ESP32离线安装软件.rar` 里是 IDE 2.2.1 + 核心 2.0.12 安装器。
装完把 `tfx1\tools\arduino-user\libraries` 下的两个库拷到 `文档\Arduino\libraries`，然后按上表选板卡参数即可。

## 五、首次启动

1. 没有 WiFi 凭据 → 屏幕显示「未连接 WiFi」，开热点 `TF-X1-xxxx`
2. 手机连热点 → `http://192.168.4.1` → 填 WiFi、后台地址 `http://192.168.3.97:8080/api/v1` → 保存重启
3. 连上后每秒轮询后台，状态变化才重绘
4. 轻触触摸键翻页，长按 3 秒重新配网

## 六、串口命令

```
IDLE / THINKING / WRITING / RUNNING / DONE / ERROR / NEED_CONFIRM / OFF
PAGE:clock          # agent clock calendar weather todo timer
BRIGHTNESS:60
CFG:BACKEND=https://altermater.spotairpod.com/api/v1
STATUS              # 状态、rev、IP、后台地址
PING                # PONG:TFX1
PORTAL              # 手动进配网
```

### 换后台地址的两条注意事项

1. **NVS 优先于 `config.h`**：`cfg.backend = prefs.getString("backend", BACKEND_DEFAULT)`，
   只要设备存过一次地址，重刷固件也不会改回默认值。必须用 `CFG:BACKEND=` 或配网页覆盖，
   或者擦掉 NVS 分区（`esptool erase_region 0x9000 0x5000`）。
2. **URL 区分大小写**：`CFG:BACKEND=` 走的是原始字符串，路径 `/api/v1` 不能变成 `/API/V1`。
   v0.3.1 之前命令会被整体转大写导致 404，已修（`handleCommand` 里保留 `raw`）。

改完会自动重启，串口能看到 `后台: https://...` → `IP: ...` → `[sync] xxms / NNNN B`。
`[sync]` 后面的字节数是响应体积：~57 B 表示无变化，~2.4 KB 表示整屏状态。

## 七、引脚速查

以 `S3天气预报电路图.pdf` 为准（ES8311 + NS4150B + FS-2308 喇叭）：

| 功能 | GPIO | 功能 | GPIO |
|---|---|---|---|
| LCD_MOSI | 1 | I2S_WS → LRCK(8) | 7 |
| LCD_SCLK | 18 | I2S_BCK → SCLK(6) | 16 |
| LCD_DC | 17 | I2S_DI ← ASDOUT(7) | 15 |
| LCD_RST | 6 | I2S_DO → DSDIN(9) | 4 |
| LCD_BL | 2 | I2S_MCK → CCLK(1) | 38 |
| TP_KEY | 5 | ES8311_PA → NS4150 CTRL | 8 |
| I2C_SDA | 40 | I2C_SCL | 39 |

**方向别弄反**（踩过一次）：板子上的定义是"相对 ESP32 的收发"——
`I2S_DI` 是 codec 的输出（ESP 收），`I2S_DO` 是 ESP 的输出（codec 收）。
即 `data_out_num = 4`、`data_in_num = 15`。反了会表现成"麦克风全 0、喇叭静音"，
因为数据灌进了 codec 的输出脚、又从它的输入脚读。

## 八、版本状态

**v0.2 已实现**：WiFi 配网、后台轮询（rev 增量）、6 页面（状态/时钟/日历/天气/待办/倒计时）、翻页钟样式、月历网格、触摸翻页、长按配网、亮度 PWM、串口命令、断线退避重连；
**语言与时区由后台下发**——中英切换、IP 自动时区、日历月网格都不需要重刷固件；断网时日历本地兜底计算。

**链路要点**：连接后必须 `WiFi.setSleep(false)`，否则 TCP 会停顿数百毫秒到数秒；
失败退避封顶 2s；同步载荷 2.6KB / 行情 1.8KB 分通道下发。详见 `troubleshooting.md`。

**下一步**：ES8311 音频（提示音/整点报时/闹钟响铃）、本地缓存最后一帧、OTA、订阅余量页、触摸灵敏度自校准。

## 九、交互说明（v0.3）

设备只有一个电容触摸键（GPIO5），用三档手势覆盖全部操作：

| 手势 | 动作 |
|---|---|
| 轻触（<400ms） | 翻到下一页 |
| 双击（两次轻触 <420ms） | 换下一个表盘 |
| 长按 3 秒 | 进入配网热点 |

屏幕底部一排小圆点是页面指示（6 个），当前页高亮，避免"不知道能翻页"。

轮询：`SYNC_INTERVAL_MS = 150`（页面/状态），`MARKET_INTERVAL_MS = 15000`（行情，仅行情页）；
两条通道分离，行情再大也不会拖慢翻页。

触摸判据：`|采样值 - 基线| > max(120, 基线*2%)`，基线在未按下时以 1/64 步长慢速跟随，
抵消温漂；串口 `STATUS` 会返回当前 `TOUCH` 与 `BASE` 值，便于现场校准。

切换页面/表盘时屏幕由上而下分 12 条揭开（约 200ms），不再整屏硬切。
