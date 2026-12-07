#!/usr/bin/env bash
# AlterMater 服务器部署脚本（幂等）
# 用法：sudo bash deploy/install.sh /path/to/AlterMater
set -euo pipefail

SRC="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
APP_DIR=/opt/altermater
PORT=18910

[ -f "$SRC/backend/server.py" ] || { echo "找不到 $SRC/backend/server.py"; exit 1; }

# Check the native renderer and English voice before modifying the application.
if ! python3 "$SRC/backend/core/voice.py" --worker <<< 'Alert preview.' >/dev/null; then
  echo 'Install eSpeak NG 1.52+ (libespeak-ng1 and espeak-ng-data) for offline alert speech.' >&2
  exit 1
fi

echo "== 1/5 同步代码到 $APP_DIR =="
install -d -o lenovo -g lenovo "$APP_DIR"
install -d -o lenovo -g lenovo "$APP_DIR/data" "$APP_DIR/core"
bash "$SRC/deploy/install-code.sh" "$SRC/backend" "$APP_DIR"
if [[ ! -x "$APP_DIR/venv/bin/python" ]]; then
  [[ ! -e "$APP_DIR/venv" ]] || { echo '现有 venv 无法使用，请先修复'; exit 1; }
  runuser -u lenovo -- python3 -m venv "$APP_DIR/venv"
fi
if ! runuser -u lenovo -- "$APP_DIR/venv/bin/python" -c 'import pg8000' 2>/dev/null; then
  runuser -u lenovo -- "$APP_DIR/venv/bin/python" -m pip install pg8000
fi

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
install -m 0644 "$SRC/deploy/altermater_backup.py" /usr/local/bin/altermater_backup.py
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
