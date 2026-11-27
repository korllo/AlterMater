#!/usr/bin/env bash
# AlterMater 服务器部署脚本（幂等）
# 用法：sudo bash deploy/install.sh /path/to/AlterMater
set -euo pipefail

SRC="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
APP_DIR=/opt/altermater
PORT=18910

[ -f "$SRC/backend/server.py" ] || { echo "找不到 $SRC/backend/server.py"; exit 1; }

echo "== 1/5 同步代码到 $APP_DIR =="
install -d -o lenovo -g lenovo "$APP_DIR"
if command -v rsync >/dev/null; then
  rsync -a --delete \
    --exclude '__pycache__' --exclude '*.pyc' \
    --exclude 'events.log' --exclude 'server.log' \
    "$SRC/backend/" "$APP_DIR/"
else
  cp -a "$SRC/backend/." "$APP_DIR/"
  rm -rf "$APP_DIR/__pycache__" "$APP_DIR/core/__pycache__"
fi
chown -R lenovo:lenovo "$APP_DIR"
install -d -o lenovo -g lenovo "$APP_DIR/data"

echo "== 2/5 安装 systemd 单元 =="
install -m 0644 "$SRC/deploy/altermater.service" /etc/systemd/system/altermater.service
systemctl daemon-reload
systemctl enable altermater.service >/dev/null

echo "== 3/5 安装 nginx 入口（可选） =="
if [ -f "$SRC/deploy/nginx-altermater.conf" ] && command -v nginx >/dev/null; then
  install -m 0644 "$SRC/deploy/nginx-altermater.conf" /etc/nginx/conf.d/altermater.conf
  nginx -t && systemctl reload nginx
fi

echo "== 每日备份 =="
install -m 0755 "$SRC/deploy/altermater-backup.sh" /usr/local/bin/altermater-backup.sh
install -m 0644 "$SRC/deploy/altermater-backup.service" /etc/systemd/system/altermater-backup.service
install -m 0644 "$SRC/deploy/altermater-backup.timer"   /etc/systemd/system/altermater-backup.timer
systemctl daemon-reload
systemctl enable --now altermater-backup.timer >/dev/null

echo "== 4/5 启动服务 =="
systemctl restart altermater.service
sleep 2
systemctl --no-pager --lines=8 status altermater.service || true

echo "== 5/5 健康检查 =="
for i in 1 2 3 4 5; do
  if curl -fsS "http://127.0.0.1:$PORT/api/v1/health"; then echo; exit 0; fi
  sleep 2
done
echo "健康检查失败，查看: journalctl -u altermater -n 50 --no-pager"
exit 1
