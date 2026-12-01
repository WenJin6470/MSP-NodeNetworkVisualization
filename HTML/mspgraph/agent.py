"""agent 角色：扫描本机数据源、生成局部图、定时向 hub 上报。

边界：
- 只读：从不写节点目录、不改 MSP 配置；
- 本地：即使 hub 不可达，本地页仍然可用；
- 上报只带白名单字段，不转发任何凭据。
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

from . import __version__
from .config import AgentConfig
from .graph import build_local_graph, iso, load_overlay
from .sources import Declaration, SourceScanError, describe_source, scan_source

CACHE_SECONDS = 1.5
PUSH_TIMEOUT = 5.0
MAX_BACKOFF = 300.0


class AgentService:
    def __init__(self, cfg: AgentConfig) -> None:
        self.cfg = cfg
        self.overlay_path = cfg.overlay
        self._lock = threading.Lock()
        self._cache: dict = {"at": 0.0, "data": None}
        self._source_errors: dict[str, str] = {}
        self._stop = threading.Event()
        self.started_at = time.time()
        self.push_state: dict = {
            "enabled": bool(cfg.hub_url),
            "ok": False,
            "attempts": 0,
            "last_ok": None,
            "last_error": None,
        }

    # -- 扫描与图 ------------------------------------------------------
    def _scan(self, now: float) -> list[Declaration]:
        declarations: list[Declaration] = []
        errors: dict[str, str] = {}
        for source in self.cfg.sources:
            try:
                declarations.extend(
                    scan_source(source, stale_after=self.cfg.stale_after, now=now)
                )
            except SourceScanError as exc:
                errors[source.name] = str(exc)
        self._source_errors = errors
        return declarations

    def _source_status(self, declarations: list[Declaration]) -> list[dict]:
        counts: dict[str, int] = {}
        for decl in declarations:
            counts[decl.source] = counts.get(decl.source, 0) + 1
        status = []
        for source in self.cfg.sources:
            item = describe_source(source)
            error = self._source_errors.get(source.name)
            item["status"] = "error" if error else "ok"
            item["nodes"] = counts.get(source.name, 0)
            if error:
                item["error"] = error
            status.append(item)
        return status

    def snapshot(self, *, force: bool = False) -> dict:
        now = time.time()
        with self._lock:
            cached = self._cache["data"]
            if not force and cached is not None and now - self._cache["at"] < CACHE_SECONDS:
                return cached

        scan_at = time.time()
        declarations = self._scan(scan_at)
        graph = build_local_graph(
            site=self.cfg.site,
            device=self.cfg.device,
            declarations=declarations,
            probe_enabled=self.cfg.probe_enabled,
            probe_timeout=self.cfg.probe_timeout,
            now=scan_at,
            overlay=load_overlay(self.overlay_path),
            edge_clique_max=self.cfg.edge_clique_max,
            is_self=True,
        )
        graph["view"] = "local-only"
        graph["device"] = self.cfg.device
        graph["site"] = self.cfg.site
        graph["sources"] = self._source_status(declarations)
        graph["devices"] = [{
            "device": self.cfg.device,
            "site": self.cfg.site,
            "status": "online",
            "nodes": sum(1 for node in graph["nodes"] if node.get("source") != "静态"),
            "received_at": graph["generated_at"],
        }]
        graph["degraded"] = [
            {"device": self.cfg.device, "reason": "source-error", "since": iso(scan_at), "source": name}
            for name in self._source_errors
        ]
        graph["hub"] = self.push_state
        with self._lock:
            self._cache.update(at=now, data=graph)
        return graph

    # -- 上报 ----------------------------------------------------------
    def report_payload(self) -> dict:
        graph = self.snapshot(force=True)
        short_by_full = {node["id"]: node["node_id"] for node in graph["nodes"]}
        nodes = []
        for node in graph["nodes"]:
            if node.get("device") == "static":
                continue  # 静态节点由各端 overlay 自己补，不参与上报
            nodes.append({
                "node_id": node["node_id"],
                "source": node.get("source") or "",
                "endpoint": node.get("endpoint"),
                "transport": node.get("transport") or "tcp",
                "status": node.get("status") or "unknown",
                "fresh": bool(node.get("fresh")),
                "last_seen": node.get("last_seen"),
            })
        edges = []
        for edge in graph["edges"]:
            source = short_by_full.get(edge["source"])
            target = short_by_full.get(edge["target"])
            if not source or not target:
                continue
            edges.append({
                "source": source,
                "target": target,
                "kind": edge.get("kind"),
                "channel": edge.get("channel"),
            })
        return {
            "proto": "msp-graph/1",
            "site": self.cfg.site,
            "device": self.cfg.device,
            "agent_version": __version__,
            "sent_at": iso(time.time()),
            "sources": [
                {"name": item["name"], "type": item["type"], "nodes": item["nodes"]}
                for item in graph["sources"]
            ],
            "nodes": nodes,
            "edges": edges,
        }

    def push_once(self) -> bool:
        if not self.cfg.hub_url:
            return False
        url = self.cfg.hub_url.rstrip("/") + "/api/report"
        body = json.dumps(self.report_payload(), ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json; charset=utf-8"}
        if self.cfg.token:
            headers["Authorization"] = f"Bearer {self.cfg.token}"
        request = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=PUSH_TIMEOUT) as response:
                response.read()
            self.push_state.update(ok=True, last_ok=iso(time.time()), last_error=None, attempts=0)
            return True
        except (urllib.error.URLError, OSError, ValueError) as exc:
            self.push_state.update(ok=False, last_error=str(exc)[:200], attempts=self.push_state["attempts"] + 1)
            return False

    def start_pusher(self) -> threading.Thread | None:
        if not self.cfg.hub_url:
            return None

        def loop() -> None:
            backoff = self.cfg.interval
            while not self._stop.wait(backoff):
                if self.push_once():
                    backoff = self.cfg.interval
                else:
                    backoff = min(max(self.cfg.interval, backoff * 2), MAX_BACKOFF)
                    print(f"[agent] 上报失败，{backoff:.0f}s 后重试：{self.push_state['last_error']}", flush=True)

        thread = threading.Thread(target=loop, name="agent-pusher", daemon=True)
        thread.start()
        return thread

    def stop(self) -> None:
        self._stop.set()

    # -- 健康 ----------------------------------------------------------
    def health(self) -> dict:
        return {
            "status": "ok",
            "role": "agent",
            "site": self.cfg.site,
            "device": self.cfg.device,
            "sources": len(self.cfg.sources),
            "source_errors": self._source_errors,
            "hub_url": self.cfg.hub_url,
            "push": self.push_state,
            "uptime": round(time.time() - self.started_at, 1),
            "generated_at": iso(time.time()),
        }
