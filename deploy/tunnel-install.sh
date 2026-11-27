#!/usr/bin/env bash
# AlterMater Cloudflare 命名隧道一键接入
# 用法：sudo bash deploy/tunnel-install.sh <TUNNEL_TOKEN>
# 前提：Cloudflare 侧已建好隧道，Public Hostname -> http://127.0.0.1:18910
set -euo pipefail

TOKEN="${1:-}"
[ -n "$TOKEN" ] || { echo "缺少隧道 Token"; echo "用法: sudo bash $0 <TUNNEL_TOKEN>"; exit 1; }
case "$TOKEN" in eyJ*) ;; *) echo "Token 形状不对，应以 eyJ 开头"; exit 1;; esac

echo "== 1/5 安装 cloudflared =="
if ! command -v cloudflared >/dev/null; then
  if [ -x /usr/local/lib/office-cloudflared/cloudflared-2026.9.0 ]; then
    install -m 0755 /usr/local/lib/office-cloudflared/cloudflared-2026.9.0 /usr/local/bin/cloudflared
  else
    curl -fsSL -o /tmp/cloudflared \
      https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64
    install -m 0755 /tmp/cloudflared /usr/local/bin/cloudflared
  fi
fi
cloudflared --version

echo "== 2/5 停掉临时快速隧道 =="
systemctl stop altermater-quicktunnel.service 2>/dev/null || true

echo "== 3/5 写入 Token 与 systemd 单元 =="
install -d -m 0700 /etc/cloudflared
printf '%s' "$TOKEN" > /etc/cloudflared/token
chmod 600 /etc/cloudflared/token

# 官方 service install 会生成 --token-file 版单元；这里统一覆写为可用的形式。
# 该网络 QUIC 到 region2 不稳定，强制 HTTP/2。
cat > /etc/systemd/system/cloudflared.service <<'UNIT'
[Unit]
Description=Cloudflare Tunnel client (AlterMater)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
TimeoutStartSec=60
ExecStart=/usr/local/bin/cloudflared --no-autoupdate --protocol http2 --loglevel info tunnel run --token-file /etc/cloudflared/token
Restart=on-failure
RestartSec=5s
LimitNOFILE=65536

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable cloudflared.service >/dev/null 2>&1 || true

echo "== 4/5 启动 =="
systemctl restart cloudflared.service
for i in $(seq 1 15); do
  if journalctl -u cloudflared --since "-40 seconds" --no-pager 2>/dev/null | grep -q "Registered tunnel connection"; then
    echo "隧道已注册连接"
    break
  fi
  sleep 2
done
systemctl --no-pager -l status cloudflared.service | head -8

echo "== 5/5 校验 =="
journalctl -u cloudflared -n 60 --no-pager | grep -E "Registered tunnel connection|ERR" | tail -4 || true
echo -n "回源健康检查: "
curl -fsS http://127.0.0.1:18910/api/v1/health && echo
echo "公网验证: curl -I https://altermater.spotairpod.com/"
