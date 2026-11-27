# Cloudflare 正式域名接入（交给有 Cloudflare 权限的账号执行）

**目标域名**：`altermater.spotairpod.com`
**回源**：`http://127.0.0.1:18910`（与 cloudflared 同机）
**现状**：服务器上已有 `office-cloudflared`、`agent-terminal-web` 两条隧道在跑，
分别服务 `az.` / `ads.` / `terminal.` 三个子域 —— **不要动它们**。

本机没有 Cloudflare 登录态，所以这一步需要能登录 Cloudflare 的账号（ChatGPT）执行，
只需交回一个 Token，其余我在服务器上一条命令完成。

---

## 一、提示词（原样复制给 ChatGPT）

```text
You are operating my Cloudflare account. I need ONE new named Cloudflare Tunnel
plus a DNS record, for a self-hosted app. Do not modify anything else.

Hard constraints:
- Zone: spotairpod.com (already in this account). Use it.
- Create subdomain: altermater.spotairpod.com
- Do NOT touch these existing records/services: az.spotairpod.com, ads.spotairpod.com,
  terminal.spotairpod.com, and the tunnels named "office-cloudflared" and
  "agent-terminal-web". They are production.
- The origin is on the same host as the connector: http://127.0.0.1:18910 (plain HTTP,
  HTTP/1.1, no websockets). It is a Python service.
- The site must be PUBLIC (no Cloudflare Access / no service token). End users and
  IoT devices connect to it directly.

Steps:
1. Zero Trust dashboard -> Networks -> Tunnels -> Create a tunnel -> Cloudflared.
   Name it exactly: altermater
   Copy the connector token (the long string starting with eyJ). Do not install
   anything, do not run any command.
2. Inside that tunnel -> Public Hostname -> Add a public hostname:
   Subdomain: altermater
   Domain: spotairpod.com
   Path: (empty)
   Service Type: HTTP
   URL: 127.0.0.1:18910
   Additional application settings: leave everything default (no Access, no
   header modification, no TLS settings).
3. Verify a proxied (orange cloud) CNAME exists for altermater.spotairpod.com
   pointing to <TUNNEL_ID>.cfargotunnel.com.
4. Zone SSL/TLS mode must stay "Full" (never "Flexible"). Always Use HTTPS: ON.
   Rocket Loader: OFF. Do not enable anything under Speed that rewrites HTML.

Reply with exactly these four lines, nothing else:
DOMAIN=altermater.spotairpod.com
TUNNEL_NAME=altermater
TUNNEL_ID=<the uuid>
TUNNEL_TOKEN=<the eyJ... string>
```

## 二、拿到 Token 后我执行（一条命令）

```bash
sudo bash /tmp/deploy/tunnel-install.sh '<TUNNEL_TOKEN>'
```

脚本会：装 cloudflared（复用服务器上已有的 2026.9.0 二进制）→ 停掉临时快速隧道
→ `cloudflared service install <token>` → 强制 `--protocol http2`（该网络 QUIC 不稳）
→ 重启并打印连接状态 → 回源健康检查。

## 三、验收

```bash
curl -I  https://altermater.spotairpod.com/               # 200, server: cloudflare
curl -s  https://altermater.spotairpod.com/api/v1/health   # {"ok": true, ...}
curl -s -o /dev/null -w '%{http_code}\n' https://altermater.spotairpod.com/admin/
```

浏览器打开 `https://altermater.spotairpod.com/admin/` → 商家后台（证书由 Cloudflare 签发）。

## 四、备选：如果我拿到 API Token

需要 `Account: Cloudflare Tunnel:Edit` + `Zone: DNS:Edit`，全自动建隧道与解析：

```bash
curl -s -X POST "https://api.cloudflare.com/client/v4/accounts/$ACCOUNT_ID/cfd_tunnel" \
  -H "Authorization: Bearer $CF_API_TOKEN" -H "Content-Type: application/json" \
  -d '{"name":"altermater","config_src":"cloudflare"}'
```

## 五、当前临时地址（可用，但会失效）

`https://fathers-wagner-moss-trackback.trycloudflare.com`
—— 快速隧道，进程重启即失效，仅用于今天验收。正式域名接上后我会停掉它。
