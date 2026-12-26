#!/usr/bin/env bash
# 下载方命令行客户端（AI / 脚本使用）
#
#   ./client.sh http://服务器IP:9191 list              # 列出允许下载的文件
#   ./client.sh http://服务器IP:9191 all ./downloads   # 全部下载，支持断点续传
#
# 也可以直接用 curl：
#   curl -s http://IP:9191/api/files
#   curl -O -C - http://IP:9191/d/<token>
set -euo pipefail
BASE="${1:-http://127.0.0.1:9191}"; BASE="${BASE%/}"
ACTION="${2:-list}"
DEST="${3:-./downloads}"

JSON="$(curl -fsS --max-time 20 "$BASE/api/files")" || { echo "无法连接 $BASE"; exit 1; }

case "$ACTION" in
    list)
        echo "$JSON" | python3 -c '
import json,sys
d=json.load(sys.stdin)
print("可下载文件 %d 个（服务器：%s）" % (d["count"], d["server"]))
print("-"*66)
for f in d["files"]:
    print("%-30s %10s  %s" % (f["name"][:30], f["size_human"], f["path"]))
    print("    %s%s" % ("", f["absolute_url"]))
'
        ;;
    all|get)
        mkdir -p "$DEST"
        TMP="$(mktemp)"
        echo "$JSON" | python3 -c '
import json,sys
for f in json.load(sys.stdin)["files"]:
    print("%s\t%s\t%d" % (f["url"], f["name"], f["size"]))
' > "$TMP"
        while IFS=$'\t' read -r url name size; do
            [ -z "$url" ] && continue
            target="$DEST/$name"
            if [ -f "$target" ] && [ "$(stat -c%s "$target" 2>/dev/null || echo 0)" -eq "$size" ]; then
                echo "跳过（已完整）: $name"
                continue
            fi
            echo "下载: $name ($size 字节)"
            curl -fL -C - --retry 3 --retry-delay 2 -o "$target" "$BASE$url" || \
                echo "  ! 下载中断，可重新运行本命令续传"
        done < "$TMP"
        rm -f "$TMP"
        echo "完成，文件在 $DEST"
        ;;
    *)
        echo "用法: $0 <服务器地址> [list|all] [下载目录]"; exit 1;;
esac
