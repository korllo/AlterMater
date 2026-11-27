#!/usr/bin/env bash
# AlterMater Cloudflare 命名隧道一键接入
# 用法：sudo bash deploy/tunnel-install.sh <TUNNEL_TOKEN>
# 前提：Cloudflare 侧已建好隧道并配置 Public Hostname -> http://127.0.0.1:18910
set -euo pipefail

TOKEN="${1:-}"
[ -n "$TOKEN" ] || { echo "缺少隧道 Token"; echo "用法: sudo bash $0 <TUNNEL_TOKEN>"; exit 1; }
case "$TOKEN" in eyJ*) ;; *) echo "Token 形状不对，应以 eyJ 开头"; exit 1;; esac

echo "== 1/4 安装 cloudflared =="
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

echo "== 2/4 停掉临时快速隧道（若在跑） =="
systemctl stop altermater-quicktunnel.service 2>/dev/null || true

echo "== 3/4 注册为系统服务 =="
cloudflared service install "$TOKEN"
systemctl enable cloudflared.service >/dev/null 2>&1 || true
# 该网络 QUIC 不稳，强制走 HTTP/2
if ! grep -q -- '--protocol http2' /etc/systemd/system/cloudflared.service; then
  sed -i 's|--token |--protocol http2 --token |' /etc/systemd/system/cloudflared.service
  systemctl daemon-reload
fi
systemctl restart cloudflared.service
sleep 6
systemctl --no-pager -l status cloudflared.service | head -8

echo "== 4/4 校验 =="
journalctl -u cloudflared -n 40 --no-pager | grep -E 'Registered tunnel connection|ERR' | tail -4 || true
echo "本机回源："
curl -fsS http://127.0.0.1:18910/api/v1/health && echo
echo "如需验证公网域名：curl -I https://<你的域名>/"
