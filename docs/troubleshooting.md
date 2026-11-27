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
