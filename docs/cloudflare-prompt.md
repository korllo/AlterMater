# Cloudflare 隧道接入（交给有 Cloudflare 权限的账号执行）

本机没有 Cloudflare 登录态。下面的提示词直接复制给能登录 Cloudflare 的助手（ChatGPT），
拿回 **隧道 Token** 与**域名**，剩下的在服务器上一条命令完成。

---

## 一、我需要什么（回执格式）

让 Cloudflare 侧按这个格式回给你，别多别少：

```
DOMAIN=altermater.<你的根域名>
TUNNEL_NAME=altermater
TUNNEL_ID=<uuid>
TUNNEL_TOKEN=eyJhIjoi...(很长的一整串)
```

## 二、提示词（原样复制）

```text
You are operating my Cloudflare account. I need a named Cloudflare Tunnel that
exposes a self-hosted HTTP service on my Ubuntu server, plus a DNS record and
automatic HTTPS. Do NOT change any other DNS records, zones, or existing tunnels.

Context:
- The service runs on the same machine as cloudflared, at http://127.0.0.1:18910
- It is a plain HTTP app (Python http.server). No websockets required, but HTTP/1.1.
- I want the public hostname: altermater.<my-root-domain>
  If I already own a zone in this account, use it and tell me which one you picked.
  Prefer a subdomain; never touch the apex record.

Steps:
1. Go to Zero Trust dashboard -> Networks -> Tunnels -> Create a tunnel.
   Choose "Cloudflared" connector, name it "altermater".
   Copy the connector token (the long eyJ... string). Do not install anything.
2. In that tunnel, add a Public Hostname:
   - Subdomain: altermater
   - Domain: <root domain you picked>
   - Service type: HTTP
   - URL: 127.0.0.1:18910
   - Leave TLS/HTTP settings default. Enable "No TLS Verify" OFF.
3. Confirm the DNS CNAME for altermater.<root> now points to
   <TUNNEL_ID>.cfargotunnel.com (proxied / orange cloud ON).
4. Set SSL/TLS encryption mode for the zone to "Full" (not Flexible).
   Leave Always Use HTTPS ON. Do not enable Rocket Loader.
5. Do not create Access policies / service tokens; the site must be publicly
   reachable so end users and IoT devices can connect.

Report back exactly this, nothing else:
DOMAIN=...
TUNNEL_NAME=altermater
TUNNEL_ID=...
TUNNEL_TOKEN=...
```

## 三、拿到 Token 后我这边执行

```bash
# 1. 安装 cloudflared（若未安装）
curl -fsSL -o /tmp/cloudflared \
  https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64
sudo install -m 0755 /tmp/cloudflared /usr/local/bin/cloudflared

# 2. 用 Token 注册为系统服务（Token 即配置，无需 config.yml）
sudo cloudflared service install <TUNNEL_TOKEN>

# 3. 校验
sudo systemctl status cloudflared
curl -I https://altermater.<域名>/
```

`cloudflared service install <token>` 会写 `/etc/systemd/system/cloudflared.service`
并开机自启；隧道配置在 Cloudflare 侧，改 hostname 不用动服务器。

## 四、验收

| 检查 | 期望 |
|---|---|
| `curl -I https://<域名>/` | `HTTP/2 200`，`server: cloudflare` |
| `curl https://<域名>/api/v1/health` | `{"ok": true, "service": "altermater", ...}` |
| 浏览器打开 `https://<域名>/admin/` | 商家后台正常，证书由 Cloudflare 签发 |
| 设备 `device/sync` | 走 443，无需在固件里信任自签证书 |

## 五、如果不给 Token（备选：API 直连）

有 Account API Token 时也可以全自动，我这边执行：

```bash
# 创建隧道
curl -s -X POST "https://api.cloudflare.com/client/v4/accounts/$ACCOUNT_ID/cfd_tunnel" \
  -H "Authorization: Bearer $CF_API_TOKEN" -H "Content-Type: application/json" \
  -d '{"name":"altermater","config_src":"cloudflare"}'
# 解析 CNAME 到 <TUNNEL_ID>.cfargotunnel.com
```

需要 `Account:Cloudflare Tunnel:Edit` + `Zone:DNS:Edit` 两个权限。
