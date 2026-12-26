#!/usr/bin/env bash
# 在 NAS / 服务器上启动 9191 下载器
#
#   ./start.sh                                   # 默认根目录 ./files，随机生成管理口令
#   NAS_ROOT=/vol1/1000/share ADMIN_TOKEN=自定义口令 ./start.sh
#   PORT=9191 NAS_ROOT=/vol1/share ./start.sh
#
# 首次启动会打印管理口令并写入 server/config.json，请妥善保管。
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
export NAS_ROOT="${NAS_ROOT:-$HERE/files}"
export PORT="${PORT:-9191}"
mkdir -p "$NAS_ROOT"
cd "$HERE/server"
if [ -z "${ADMIN_TOKEN:-}" ]; then
    echo "提示：未设置 ADMIN_TOKEN，将自动生成随机管理口令（下面会打印）。"
else
    export ADMIN_TOKEN
fi
exec python3 server.py
