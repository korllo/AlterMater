#!/usr/bin/env bash
# 仅安装应用代码和网页资源，保留服务生成的文件和独立发布的 OTA。
set -euo pipefail
src=${1:?backend directory}
app=$(realpath -m "${2:?application directory}")
[[ -f "$src/server.py" && -d "$src/core" && -d "$src/web" ]]
cd "$src"
{
  find . -maxdepth 1 -type f -name '*.py' -print0 &&
  find core -type f -name '*.py' -print0 &&
  find web -path web/firmware -prune -o -type f \( -name '*.html' -o -name '*.js' -o -name '*.css' -o -name '*.svg' -o -name '*.png' -o -name '*.ico' \) -print0
} | while IFS= read -r -d '' path; do
  install -D -m 0644 -- "$path" "$app/${path#./}"
done
