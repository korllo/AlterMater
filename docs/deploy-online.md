# 线上部署运行手册（5pines-dev）

> 目标：AlterMater 长期跑在服务器上，本地只做开发。域名走 Cloudflare 隧道，自动 HTTPS。

**当前线上地址**：<https://altermater.spotairpod.com/>
商家后台 `/admin/`，买家后台 `/portal/`，开发台 `/dev/`。

| 项 | 值 |
|---|---|
| 域名 | altermater.spotairpod.com（Cloudflare，Let's Encrypt 证书） |
| 隧道 | 命名隧道 `altermater` / `7d3118ca-eaed-4f9e-bc26-75df347f9d49` |
| 连接器 | `cloudflared.service`，强制 `--protocol http2`，出口 LAX |
| 实测 | 首字节 1.0–1.6 s（服务器自测，含中国→LAX 隧道往返） |

## 1. 拓扑

```
浏览器 / ESP32 设备
      │  https://altermater.spotairpod.com
      ▼
Cloudflare 边缘(LAX)  ──Tunnel(http2)──▶  cloudflared  ──▶  127.0.0.1:18910  altermater.service
                                                            ▲
尾座直连调试  ──▶ nginx 100.117.199.16:18911 ───────────────┘
```

- 应用只监听 `127.0.0.1:18910`，不对公网暴露端口，全部流量经隧道。
- nginx 仅提供 Tailscale 内网直连（不经 Cloudflare），用于排障与内网演示。

## 2. 服务器信息

| 项 | 值 |
|---|---|
| SSH | `ssh 5pines-dev`（Tailscale，100.117.199.16:22，用户 lenovo） |
| 系统 | Ubuntu 26.04 LTS，24 核 / 30 GB / 937 GB |
| 应用目录 | `/opt/altermater`（属主 lenovo） |
| 服务 | `altermater.service`（systemd，开机自启） |
| 端口 | 应用 18910，nginx 18911，隧道 metrics 18912 |
| 出口代理 | `http://127.0.0.1:18081`（sing-box，已在跑） |
| 日志 | `journalctl -u altermater -f` |

## 3. 首次部署 / 更新

```bash
# 本地打包（排除运行期数据）
tar czf /tmp/altermater.tgz --exclude='__pycache__' --exclude='*.pyc' \
  --exclude='backend/state.json' --exclude='backend/app.db' \
  --exclude='backend/events.log' --exclude='backend/market_cache.json' \
  backend deploy
scp /tmp/altermater.tgz 5pines-dev:/tmp/

# 服务器
ssh 5pines-dev
rm -rf /tmp/am && mkdir -p /tmp/am && tar xzf /tmp/altermater.tgz -C /tmp/am
sudo bash /tmp/am/deploy/install.sh /tmp/am
```

`install.sh` 幂等：同步代码 → 装 systemd → reload nginx → 重启 → 健康检查。

## 4. 常用运维

```bash
sudo systemctl status altermater
sudo systemctl restart altermater
sudo journalctl -u altermater -n 100 --no-pager
curl -s http://127.0.0.1:18910/api/v1/health
```

数据文件（都在 `/opt/altermater`，备份必带）：

| 文件 | 内容 |
|---|---|
| `state.json` | 设备运行态：页面、表盘、待办、闹钟、行情快照、位置 |
| `app.db` | 账号域：accounts / devices / sessions / usage_daily / feedback / audit |
| `market_cache.json` | 行情兜底缓存（源不可达时用） |

备份：

```bash
sudo tar czf ~/altermater-$(date +%F).tgz -C /opt altermater
```

## 5. 首次上线要做的事

1. 在服务器本机访问 `http://127.0.0.1:18910/admin/` 创建首任管理员。远程维护时使用 `ssh -L 18910:127.0.0.1:18910 <服务器>` 后访问同一回环地址。创建后可从正式 HTTPS 域名登录。
   （仅当账号表为空时可用），或由买家自行注册后在库里提权。
2. **立刻改掉初始密码**：登录后调 `POST /api/v1/auth/password`
   `{"current":"旧密码","password":"新密码"}`，会同时踢掉其它已登录会话。
3. 在小屏的 Wi-Fi 配网页查看热点密码下方的配对码。小屏联网后，在买家后台输入这组码完成绑定。0.4.16 显示四位大写字母，0.4.13–0.4.15 显示的六位配对码及随旧设备附带的码仍可输入。
3. 检查 `docs/go-live.md` 的上线清单（密钥、备份、限流、隐私页）。

## 6. 设备指向线上

固件默认已指向 `https://altermater.spotairpod.com/api/v1`（`config.h` 的 `BACKEND_DEFAULT`）。
局域网调试时两种改法：

1. **配网门户**：长按触摸进 AP，`Backend URL` 填 `http://<内网IP>:8080/api/v1`，存 NVS。
2. **改默认值**：改 `BACKEND_DEFAULT` 后重刷。

固件 HTTPS 走 `net.h` 的 `httpBegin()`：`WiFiClientSecure` + `setInsecure()` + `setReuse(true)`，
握手只做一次。广域网轮询实际节奏受 RTT 限制（约 0.4–1.5 s/次），不是内网的 150 ms。

## 7. 已知边界

- 服务器直连 Yahoo / Coinbase 不通，必须经 `TFX1_PROXY`；代理断开时行情走缓存并标 `stale`。
- 时区依赖 `zoneinfo`（Linux 自带 tzdata）；Windows 开发机无 tzdata 时走内置静态表。
- 访客定位依赖 `CF-Connecting-IP`，故必须经 Cloudflare 或 nginx 透传，不能直连 18910。

## 8. 邮件（注册验证 / 找回密码）

阿里云企业邮箱，凭据只放 systemd drop-in，不进仓库：

```ini
# /etc/systemd/system/altermater.service.d/smtp.conf   (chmod 600)
[Service]
Environment=ALTERMATER_SMTP_HOST=smtp.qiye.aliyun.com
Environment=ALTERMATER_SMTP_PORT=465
Environment=ALTERMATER_SMTP_USER=cs@meenova.cn
Environment=ALTERMATER_SMTP_PASS=***
Environment=ALTERMATER_SMTP_FROM=cs@meenova.cn
Environment=ALTERMATER_ALERT_TO=cs@meenova.cn
```

注意：`smtp.give.aliyun.com` 这类租户域名在公网解析不到（NXDOMAIN），
统一用 `smtp.qiye.aliyun.com:465` / `imap.qiye.aliyun.com:993`。

`/api/v1/auth/me` 会返回 `mail: true/false`，前端据此决定是否显示验证码输入框。

## 9. 数据库：SQLite → PostgreSQL

默认仍是 SQLite（零依赖、单机够用）。设 `ALTERMATER_DB=postgres` 即切到 PG，
两者 SQL 完全共用，方言差异由 `pgwrap.py` 收口（`?`→`%s`、自增、upsert、`lastrowid`）。

**服务器上的实际配置**（已生效）：

| 项 | 值 |
|---|---|
| 版本 | PostgreSQL 16.15 |
| 库 / 用户 | `altermater` / `altermater` |
| 密码 | 见 `/etc/systemd/system/altermater.service.d/postgres.conf`（600） |
| 依赖 | 装在 `/opt/altermater/venv`（pg8000，纯 Python） |
| ExecStart | `/opt/altermater/venv/bin/python server.py` |

迁移（幂等，可反复跑）：

```bash
cd /opt/altermater
ALTERMATER_DB=postgres ALTERMATER_PG_HOST=127.0.0.1 ALTERMATER_PG_USER=altermater \
ALTERMATER_PG_PASS='***' ALTERMATER_PG_DB=altermater \
/opt/altermater/venv/bin/python migrate_to_pg.py
```

会建表并逐表搬运 + 校正序列，最后打印「源 / 目标」行数对照。

**回滚**：删掉 `postgres.conf` 里的 `ALTERMATER_DB` 一行再 `systemctl restart` 即回到 SQLite，
`data/app.db` 一直原样保留。

### 踩过的三个坑

1. `NULLIF(rssi,'')` 在 PG 里是「整数与空串比较」，直接报错。改成 `COALESCE(?, rssi)`。
2. 一条语句失败会让整个事务进入 `aborted`，后续全部 25P02。适配层现在遇错先 rollback。
3. `SELECT id ...` 只有一列，被误判成 `INSERT ... RETURNING id` 的结果，导致 `one()` 恒返回 None。
   现在只在 INSERT 语句上做 lastrowid 提取。
### TF-X1 出厂登记和远程更新

每台新机需要在工位写入一次凭证。USB 出厂镜像与 OTA 使用同一套设备协议。服务器仅保存凭证的 SHA-256 摘要。

1. 用工位独占串口核对物理 MAC 和分区表。返修已配网设备时先备份应用、NVS 和 OTA 启动记录，并记录当前活动槽。升级应用时保留 NVS。
2. 在工位安装支持登记的固件（0.4.3 起）。运行 `python deploy/provision_device.py enroll --port COM6 --mac <MAC> --key-file <私有目录/单机文件.json>`。每台使用独立文件。私有目录限制为工位操作员可读。中断后使用原文件重试。
3. 在服务器相应发布源码目录运行 `python3 deploy/provision_device.py register --state-dir <服务实际状态目录> --mac <MAC> --fingerprint <上一步的摘要>`。确认新机经 Wi-Fi 上线。0.4.16 起，已登记的小屏会在 Wi-Fi setup 页底部显示四位大写字母，离线也能查看。小屏联网后，后台使用同一组码。首次绑定需要联网，已绑定设备的归属保持不变。
4. 发布包通过 `prepare_ota.py` 校验后，先把以 SHA-256 命名的应用文件发布到公网固件目录，随后原子切换 manifest.json。保留旧包供进行中的下载完成。为指定设备发起更新，检查新版本心跳、启动事件和设备设置。
5. 备份包含状态目录中的 `device-keys`。仅有旧版固件且已核对实物的存量设备可用 `allow-legacy` 单独登记。刷入出厂基线并写入摘要后，该 MAC 即需要凭证。新出厂设备直接执行第 2、3 步。
