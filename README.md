# nas-bridge —— NAS 只读文件下载桥

一个跑在 NAS 上的单文件 HTTP 下载桥：用管理端（内置网页 / 安卓 App）从 NAS 文件树里勾选要分享的文件，
生成本地链接或临时链接；外部通过链接下载，**全程只读**，支持 Range 断点续传与下载日志。

- 服务端零第三方依赖：`server/server.py` 只用 Python 3 标准库，监听 `9191`
- 只读挂载 NAS 共享目录：容器根文件系统 `read_only`，进程无法改动 NAS 文件
- 白名单机制：只有管理端勾选（白名单）的文件才会出现在 `/api/files` 与可下载链接中
- 临时链接：可按时长 / 使用次数失效，可撤销
- 两种形态：`start.sh` 直接跑，或 `docker compose up -d --build` 一键部署
- 管理端：网页（`server/static/`）与安卓 App（`NAS下载管理.apk`，WebView 封装同一页面）

## 快速开始

### 方式一：Docker（推荐）

```bash
# 在 nas-bridge 目录
docker compose up -d --build        # 或 sh docker-deploy.sh 自动探测共享目录
docker logs nas-bridge              # 首次启动会打印自动生成的管理口令 ADMIN_TOKEN
```

默认只读挂载：`${NAS_SHARE:-./files}:/data:ro`；要分享的目录用 `NAS_SHARE` 环境变量指定，例如：

```bash
NAS_SHARE=/vol1/1000/share docker compose up -d --build
```

打开 `http://<NAS_IP>:9191/`，输入管理口令，在左侧文件树勾选允许下载的文件/目录即可。

### 方式二：直接运行

```bash
NAS_ROOT=/path/to/share PORT=9191 ADMIN_TOKEN=你的口令 ./start.sh
# 或由 server 目录直接启动
python3 server/server.py
```

首次启动未设置 `ADMIN_TOKEN` 时会随机生成口令并打印。

## 下载方用法

```bash
# 列出当前允许下载的文件（含大小、路径、绝对链接）
./client.sh http://<服务器IP>:9191 list

# 全部下载到本地目录（支持断点续传：中断后重跑会跳过已完成文件）
./client.sh http://<服务器IP>:9191 all ./downloads

# 也可直接用 curl
curl -s http://<服务器IP>:9191/api/files
curl -O -C - http://<服务器IP>:9191/d/<token>
```

## API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/` | 管理端网页 |
| GET | `/api/health` | 健康检查（公开） |
| GET | `/api/files` | 可下载文件清单（公开，给下载方用） |
| GET | `/d/<token>` | 下载文件（支持 Range 断点续传） |
| GET | `/api/state` | 文件树 + 白名单 + 链接 + 日志（需管理口令） |
| POST | `/api/allow` | 加入白名单 `{"path": "相对路径"}` |
| POST | `/api/deny` | 移出白名单 `{"path": "相对路径"}` |
| POST | `/api/token` | 生成临时链接 `{"path": "...", "hours": 24, "uses": 5}` |
| POST | `/api/revoke` | 撤销临时链接 |
| POST | `/api/root` | 修改文件根目录 `{"root": "/vol1/share"}` |
| GET | `/api/log` | 下载日志（需管理口令） |

管理口令通过请求头 `X-Admin-Token` 传递（也支持 `?token=` 查询参数）。

## 目录

```
server/server.py        服务端单文件（标准库实现，含管理页静态资源服务）
server/static/          管理端网页（index.html / app.js / style.css / sw.js ...）
android/                安卓管理端（WebView 壳 + 命令行构建脚本 build-apk.sh）
NAS下载管理.apk          已构建的安卓管理端安装包
client.sh               下载方命令行客户端
start.sh                非 Docker 启动脚本
docker-compose.yml      Docker 部署（只读根文件系统 + 只读 NAS 挂载）
docker-deploy.sh        NAS 上一键部署（自动探测共享目录、离线镜像优先）
管理端预览.png          管理端界面预览
```

## 构建安卓端（可选）

需要 Android SDK：`platforms;android-34` + `build-tools;34.0.0`，然后：

```sh
sh android/build-apk.sh
```

脚本用 `aapt2` / `d8` / `zipalign` / `apksigner` 纯命令行出包，依赖系统 Python 3 与 Pillow 生成图标。

## 安全提示

- 默认明文 HTTP，只适合内网；暴露公网请在前面加 HTTPS 反向代理，并可只监听 `127.0.0.1:9191`
- 管理口令请妥善保管；`docker logs` 仅在首次自动生成时显示一次
- 只读挂载 + 白名单是设计前提，请勿改回读写挂载

## 许可

MIT License，详见 [LICENSE](LICENSE)。
