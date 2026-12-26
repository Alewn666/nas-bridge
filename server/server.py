#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
nas-bridge 下载器 —— 单文件、零第三方依赖、监听 9191。

用途：
  在 NAS（或任意能读到 NAS 文件的机器）上跑一个 HTTP 服务，
  由管理端（网页 / 安卓 APP）勾选"允许下载哪些文件"，
  外部（例如 AI 助手）通过 /api/files 拿到清单和链接后按需下载。

启动：
  python3 server.py
  NAS_ROOT=/vol1/share ADMIN_TOKEN=你的口令 PORT=9191 python3 server.py

接口：
  GET  /                      管理端页面
  GET  /api/health            健康检查（公开）
  GET  /api/files             可下载文件清单（公开，给下载方用）
  GET  /d/<token>             下载文件（支持 Range 断点续传）
  GET  /api/state             管理端：文件树 + 白名单 + 链接 + 日志（需管理口令）
  POST /api/allow             加入白名单       {"path": "相对路径"}
  POST /api/deny              移出白名单       {"path": "相对路径"}
  POST /api/token             生成临时链接     {"path": "...", "hours": 24, "uses": 5}
  POST /api/root              修改文件根目录   {"root": "/vol1/share"}
  GET  /api/log               下载日志（需管理口令）

管理口令通过请求头 X-Admin-Token 传递（也支持 ?token= 查询参数）。
"""

import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import shutil
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

BASE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(BASE, "static")
CONFIG_PATH = os.environ.get("NAS_BRIDGE_CONFIG", os.path.join(BASE, "config.json"))
LOG_PATH = os.environ.get("NAS_BRIDGE_LOG", os.path.join(BASE, "downloads.log"))
DEFAULT_PORT = 9191
CHUNK = 256 * 1024
VERSION = "1.0"

LOCK = threading.RLock()


# ---------------------------------------------------------------- 配置
def save_config(cfg):
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)


def load_config():
    cfg = {}
    if os.path.isfile(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except (ValueError, OSError):
            cfg = {}

    changed = False
    if not cfg.get("root"):
        cfg["root"] = os.environ.get("NAS_ROOT") or os.path.join(BASE, "..", "files")
        changed = True
    if not cfg.get("admin_token"):
        cfg["admin_token"] = os.environ.get("ADMIN_TOKEN") or secrets.token_urlsafe(18)
        changed = True
    if not cfg.get("secret"):
        cfg["secret"] = secrets.token_urlsafe(32)
        changed = True
    if "allowed" not in cfg:
        cfg["allowed"] = []
        changed = True
    if "tokens" not in cfg:
        cfg["tokens"] = {}
        changed = True

    cfg["root"] = os.path.realpath(cfg["root"])
    cfg["port"] = int(os.environ.get("PORT", cfg.get("port", DEFAULT_PORT)))
    os.makedirs(cfg["root"], exist_ok=True)
    if changed:
        save_config(cfg)
    return cfg


CFG = load_config()


# ---------------------------------------------------------------- 工具
def resolve_rel(rel):
    """把相对路径安全地解析为绝对路径；越界返回 None。"""
    if not isinstance(rel, str) or not rel:
        return None
    rel = rel.replace("\\", "/").lstrip("/")
    if "\x00" in rel:
        return None
    root = os.path.realpath(CFG["root"])
    full = os.path.realpath(os.path.join(root, rel))
    if full != root and not full.startswith(root + os.sep):
        return None
    return full


def scan_files(limit=3000):
    """列出根目录下的文件（最多 3 层深），供管理端勾选。"""
    root = os.path.realpath(CFG["root"])
    out = []
    if not os.path.isdir(root):
        return out
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        depth = 0 if rel_dir == "." else rel_dir.count(os.sep) + 1
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        if depth >= 3:
            dirnames[:] = []
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            full = os.path.join(dirpath, name)
            try:
                st = os.stat(full)
            except OSError:
                continue
            if not os.path.isfile(full):
                continue
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            out.append({"path": rel, "size": st.st_size, "mtime": int(st.st_mtime)})
            if len(out) >= limit:
                return out
    return out


def stable_token(rel):
    """给白名单文件分配一个稳定的长期下载令牌，写回配置。"""
    tokens = CFG.setdefault("tokens", {})
    for tok, ent in tokens.items():
        if ent.get("path") == rel and ent.get("kind") == "stable":
            return tok
    tok = secrets.token_urlsafe(18)
    tokens[tok] = {
        "path": rel,
        "kind": "stable",
        "expires": 0,
        "uses": 0,
        "max_uses": 0,
        "created": int(time.time()),
    }
    return tok


def ensure_stable_tokens():
    """保证每个白名单文件都有长期链接，方便下载方一次拿到全部地址。"""
    with LOCK:
        changed = False
        for rel in CFG["allowed"]:
            before = len(CFG["tokens"])
            stable_token(rel)
            if len(CFG["tokens"]) != before:
                changed = True
        # 清掉已移出白名单的稳定令牌
        for tok in list(CFG["tokens"]):
            ent = CFG["tokens"][tok]
            if ent.get("kind") == "stable" and ent.get("path") not in CFG["allowed"]:
                del CFG["tokens"][tok]
                changed = True
        if changed:
            save_config(CFG)


def write_log(entry):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def read_log(limit=100):
    if not os.path.isfile(LOG_PATH):
        return []
    try:
        with open(LOG_PATH, "r", encoding="utf-8") as f:
            lines = f.readlines()[-limit:]
        return [json.loads(x) for x in lines if x.strip()]
    except (OSError, ValueError):
        return []


def human_size(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return "%.1f %s" % (n, unit) if unit != "B" else "%d B" % n
        n /= 1024.0


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "nas-bridge/" + VERSION

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (datetime.now().strftime("%H:%M:%S"), fmt % args))

    # ---- 基础响应 ----
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Admin-Token, Range")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Expose-Headers", "Content-Range, Content-Length, Content-Disposition")

    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _text(self, body, ctype="text/plain; charset=utf-8", status=200, cache="no-cache"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self._cors()
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _admin_ok(self, query):
        supplied = self.headers.get("X-Admin-Token") or query.get("token", [""])[0]
        expected = CFG["admin_token"]
        return bool(supplied) and hmac.compare_digest(str(supplied), str(expected))

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return {}
        if n <= 0 or n > 1024 * 1024:
            return {}
        raw = self.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}

    # ---- 路由 ----
    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)

        if path == "/api/health":
            return self._json({"ok": True, "version": VERSION, "time": int(time.time())})

        if path == "/api/files":
            return self._public_files()

        if path.startswith("/d/"):
            return self._download(path[3:], head_only=(self.command == "HEAD"))

        if path == "/api/state":
            if not self._admin_ok(query):
                return self._json({"error": "管理口令错误"}, 401)
            return self._json(self._state())

        if path == "/api/log":
            if not self._admin_ok(query):
                return self._json({"error": "管理口令错误"}, 401)
            return self._json({"log": read_log()})

        return self._static(path)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        if not self._admin_ok(query):
            return self._json({"error": "管理口令错误"}, 401)
        body = self._body()

        if path == "/api/allow":
            rel = body.get("path", "")
            full = resolve_rel(rel)
            if not full or not os.path.isfile(full):
                return self._json({"error": "文件不存在或路径非法: %s" % rel}, 400)
            rel = os.path.relpath(full, os.path.realpath(CFG["root"])).replace(os.sep, "/")
            with LOCK:
                if rel not in CFG["allowed"]:
                    CFG["allowed"].append(rel)
                    save_config(CFG)
                ensure_stable_tokens()
            return self._json({"ok": True, "allowed": CFG["allowed"]})

        if path == "/api/deny":
            rel = body.get("path", "")
            with LOCK:
                CFG["allowed"] = [x for x in CFG["allowed"] if x != rel]
                save_config(CFG)
                ensure_stable_tokens()
            return self._json({"ok": True, "allowed": CFG["allowed"]})

        if path == "/api/token":
            rel = body.get("path", "")
            if rel not in CFG["allowed"]:
                return self._json({"error": "该文件不在白名单中"}, 400)
            hours = max(0, min(int(body.get("hours", 24) or 0), 24 * 365))
            uses = max(0, min(int(body.get("uses", 0) or 0), 100000))
            tok = secrets.token_urlsafe(18)
            with LOCK:
                CFG["tokens"][tok] = {
                    "path": rel,
                    "kind": "temp",
                    "expires": int(time.time() + hours * 3600) if hours else 0,
                    "uses": 0,
                    "max_uses": uses,
                    "created": int(time.time()),
                }
                save_config(CFG)
            return self._json({"ok": True, "token": tok, "url": "/d/" + tok})

        if path == "/api/root":
            root = body.get("root", "")
            if not root or not os.path.isdir(root):
                return self._json({"error": "目录不存在: %s" % root}, 400)
            with LOCK:
                CFG["root"] = os.path.realpath(root)
                CFG["allowed"] = []
                CFG["tokens"] = {}
                save_config(CFG)
            return self._json({"ok": True, "root": CFG["root"]})

        if path == "/api/revoke":
            tok = body.get("token", "")
            with LOCK:
                if CFG["tokens"].pop(tok, None) is not None:
                    save_config(CFG)
            return self._json({"ok": True})

        return self._json({"error": "未知接口"}, 404)

    # ---- 业务 ----
    def _public_files(self):
        ensure_stable_tokens()
        base = self.headers.get("Host", "localhost:%d" % CFG["port"])
        scheme = "https" if self.headers.get("X-Forwarded-Proto") == "https" else "http"
        files = []
        with LOCK:
            for rel in CFG["allowed"]:
                full = resolve_rel(rel)
                if not full or not os.path.isfile(full):
                    continue
                tok = stable_token(rel)
                st = os.stat(full)
                files.append({
                    "name": os.path.basename(rel),
                    "path": rel,
                    "size": st.st_size,
                    "size_human": human_size(st.st_size),
                    "mtime": int(st.st_mtime),
                    "sha256_hint": hashlib.sha256(rel.encode()).hexdigest()[:12],
                    "url": "/d/" + tok,
                    "absolute_url": "%s://%s/d/%s" % (scheme, base, tok),
                })
        return self._json({
            "server": "nas-bridge/" + VERSION,
            "count": len(files),
            "note": "仅列出被管理端允许下载的文件；支持 HTTP Range 断点续传",
            "files": files,
        })

    def _state(self):
        with LOCK:
            tokens = []
            for tok, ent in CFG["tokens"].items():
                tokens.append({
                    "token": tok,
                    "path": ent.get("path"),
                    "kind": ent.get("kind"),
                    "expires": ent.get("expires", 0),
                    "uses": ent.get("uses", 0),
                    "max_uses": ent.get("max_uses", 0),
                    "url": "/d/" + tok,
                })
            return {
                "version": VERSION,
                "root": CFG["root"],
                "port": CFG["port"],
                "allowed": list(CFG["allowed"]),
                "files": scan_files(),
                "tokens": tokens,
                "log": read_log(40),
            }

    def _static(self, path):
        mapping = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/index.html": ("index.html", "text/html; charset=utf-8"),
            "/app.js": ("app.js", "application/javascript; charset=utf-8"),
            "/style.css": ("style.css", "text/css; charset=utf-8"),
            "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
            "/sw.js": ("sw.js", "application/javascript; charset=utf-8"),
            "/icon.svg": ("icon.svg", "image/svg+xml"),
        }
        if path not in mapping:
            return self._text("Not Found", status=404)
        name, ctype = mapping[path]
        full = os.path.join(STATIC, name)
        if not os.path.isfile(full):
            return self._text("静态资源缺失: " + name, status=404)
        with open(full, "rb") as f:
            data = f.read()
        return self._text(data, ctype=ctype, cache="no-cache" if name.endswith(".js") or name.endswith(".html") else "public, max-age=3600")

    def _download(self, token, head_only=False):
        with LOCK:
            ent = CFG.get("tokens", {}).get(token)
            if not ent:
                return self._text("链接无效", status=404)
            now = int(time.time())
            if ent.get("expires") and now > ent["expires"]:
                return self._text("链接已过期", status=403)
            if ent.get("max_uses") and ent["uses"] >= ent["max_uses"]:
                return self._text("链接下载次数已用尽", status=403)
            rel = ent.get("path", "")
            if rel not in CFG["allowed"]:
                return self._text("文件未被允许下载", status=403)

        full = resolve_rel(rel)
        if not full or not os.path.isfile(full):
            return self._text("文件不存在", status=404)

        size = os.path.getsize(full)
        start, end, status = 0, size - 1, 200
        rng = self.headers.get("Range", "")
        m = re.match(r"bytes=(\d*)-(\d*)", rng.strip()) if rng else None
        if m:
            if m.group(1):
                start = int(m.group(1))
                if m.group(2):
                    end = min(int(m.group(2)), size - 1)
            elif m.group(2):
                start = max(0, size - int(m.group(2)))
            if start >= size or start > end:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % size)
                self.send_header("Content-Length", "0")
                self._cors()
                self.end_headers()
                return
            status = 206
        length = end - start + 1

        name = os.path.basename(rel)
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(name))
        if status == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self._cors()
        self.end_headers()

        if head_only:
            return

        sent = 0
        try:
            with open(full, "rb") as f:
                f.seek(start)
                remain = length
                while remain > 0:
                    buf = f.read(min(CHUNK, remain))
                    if not buf:
                        break
                    self.wfile.write(buf)
                    sent += len(buf)
                    remain -= len(buf)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

        with LOCK:
            ent["uses"] = ent.get("uses", 0) + 1
            save_config(CFG)
        write_log({
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "ip": self.client_address[0],
            "path": rel,
            "bytes": sent,
            "range": "%d-%d" % (start, end),
            "token": token[:8] + "...",
        })


def main():
    port = CFG["port"]
    ensure_stable_tokens()
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    srv.daemon_threads = True
    print("=" * 62, flush=True)
    print("  nas-bridge 下载器  v%s" % VERSION, flush=True)
    print("  监听端口 : %d (0.0.0.0)" % port, flush=True)
    print("  文件根目录: %s" % CFG["root"], flush=True)
    print("  管理口令 : %s" % CFG["admin_token"], flush=True)
    print("  管理页面 : http://<本机IP>:%d/" % port, flush=True)
    print("  下载清单 : http://<本机IP>:%d/api/files" % port, flush=True)
    print("=" * 62, flush=True)
    print("  请妥善保管管理口令；首次启动已写入 config.json", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止", flush=True)
        srv.shutdown()


if __name__ == "__main__":
    main()
