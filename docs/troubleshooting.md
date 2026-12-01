# 排障手册

## 1. 后台点了页面，小屏幕不动 / 十几秒才动

**症状**：控制台切换页面，设备无反应，过几秒突然跳过去；串口偶见 `[sync] 慢 624ms`。

**先看数据，不要猜**：

```bash
curl -s http://127.0.0.1:8080/api/v1/admin/debug/sync | python -m json.tool | tail -40
```

每条记录是一次设备轮询：

| 字段 | 含义 |
|---|---|
| `rev_in` / `rev_srv` | 设备带的版本号 / 服务端当前版本号；不等就会下发全量 |
| `changed` | 本次是否真的下发了数据 |
| `page` / `server_page` | 设备当前页 / 后台设定的页 |
| `diag.sd` | 设备侧这次 HTTP 往返耗时 |
| `diag.rd` | 设备侧渲染耗时 |
| `diag.ra` | 设备发起请求时，距上次渲染完成多少毫秒 |
| `diag.rc` | 渲染计数 |
| `diag.rssi` / `heap` | 信号强度 / 剩余堆 |

**判读方法**

- `changed=true` 出现得很及时，但 `page` 迟迟不变 → 设备没解析或没应用 → 看固件 JSON 文档容量是否小于载荷
- `page` 已经等于 `server_page`，但人眼没看到变化 → 渲染没执行（查 `rc` 是否增长）
- `sd` 经常 >300ms，或 `ra` 出现 5000ms 以上 → **Wi-Fi modem sleep**，见下

**已修复的两个真实原因**

1. **Wi-Fi 省电**：ESP32 默认开启 modem sleep，TCP 会间歇停顿数百毫秒到数秒。
   连接后必须 `WiFi.setSleep(false)`。修复前后：`sd` 从 624ms → 20–30ms。
2. **失败退避过长**：一次请求失败后按 1s→2s→…→10s 退避，点一下最多等 10 秒。
   现已封顶 2 秒。

## 2. 设备完全不更新，且后台显示收到同步

**最可能是固件 JSON 文档装不下载荷**（ArduinoJson 解析返回 `NoMemory`，
老代码静默 `return false`，还停在旧 rev 上反复重试）。

排查：串口会打印 `[sync] JSON 失败: NoMemory body=xxxx B`。

- 同步载荷现在约 2.6KB，固件静态文档 6KB；行情单独 8KB
- 改服务端字段时，务必同时核对固件容量

## 3. 行情页空白 / 一直“采样中”

- 设备只在**停在行情页**时拉 `/device/market`，15 秒一次，离开就停
- 曲线少于 2 个点显示“采样中”，属正常
- 后台 `curl .../admin/market/probe` 可看数据源与代理是否连通

## 4. 时区/天气不对

- 手动设过城市后 `location.source=manual`，不会被 IP 覆盖；点“按 IP 自动识别”可切回
- 城市码走本地缓存 `core/cities.json`，查不到才走网络

## 5. 控制台点页面报「操作失败」，且设备不切页

**日志特征**（后台 stderr）：

```
File "server.py", line 292, in do_POST
    s["cmd"].append("PAGE:" + page)
KeyError: 'cmd'
```

**原因**：`store.snapshot()` 组装设备载荷时用 `STATE.pop("cmd")` 取指令队列，key 被删掉；
控制台切页带 `force:true` 会往里 append，于是抛 KeyError。异常发生在 `store.bump()` 之前，
所以 `rev` 不推进 → 设备永远收不到新页面；连接又被直接关掉 → 前端只看到「操作失败」。

**修复**：取队列改为 `list(STATE.get("cmd") or [])`，下发后再 `STATE["cmd"] = []` 清空（不删 key）；
所有 append 改成 `s.setdefault("cmd", []).append(...)`；`do_GET` / `do_POST` 全部加异常兜底，
出错时返回 `{"ok":false,"error":"..."}` 而不是断开连接；前端 toast 会带上具体错误。

## 6. 串口被占用（刷机报 Permission denied）

厂商上位机 `AgentCore-Light-v3` 会开机自启占用 COM6，自启项已删除。
若又出现：任务管理器结束该进程即可。

```powershell
Get-Process -Name 'AgentCore-Light-v3' | Stop-Process -Force
```

## 7. 烧录中途掉线 / 设备进了复位循环（重要）

**症状**：arduino-cli 烧到 23%–58% 报
`PermissionError(13, '设备不识别此命令')` 或 `'指定不存在的设备'`，
反复重试都在不同进度掉线；之后设备串口只剩
`rst:0x3 (RTC_SW_SYS_RST)` 的 ROM 横幅无限循环（半砖）。

**根因**：ESP32 核心 2.0.12 自带的 **esptool 4.5.1 stub 在 ESP32-S3 rev0.2 上
会在写入约 1 MB 时把芯片复位**，USB 随之重新枚举，主机侧看到的就是掉线。
跟线材、供电、波特率都无关（115200 与 921600 都会掉）。

**解决**：用 esptool ≥ 5 直接烧，别走 arduino-cli 的 upload。

```bash
python -m pip install --upgrade esptool      # 5.7.0 实测可用
python -m esptool --chip esp32s3 -p COM6 -b 460800 \
  --before default-reset --after hard-reset write-flash \
  --flash-mode dio --flash-freq 40m --flash-size 8MB \
  0x0    firmware/build/tfx1.ino.bootloader.bin \
  0x8000 firmware/build/tfx1.ino.partitions.bin \
  0xe000 <arduino15>/packages/esp32/hardware/esp32/2.0.12/tools/partitions/boot_app0.bin \
  0x10000 firmware/build/tfx1.ino.bin
```

看到 `Hash of data verified.` 才算成功。实测 6.2 秒写完 2.16 MB。

**半砖后怎么救**：不用慌，芯片在 ROM 下载模式仍可通信
（`python -m esptool --chip esp32s3 -p COM6 chip-id` 能读到 MAC 就说明还活着），
直接执行上面的整片写入即可；必要时先 `erase-flash` 再写。

⚠️ 每打开一次 COM6 都会因 DTR 拉低而复位设备，读串口日志时会把刚才的现象清掉。
要抓崩溃/卡死现场，就保持端口开着连续读，别反复开关。


## 8. "设备离线" 其实是三个独立故障叠在一起

2026-12-01 排查记录，症状是后台隔几分钟显示离线，过一阵自己恢复。

### ① 握手太密，撞上坏连接

设备每 2 秒同步一次，每次都是新的 TCP+TLS 连接（约 20 条/分钟）。在这台服务器上直接压测：

```
串行 40 次请求到 https://altermater.spotairpod.com：ok=37  fail=3（000，超时）
```

即约 7% 的新连接直接失败，而失败的连接可能黑洞几分钟。连接越密，撞上的概率越高。

修法：`net.h` 里的 `KaClient` 复用一条 keep-alive 连接跑最多 200 次请求，
任何错误立即丢弃重连，单次请求有 6 秒硬截止（不是靠 4 秒 × 24 次读头那种假超时）。

### ② 自救逻辑反而制造卡死

原来 HTTP 失败 3 次就 `WiFi.disconnect() + reconnect()`。L2 本来是好的，硬拉一次之后
下一次 mbedTLS 握手会无界阻塞，主循环卡死 45 秒被看门狗重启 —— 现场就是"离线三分钟"。

现在的策略：链路真断才 re-associate（且每 10 秒最多一次）；连续 60 秒无成功同步直接
`esp_restart()`（重启到联网约 8 秒）。

### ③ 写库失败被静默吞掉

`pgwrap` 原来 `autocommit=False`，一条语句失败让事务停在 aborted，之后所有写入都是
25P02，而 `_device_touch` 是 `try/except: pass` —— 结果是**设备每 2 秒在同步，后台却一直
显示离线**。

修法：连接改 autocommit，遇死连接自动重建，心跳写库失败会打日志（30 秒一条）。

## 9. 切到局域网直连（不走隧道）

设备命令：

```
CFG:BACKEND=http://192.168.3.61:18910/api/v1
REBOOT
```

服务端要监听 0.0.0.0（`/etc/systemd/system/altermater.service.d/zz-lan.conf`，
注意 drop-in 按文件名字典序生效，必须排在 `postgres.conf` 之后，否则会被覆盖回 127.0.0.1）。

实测对比：

| 指标 | 隧道 | 局域网 |
|---|---|---|
| 单次同步 | 2000 ms | **10 ms** |
| 切页往返 | 2500 ms | **300 ms** |
| 3 分钟断档 | 75–330 s | **0** |

切回公网：`CFG:BACKEND=https://altermater.spotairpod.com/api/v1`
