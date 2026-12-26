FROM python:3.11-alpine

LABEL org.opencontainers.image.title="nas-bridge" \
      org.opencontainers.image.description="NAS 白名单下载器 + 管理端" \
      org.opencontainers.image.version="1.0"

# 所有可变状态都写到 /config（外部卷），容器根文件系统保持只读
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Shanghai \
    NAS_ROOT=/data \
    PORT=9191 \
    NAS_BRIDGE_CONFIG=/config/config.json \
    NAS_BRIDGE_LOG=/config/downloads.log

WORKDIR /app
COPY server/ /app/
RUN mkdir -p /data /config

VOLUME ["/data", "/config"]
EXPOSE 9191

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python3 -c "import os,sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','9191')+'/api/health',timeout=3).status==200 else 1)"

CMD ["python3", "/app/server.py"]
