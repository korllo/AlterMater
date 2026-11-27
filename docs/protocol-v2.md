# TF-X1 设备 ↔ 后台 通讯协议 v2

> v2 相对 v1 的变化：**语言、时区、日历、闹钟全部由后台下发**，设备端不再硬编码任何文案，也不需要为换语言/换时区重新刷固件。

## 1. 角色与传输

| 角色 | 说明 |
|---|---|
| 设备 | ESP32-S3 + 1.54" 240×240，1s 轮询 + 事件上报 |
| 后台 | 本机/局域网服务（后续可平移到服务器），HTTP + JSON，零第三方依赖 |

- 基础地址：`http://<host>:8080/api/v1`（存在设备 NVS，可配网页或串口改）
- 编码 UTF-8，中文直传
- 超时：连接 4s / 读取 4s；失败退避 1→2→5→10s

## 2. 接口总览

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/device/sync` | 设备拉取状态（核心） |
| POST | `/device/event` | 设备上报事件 |
| POST | `/device/heartbeat` | 心跳 |
| GET | `/i18n?locale=` | 取文案表（控制台 + 设备共用） |
| GET | `/admin/state` | 控制台读全量状态 |
| POST | `/admin/locale` | 切换语言 |
| POST | `/admin/timezone` | 手动设时区 |
| POST | `/admin/geo/detect` | 按 IP 重新定位 |
| POST | `/admin/alarm` | 闹钟增删改停 |
| POST | `/admin/agent` `/admin/page` `/admin/patch` `/admin/todos` `/admin/timer` `/admin/command` | 控制 |

## 3. 同步载荷

```
GET /api/v1/device/sync?mac=<MAC>&fw=<版本>&rev=<已渲染版本>
```

`rev` 未变时只返回：

```json
{ "rev": 129, "changed": false, "server_time": 1794965400 }
```

有变化时（节选）：

```json
{
  "rev": 130,
  "changed": true,
  "server_time": 1794965400,
  "local": {
    "year": 2026, "month": 11, "day": 18,
    "hour": 13, "minute": 53, "second": 20,
    "weekday": 2, "utc_offset": 28800, "date": "2026-11-18"
  },
  "locale": "zh-CN",
  "time_format": "24h",
  "location": { "city": "Shanghai", "tz_id": "Asia/Shanghai", "utc_offset": 28800, "source": "ip" },
  "calendar": {
    "year": 2026, "month": 11, "today": 18,
    "rows": [[0,0,0,0,0,0,1],[2,3,4,5,6,7,8], "..."]
  },
  "i18n": {
    "locale": "zh-CN",
    "states": { "idle": "待机", "running": "运行中" },
    "weekdays": ["一","二","三","四","五","六","日"],
    "weekdays_full": ["周一","周二","周三","周四","周五","周六","周日"],
    "months": ["1月","2月","...","12月"],
    "labels": { "open_todos": "{n} 项未完成", "no_todo": "暂无待办", "focus": "专注" }
  },
  "agent": { "state": "running", "title": "遥控器项目三", "detail": "正在生成页面" },
  "pages": { "current": "clock" },
  "settings": { "brightness": 60, "volume": 50 },
  "weather": { "city": "深圳", "temp": 26, "text": "多云", "low": 22, "high": 29 },
  "todos": [ { "text": "刷入自写固件", "done": false } ],
  "timers": [ { "label": "Focus", "total_sec": 1500, "remain_sec": 842, "running": true } ],
  "alarm": null,
  "cmd": []
}
```

要点：

- `local` 是**后台算好的本地时间**，设备直接用，不做时区换算
- `calendar.rows` 是当月网格，周一起始，`0` 表示空位；设备断网时本地兜底计算
- `i18n` 每次随载荷下发，设备只做查表，**切语言无需重刷固件**
- `alarm` 非空表示闹钟正在响，设备画全屏提醒层

## 4. 时区策略

1. 启动时调 `ipwho.is`（免 key、HTTPS、60 次/分钟）拿城市 + `timezone.offset`
2. 失败降级 `ipapi.co`（1000 次/天）
3. 都失败 → 保留上次设置，控制台标「手动设置」
4. 控制台可随时手动选 UTC 偏移覆盖，`source` 变为 `manual`
5. 闹钟按**本地时间**判定，跨时区自动跟随

## 5. 语言策略

- 支持 `zh-CN` / `en-US`，`POST /admin/locale` 一键切换
- 后台界面文案与设备屏幕文案来自同一张表（`core/i18n.py`）
- 设备端英文用大写短词（IDLE / RUNNING / DONE），适配 240×240 的窄屏

## 6. 设备侧串口命令

```
IDLE THINKING WRITING RUNNING DONE ERROR NEED_CONFIRM OFF
PAGE:clock|calendar|weather|todo|timer|agent
BRIGHTNESS:60
CFG:BACKEND=http://192.168.3.97:8080/api/v1
STATUS / PING / PORTAL / REBOOT
```

## 7. 表盘库（v2.2）

`face` 字段随同步载荷下发，设备按 id 切换渲染，不需要重刷固件。

| id | 名称 | 设计参考 |
|---|---|---|
| `flip` | 翻页钟 | Solari 机械翻牌 |
| `analog` | 指针表 | 精工潜水表（刻度 + 日期窗 + 红秒针）|
| `rings` | 三环 | Apple Watch 活动环 |
| `minimal` | 极简 | Numeral Duo 超细大数字 |
| `modular` | 模块 | Apple Modular 模块化 |
| `pixel` | 像素 | 8×8 LED 点阵 |

切换：`POST /admin/face {"face":"analog"}`

## 8. 位置与城市

- `POST /admin/geo/detect` 按公网 IP 识别（ip-api.com，`lang=zh-CN` 直接返回中文城市名）
- `POST /admin/location {"city":"深圳"}` 手动指定，链路：中文名 → weather.com.cn 城市码 → 天气
- 手动设置后 `source` 变 `manual`，重启不会被 IP 覆盖；再点「重新识别」可切回自动
- `weather.city` 与 `location.city` 始终一致，时钟页底部、天气页、模块表盘共用同一个城市名

## 9. 版本演进

- 协议版本在 URL（`/api/v1`）
- 新增字段必须可选，设备对未知字段忽略
- v1 字段（`settings/agent/pages/weather/todos/timers/cmd`）在 v2 中完全保留，向后兼容

## 10. 行情（v2.4 · 面向美国市场）

### 10.1 同步载荷

```json
"market_range": "1D",
"market": {
  "updated": 1795150000, "range": "1D", "ok": 3, "failed": 0,
  "symbols": [
    { "id":"NVDA", "ticker":"NVDA", "name":"NVIDIA", "kind":"equity",
      "exchange":"NasdaqGS", "currency":"USD", "tz":"America/New_York", "tz_offset":-18000,
      "price":145.98, "prev":150.96, "chg":-4.98, "pct":-3.30,
      "high":158.13, "low":145.71, "volume":315864587,
      "quote_ts":1795122001, "state":"CLOSED",
      "series":[153.6, 153.65, "…"], "stale": false, "source":"yahoo" }
  ]
}
```

`state`：`PRE` / `REGULAR` / `POST` / `CLOSED`（加密固定 `24H`），由交易所时区 + 交易时段推导，设备上显示为 `PRE / LIVE / AH / CLOSE / 24H`。

### 10.2 数据源（全部一手、免 key，走本机代理）

| 用途 | 接口 | 说明 |
|---|---|---|
| 主源：美股 / ETF / 指数 / 加密 / 外汇 | `https://query1.finance.yahoo.com/v8/finance/chart/{symbol}` | 含 OHLCV、交易所时区、`regularMarketTime` |
| 搜索 | `https://query2.finance.yahoo.com/v1/finance/search?q=` | 返回 ticker / 名称 / 交易所 / quoteType |
| 加密兜底 | `https://api.exchange.coinbase.com/products/{pair}/candles` | 官方公共行情 |
| 加密兜底 2 | `https://api.kraken.com/0/public/OHLC` | 同上 |

**代理策略**：`core/market.py` 里按 `TFX1_PROXY → MARKET_PROXY → 系统注册表代理 → 127.0.0.1:7897 → 直连` 顺序尝试，成功的代理会固化；
环境变量里那个沙箱代理（7812）不放行外网，已显式跳过。币安经代理返回 `451`（地区限制），故不再使用。

### 10.3 区间

`1D`(5m) / `5D`(30m) / `1M`(1d) / `6M`(1d) / `1Y`(1wk)，序列下采样到 ≤90 点，控制下发体积。

### 10.4 涨跌配色

`settings.color_scheme`：`us`（默认，绿涨红跌） / `cn`（红涨绿跌）。
控制台「涨跌配色」下拉切换，设备跟随，不用重刷固件。

### 10.5 独立通道（v2.5，关键改动）

行情**不再随 `/device/sync` 下发**。原因：3 个标的 + 蜡烛图让同步载荷涨到 12 KB，
超过固件 JSON 文档容量，解析失败后设备每秒重试同一份载荷 → 表现为"切页极慢甚至不切"。

现在拆成两条通道：

| 通道 | 内容 | 频率 | 体积 |
|---|---|---|---|
| `GET /device/sync` | 页面/状态/文案/天气/待办/日历/闹钟 | 400ms | ~2.5 KB |
| `GET /device/market?rev=` | 行情序列（60 点，无蜡烛图） | 15s，**仅当停在行情页** | ~1.8 KB |

版本号也分开：`rev` 管界面，`market_rev` 管行情。行情刷新只推进 `market_rev`，
不会触发整屏重绘；设备离开行情页即停止拉取，回来时立刻补一次。

固件侧 JSON 文档改成静态分配（sync 6 KB / market 8 KB），复用同一块内存，避免每秒 malloc 造成堆碎片；
解析失败会打 `[sync] JSON 失败` / `[market] JSON 失败`，不再静默重试。

### 10.6 接口

- `GET  /admin/market/search?q=` 搜索标的
- `POST /admin/market/watchlist {"symbols":[{id,name,kind}]}` 设置自选（最多存 5 个）
- `POST /admin/market/range {"range":"5D"}` 切换区间
- `GET  /admin/market/probe` 数据源连通性自检（返回当前代理）

设备端最多渲染 3 个标的：2 个用 80px 大卡，3 个自动收成 62px 紧凑卡。
