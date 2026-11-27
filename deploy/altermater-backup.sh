#!/usr/bin/env bash
# AlterMater 每日备份：应用目录 + 账号库 + 设备状态，保留 14 份
set -euo pipefail

DEST=/var/backups/altermater
KEEP=14
mkdir -p "$DEST"

ts=$(date +%F-%H%M)
tar czf "$DEST/altermater-$ts.tgz" \
  --exclude='__pycache__' --exclude='*.pyc' \
  -C /opt altermater
chmod 600 "$DEST/altermater-$ts.tgz"

ls -1t "$DEST"/altermater-*.tgz | tail -n +$((KEEP + 1)) | xargs -r rm -f
echo "[backup] $DEST/altermater-$ts.tgz ($(du -h "$DEST/altermater-$ts.tgz" | cut -f1))"
