#!/bin/sh
# nas-bridge Docker 一键部署（在 NAS 上、本文件所在目录执行）
# 用法：
#   sh docker-deploy.sh                       # 自动探测共享目录
#   NAS_SHARE=/vol1/1000/共享 sh docker-deploy.sh
set -e
cd "$(dirname "$0")"

command -v docker >/dev/null 2>&1 || { echo "错误：未找到 docker"; exit 1; }
# 当前用户若不在 docker 组（常见于飞牛 NAS 普通管理员），自动改用 sudo
if docker info >/dev/null 2>&1; then
  SUDO=""
else
  echo ">> 当前用户无法直接访问 Docker，将使用 sudo（可能需要输入本机密码）"
  SUDO="sudo "
fi
if $SUDO docker compose version >/dev/null 2>&1; then
  DC="$SUDO docker compose"
elif $SUDO docker-compose --version >/dev/null 2>&1; then
  DC="$SUDO docker-compose"
else
  echo "错误：未找到 docker compose"; exit 1
fi

# 1) 优先载入随包附带的离线镜像（NAS 拉不到 Docker Hub 时用）
NO_BUILD=""
IMG_TAR=""
if [ -f nas-bridge-image.tar.gz ]; then
  IMG_TAR=nas-bridge-image.tar.gz
elif [ -f nas-bridge-image.tar ]; then
  IMG_TAR=nas-bridge-image.tar
fi
if [ -n "$IMG_TAR" ]; then
  echo ">> 载入离线镜像 $IMG_TAR"
  case "$IMG_TAR" in
    *.gz) gunzip -c "$IMG_TAR" | $SUDO docker load ;;
    *)    $SUDO docker load -i "$IMG_TAR" ;;
  esac
  NO_BUILD=1
fi

# 2) 确定要共享的 NAS 目录
if [ -z "$NAS_SHARE" ]; then
  for d in /vol1/1000/share /vol1/share /volume1/share /mnt/share /share; do
    if [ -d "$d" ]; then NAS_SHARE="$d"; break; fi
  done
fi
: "${NAS_SHARE:=./files}"
mkdir -p "$NAS_SHARE" ./config
export NAS_SHARE
echo ">> NAS 共享目录: $NAS_SHARE （只读挂载到容器 /data）"
echo "   如需更换：NAS_SHARE=/你的/目录 sh docker-deploy.sh 后执行 docker compose up -d"

# 3) 启动
if [ -n "$NO_BUILD" ]; then
  $DC up -d --no-build
else
  $DC up -d --build
fi

# 4) 等待健康检查
i=0
while [ "$i" -lt 20 ]; do
  if curl -fsS http://127.0.0.1:9191/api/health >/dev/null 2>&1; then break; fi
  i=$((i + 1)); sleep 1
done

echo
echo ">> 容器状态"
$DC ps
echo
echo ">> 管理口令（安卓 APP 里要填）"
if command -v python3 >/dev/null 2>&1 && [ -f ./config/config.json ]; then
  python3 -c "import json; print(json.load(open('config/config.json'))['admin_token'])" 2>/dev/null \
    || $SUDO docker logs nas-bridge 2>&1 | grep -m1 "管理口令"
else
  $SUDO docker logs nas-bridge 2>&1 | grep -m1 "管理口令"
fi

IP=$(hostname -I 2>/dev/null | awk '{print $1}')
[ -z "$IP" ] && IP="<NAS的IP>"
echo
echo ">> 管理页面 : http://$IP:9191/"
echo ">> 下载清单 : http://$IP:9191/api/files"
echo ">> 查看日志 : $DC logs -f nas-bridge"
echo ">> 停止服务 : $DC down"
