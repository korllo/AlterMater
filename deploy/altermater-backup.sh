#!/usr/bin/env bash
# 定时器在独立单元运行，从服务进程读取实际使用的账号库配置。
set -euo pipefail
pid=$(systemctl show --property MainPID --value altermater.service)
[[ "$pid" =~ ^[1-9][0-9]*$ ]] || { echo '无法确定运行服务的数据库配置，备份中止' >&2; exit 1; }
exec python3 "$(dirname "$0")/altermater_backup.py" backup --service-pid "$pid" "$@"
