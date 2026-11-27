# Cloudflare 隧道接入记录（已完成）

**状态：已上线** <https://altermater.spotairpod.com/>

| 项 | 值 |
|---|---|
| 域名 | altermater.spotairpod.com（区域 spotairpod.com） |
| 隧道名 | altermater |
| TUNNEL_ID | 7d3118ca-eaed-4f9e-bc26-75df347f9d49 |
| 账号 ID | 2c49255799c65d8f36815953f5ff0afa |
| 回源 | http://127.0.0.1:18910 |
| 证书 | Let's Encrypt，Cloudflare 自动签发（`CN=spotairpod.com` 通配） |
| 协议 | HTTP/2（QUIC 在该网络不稳定） |

服务器上：`/etc/cloudflared/token` 存 Token（600），`cloudflared.service` 由
`deploy/tunnel-install.sh` 生成，`Restart=on-failure`。

---

## 踩过的两个坑（复现时会遇到）

1. **Token 必须用文本传输**。截图里长串折成三行，转写必然错字符，症状是
   `ERR Register tunnel error: Unauthorized: Invalid tunnel secret`。
   Token 解出来是 `{"a":账号,"t":隧道ID,"s":密钥}`，账号和隧道 ID 往往都对、
   只有 `s` 错 —— 看到这个报错先怀疑字符转录，别怀疑配置。
2. **必须强制 `--protocol http2`**。该机房到 `region2.v2.argotunnel.com` 的 QUIC
   反复 `datagram manager error: timeout`，表现为 Cloudflare 返回 **Error 1033**。
   `cloudflared service install` 默认用 notify 型单元且 `TimeoutStartSec=15`，
   会被 precheck 拖超时；脚本改成 `Type=simple` + `TimeoutStartSec=60` + `--protocol http2`。

## 验收命令

```bash
curl -I  https://altermater.spotairpod.com/                    # 200 + server: cloudflare
curl -s  https://altermater.spotairpod.com/api/v1/health        # {"ok": true,...}
curl -s -o /dev/null -w '%{http_code}\n' https://altermater.spotairpod.com/admin/
```

⚠️ 本机沙箱默认走 `https_proxy=127.0.0.1:7812`，测该域名会因为本地代理握手失败报
`code=000`，加 `--noproxy '*'` 或直接在服务器上测。

## 换域名 / 加主机名

隧道是 dashboard 托管（`config_src=cloudflare`），改 hostname 在
Zero Trust → Networks → Tunnels → altermater → Public Hostname 里改，服务器不用动。
若拿到新 Token，直接 `sudo bash deploy/tunnel-install.sh '<NEW_TOKEN>'`。
