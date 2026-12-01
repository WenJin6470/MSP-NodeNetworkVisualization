"""hub 角色：接收各设备上报，合并成全局视图。"""
from __future__ import annotations

import threading
import time

from .config import HubConfig
from .graph import apply_overlay, iso, load_overlay, make_node_id
from .store import HubStore

CACHE_SECONDS = 2.0


class HubService:
    def __init__(self, cfg: HubConfig) -> None:
        self.cfg = cfg
        self.store = HubStore(
            site=cfg.site,
            accept_sites=cfg.accept_sites,
            offline_after=cfg.offline_after,
            forget_after=cfg.forget_after,
        )
        self.overlay_path = cfg.overlay
        self._lock = threading.Lock()
        self._cache: dict = {"at": 0.0, "data": None}
        self.started_at = time.time()

    # -- 写入 ----------------------------------------------------------
    def accept_report(self, payload: dict) -> dict:
        meta = self.store.put(payload)
        with self._lock:
            self._cache["data"] = None
        return meta

    # -- 读取 ----------------------------------------------------------
    def snapshot(self) -> dict:
        now = time.time()
        with self._lock:
            cached = self._cache["data"]
            if cached is not None and now - self._cache["at"] < CACHE_SECONDS:
                return cached

        self.store.prune(now)
        devices = self.store.devices(now)
        snapshots = self.store.snapshots(now)
        overlay = load_overlay(self.overlay_path)

        nodes: list[dict] = []
        edges: list[dict] = []
        degraded: list[dict] = []
        for report, received_at, device_status in snapshots:
            site = report["site"]
            device = report["device"]
            if device_status == "stale":
                degraded.append({
                    "device": device,
                    "reason": "silent",
                    "since": iso(received_at),
                })
            short_to_full: dict[str, str] = {}
            for entry in report["nodes"]:
                short = entry["node_id"]
                full = make_node_id(site, device, short)
                short_to_full[short] = full
                reachable = device_status == "online"
                nodes.append({
                    "id": full,
                    "node_id": short,
                    "site": site,
                    "device": device,
                    "source": entry.get("source") or "",
                    "channel": entry.get("source") or "",
                    "label": short,
                    "endpoint": entry.get("endpoint"),
                    "transport": entry.get("transport") or "tcp",
                    "status": entry.get("status") if reachable else "unreachable",
                    "fresh": bool(entry.get("fresh")) and reachable,
                    "is_self": False,
                    "last_seen": entry.get("last_seen"),
                    "checked_at": iso(received_at),
                    "device_status": device_status,
                })
            for edge in report["edges"]:
                source = short_to_full.get(str(edge.get("source")))
                target = short_to_full.get(str(edge.get("target")))
                if not source or not target:
                    continue
                edges.append({
                    "id": f"{source}~{target}",
                    "source": source,
                    "target": target,
                    "label": edge.get("label"),
                    "channel": edge.get("channel"),
                    "kind": "connected" if edge.get("kind") == "connected" and device_status == "online"
                    else "discovered",
                    "status": "connected" if edge.get("kind") == "connected" and device_status == "online"
                    else "discovered",
                })

        graph = {
            "generated_at": iso(now),
            "view": "global" if devices else "overlay-only",
            "devices": devices,
            "degraded": degraded,
            "nodes": nodes,
            "edges": edges,
        }
        graph = apply_overlay(
            graph,
            overlay,
            site=self.cfg.site,
            device="hub",
            probe_timeout=0.8,
        )
        graph["focus_node"] = self._focus(graph, overlay)
        graph["source"] = "hub"
        graph["device_count"] = len(devices)

        with self._lock:
            self._cache.update(at=now, data=graph)
        return graph

    @staticmethod
    def _focus(graph: dict, overlay: dict) -> str | None:
        wanted = overlay.get("focus")
        if wanted and any(node["id"] == wanted for node in graph["nodes"]):
            return wanted
        if graph["nodes"]:
            return graph["nodes"][0]["id"]
        return None

    def health(self) -> dict:
        devices = self.store.devices(time.time())
        return {
            "status": "ok",
            "role": "hub",
            "site": self.cfg.site,
            "devices": len(devices),
            "accepted_reports": self.store.accepted,
            "rejected_reports": self.store.rejected,
            "uptime": round(time.time() - self.started_at, 1),
            "generated_at": iso(time.time()),
        }
