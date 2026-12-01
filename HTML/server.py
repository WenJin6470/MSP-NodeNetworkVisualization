#!/usr/bin/env python3
"""MSP 节点网可视化 —— 入口。

三种角色：

- ``legacy``：旧的静态拓扑模式（读 ``topology.json`` + systemd/TCP 探活）。
  保留它是为了不破坏已有部署（树莓派上的 systemd 单元就是按这个跑的）。
- ``agent``：本机角色。扫描本机数据源（目录 / peer 表 / 命令），生成局部图，
  提供 ``127.0.0.1:8091`` 本地页，并定时向 hub 上报。
- ``hub``：服务器角色。接收各设备上报，按 TTL 合并成全局视图，提供全局页。

用法::

    python server.py                                  # legacy，默认 8090
    python server.py --role agent --config config/agent.local.json
    python server.py --role hub   --config config/hub.local.json

    # --role 省略时按配置内容自动判断：有 sources → agent，否则 hub
"""
from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
TOPO_PATH = ROOT / "topology.json"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mspgraph import __version__, httpd  # noqa: E402
from mspgraph.agent import AgentService  # noqa: E402
from mspgraph.config import ConfigError, load_agent_config, load_hub_config  # noqa: E402
from mspgraph.hub import HubService  # noqa: E402

# ----------------------------------------------------------------------
# legacy：静态拓扑模式（保持原行为）
# ----------------------------------------------------------------------

_cache_lock = threading.Lock()
_graph_cache: dict = {"at": 0.0, "data": None}
_topo_cache: dict = {"mtime": 0.0, "data": None}


def load_topology() -> dict:
    mtime = TOPO_PATH.stat().st_mtime
    with _cache_lock:
        if _topo_cache["data"] is None or mtime != _topo_cache["mtime"]:
            _topo_cache["data"] = json.loads(TOPO_PATH.read_text(encoding="utf-8-sig"))
            _topo_cache["mtime"] = mtime
        return _topo_cache["data"]


def service_active(name: str) -> bool:
    try:
        proc = subprocess.run(
            ["systemctl", "is-active", name],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        return proc.stdout.strip() == "active"
    except (OSError, subprocess.SubprocessError):
        return False


def tcp_open(host: str, port: int, timeout: float = 0.8) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def check_node(node: dict) -> bool:
    check = node.get("check") or {}
    if check.get("type") == "service":
        return service_active(str(check.get("name") or ""))
    if check.get("type") == "tcp":
        return tcp_open(str(check.get("host") or ""), int(check.get("port") or 0))
    return False


def iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def build_graph() -> dict:
    now = time.monotonic()
    with _cache_lock:
        if _graph_cache["data"] is not None and now - _graph_cache["at"] < 2.5:
            return _graph_cache["data"]

    topology = load_topology()
    nodes = topology.get("nodes") or []
    edges = topology.get("edges") or []

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(check_node, nodes))

    online = {node["id"]: bool(ok) for node, ok in zip(nodes, results)}
    checked_at = iso_now()
    node_out = []
    for node, ok in zip(nodes, results):
        node_out.append({
            **node,
            "status": "online" if ok else "offline",
            "checked_at": checked_at,
        })

    edge_out = []
    for edge in edges:
        connected = bool(online.get(edge["source"])) and bool(online.get(edge["target"]))
        edge_out.append({
            **edge,
            "kind": "connected" if connected else "discovered",
            "status": "connected" if connected else "discovered",
        })

    data = {
        "generated_at": checked_at,
        "focus_node": topology.get("focus") or (nodes[0]["id"] if nodes else None),
        "nodes": node_out,
        "edges": edge_out,
        "source": "systemd + TCP reachability",
        "view": "legacy",
    }
    with _cache_lock:
        _graph_cache.update(at=now, data=data)
    return data


class LegacyHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB), **kwargs)

    def log_message(self, fmt: str, *args) -> None:
        if self.path.startswith("/api/"):
            super().log_message(fmt, *args)

    def send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/api/health":
            self.send_json({"status": "ok", "service": "msp-graph", "role": "legacy",
                            "version": __version__, "generated_at": iso_now()})
            return
        if path == "/api/graph":
            self.send_json(build_graph())
            return
        if path.startswith("/api/node/"):
            node_id = unquote(path[len("/api/node/"):]).strip("/")
            graph = build_graph()
            node = next((n for n in graph["nodes"] if n["id"] == node_id), None)
            if node is None:
                self.send_json({"error": "node not found"}, 404)
                return
            peers = []
            for edge in graph["edges"]:
                if edge["source"] == node_id:
                    peers.append({"id": edge["target"], "label": edge.get("label"), "edge": edge})
                elif edge["target"] == node_id:
                    peers.append({"id": edge["source"], "label": edge.get("label"), "edge": edge})
            self.send_json({**node, "peers": peers})
            return
        super().do_GET()


# ----------------------------------------------------------------------
# 启动
# ----------------------------------------------------------------------

def _listen_overrides(args, host: str, port: int) -> tuple[str, int]:
    return (args.host or host, args.port or port)


def run_legacy(args) -> int:
    host = args.host or "0.0.0.0"
    port = args.port or 8090
    server = ThreadingHTTPServer((host, port), LegacyHandler)
    print(f"msp-graph legacy listening on http://{host}:{port}", flush=True)
    return _serve(server)


def run_agent(args) -> int:
    cfg = load_agent_config(args.config)
    host, port = _listen_overrides(args, cfg.listen_host, cfg.listen_port)
    cfg = replace(cfg, listen_host=host, listen_port=port)
    service = AgentService(cfg)
    service.start_pusher()
    server = httpd.serve(
        role="agent",
        service=service,
        web_dir=WEB,
        host=host,
        port=port,
        base_path=cfg.base_path,
    )
    hub_note = f"上报 → {cfg.hub_url}" if cfg.hub_url else "未配置 hub，仅本地"
    print(
        f"msp-graph agent v{__version__} site={cfg.site} device={cfg.device} "
        f"listening on http://{host}:{port} · {hub_note}",
        flush=True,
    )
    return _serve(server, on_stop=service.stop)


def run_hub(args) -> int:
    cfg = load_hub_config(args.config)
    host, port = _listen_overrides(args, cfg.listen_host, cfg.listen_port)
    overlay = cfg.overlay or (str(TOPO_PATH) if TOPO_PATH.exists() else None)
    cfg = replace(cfg, listen_host=host, listen_port=port, overlay=overlay)
    service = HubService(cfg)
    server = httpd.serve(
        role="hub",
        service=service,
        web_dir=WEB,
        host=host,
        port=port,
        token=cfg.token,
        base_path=cfg.base_path,
    )
    auth = "token 已启用" if cfg.token else "无 token"
    print(
        f"msp-graph hub v{__version__} site={cfg.site} listening on http://{host}:{port} "
        f"（{auth}；overlay={overlay or '无'}）",
        flush=True,
    )
    return _serve(server)


def _serve(server: ThreadingHTTPServer, on_stop=None) -> int:
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if on_stop:
            on_stop()
        server.server_close()
    return 0


def _detect_role(config_path: str) -> str:
    try:
        data = json.loads(Path(config_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"读取配置失败：{config_path}：{exc}") from exc
    return "agent" if isinstance(data, dict) and data.get("sources") else "hub"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MSP 节点网可视化（agent / hub / legacy）")
    parser.add_argument("--role", choices=("legacy", "agent", "hub"), default=None,
                        help="不指定时：无 config → legacy；有 config → 按内容判断")
    parser.add_argument("--config", help="agent.json / hub.json 路径")
    parser.add_argument("--host", default=None, help="覆盖配置里的监听地址")
    parser.add_argument("--port", type=int, default=None, help="覆盖配置里的监听端口")
    args = parser.parse_args(argv)

    try:
        if args.role is None:
            args.role = _detect_role(args.config) if args.config else "legacy"
        if args.role in ("agent", "hub") and not args.config:
            parser.error(f"--role {args.role} 需要 --config")
        if args.role == "agent":
            return run_agent(args)
        if args.role == "hub":
            return run_hub(args)
        return run_legacy(args)
    except ConfigError as exc:
        print(f"[配置错误] {exc}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
