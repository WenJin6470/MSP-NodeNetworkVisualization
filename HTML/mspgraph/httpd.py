"""HTTP 层：agent 与 hub 共用一个处理器，按角色暴露不同路由。

路由（相对 base_path）：

- ``GET  /api/graph``        当前视图（agent: 本机；hub: 全局）
- ``GET  /api/node/<id>``    节点详情 + 邻接边
- ``GET  /api/health``       健康与状态
- ``POST /api/report``       hub 专用，agent 上报入口（可选 Bearer token）

静态资源来自 ``web/``；支持 ``base_path``（反代到 ``/msp-graph/`` 时用）。
"""
from __future__ import annotations

import json
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from .graph import iso
from .store import ReportError

MAX_BODY = 1024 * 1024  # 1 MiB


def make_handler(*, role: str, service, web_dir: Path, token: str | None, base_path: str = ""):
    class Handler(SimpleHTTPRequestHandler):
        server_version = "msp-graph/0.4"
        _role = role
        _service = service
        _token = token
        _base = (base_path or "").strip("/")
        _web = str(web_dir)

        def __init__(self, *args, **kwargs):  # noqa: D401
            super().__init__(*args, directory=self._web, **kwargs)

        # -- 日志 --------------------------------------------------
        def log_message(self, fmt: str, *args) -> None:  # noqa: A003
            if self.path.startswith("/api/"):
                super().log_message(fmt, *args)

        # -- 工具 --------------------------------------------------
        def _json(self, payload: dict, status: int = 200) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _route(self) -> str | None:
            path = urlparse(self.path).path
            if not self._base:
                return path
            prefix = "/" + self._base
            if path == prefix:
                self.send_response(301)
                self.send_header("Location", prefix + "/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return None
            if not path.startswith(prefix + "/"):
                self._json({"error": "not found"}, 404)
                return None
            rest = path[len(prefix):]
            return rest or "/"

        def _authorized(self) -> bool:
            if not self._token:
                return True
            header = self.headers.get("Authorization", "")
            return header == f"Bearer {self._token}"

        # -- GET ---------------------------------------------------
        def do_GET(self) -> None:  # noqa: N802
            path = self._route()
            if path is None:
                return
            if path == "/api/health":
                self._json(self._service.health())
                return
            if path == "/api/graph":
                self._json(self._service.snapshot())
                return
            if path.startswith("/api/node/"):
                node_id = unquote(path[len("/api/node/"):]).strip("/")
                graph = self._service.snapshot()
                node = next((n for n in graph.get("nodes", []) if n["id"] == node_id), None)
                if node is None:
                    self._json({"error": "node not found"}, 404)
                    return
                peers = []
                for edge in graph.get("edges", []):
                    if edge["source"] == node_id:
                        peers.append({"id": edge["target"], "edge": edge})
                    elif edge["target"] == node_id:
                        peers.append({"id": edge["source"], "edge": edge})
                self._json({**node, "peers": peers})
                return
            # 静态资源：把 base_path 去掉再交给父类
            parsed = urlparse(self.path)
            self.path = path + (f"?{parsed.query}" if parsed.query else "")
            super().do_GET()

        # -- POST --------------------------------------------------
        def do_POST(self) -> None:  # noqa: N802
            path = self._route()
            if path is None:
                return
            if self._role != "hub" or path != "/api/report":
                self._json({"error": "not found"}, 404)
                return
            if not self._authorized():
                self._json({"error": "unauthorized"}, 401)
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                self._json({"error": "bad content-length"}, 400)
                return
            if length <= 0 or length > MAX_BODY:
                self._json({"error": "bad body size"}, 400)
                return
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                self._json({"error": "invalid json"}, 400)
                return
            try:
                meta = self._service.accept_report(payload)
            except ReportError as exc:
                self._service.store.rejected += 1
                self._json({"error": str(exc)}, 400)
                return
            self._json({"accepted": True, "device": meta["device"], "nodes": meta["nodes"],
                        "at": iso(time.time())}, 202)

    return Handler


def serve(
    *,
    role: str,
    service,
    web_dir: Path,
    host: str,
    port: int,
    token: str | None = None,
    base_path: str = "",
) -> ThreadingHTTPServer:
    handler = make_handler(role=role, service=service, web_dir=web_dir, token=token, base_path=base_path)
    httpd = ThreadingHTTPServer((host, port), handler)
    return httpd
