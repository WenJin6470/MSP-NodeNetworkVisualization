"""hub 端快照存储：按 (site, device) 保存最新一次上报，带 TTL。

只存白名单字段：上报里多出来的键一律丢弃，避免把不确定内容透传给前端。
"""
from __future__ import annotations

import re
import threading
import time

_SAFE_DEVICE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}\Z")
_NODE_KEYS = ("node_id", "source", "endpoint", "transport", "status", "fresh", "last_seen")
_EDGE_KEYS = ("source", "target", "kind", "channel", "label")


class ReportError(ValueError):
    """上报内容不合法。"""


def _device_name(value: object) -> str:
    text = str(value or "").strip()
    if not _SAFE_DEVICE.match(text):
        raise ReportError(f"device 不合法（要求 [a-z0-9_-]，≤64）：{text!r}")
    return text


class HubStore:
    def __init__(
        self,
        *,
        site: str,
        accept_sites: tuple[str, ...],
        offline_after: float = 30.0,
        forget_after: float = 600.0,
    ) -> None:
        self.site = site
        self.accept_sites = set(accept_sites or (site,))
        self.offline_after = offline_after
        self.forget_after = forget_after
        self._lock = threading.Lock()
        # (site, device) -> {"received_at": float, "report": dict}
        self._reports: dict[tuple[str, str], dict] = {}
        self.accepted = 0
        self.rejected = 0

    # -- 写入 ----------------------------------------------------------
    def put(self, payload: dict, now: float | None = None) -> dict:
        if not isinstance(payload, dict):
            raise ReportError("上报必须是 JSON 对象")
        now = time.time() if now is None else now

        proto = str(payload.get("proto") or "msp-graph/1")
        if not proto.startswith("msp-graph/"):
            raise ReportError(f"不支持的 proto：{proto}")
        report_site = str(payload.get("site") or "").strip()
        if not report_site:
            raise ReportError("上报缺少 site")
        if report_site not in self.accept_sites:
            raise ReportError(f"site 不在白名单：{report_site}")
        device = _device_name(payload.get("device"))

        raw_nodes = payload.get("nodes")
        if not isinstance(raw_nodes, list):
            raise ReportError("nodes 必须是数组")
        if len(raw_nodes) > 5000:
            raise ReportError("单次上报节点过多（>5000）")

        nodes = []
        for item in raw_nodes:
            if not isinstance(item, dict):
                continue
            node = {key: item[key] for key in _NODE_KEYS if key in item}
            if not node.get("node_id") or not node.get("endpoint"):
                continue
            node["node_id"] = str(node["node_id"])
            node["endpoint"] = str(node["endpoint"])
            node.setdefault("source", "")
            node.setdefault("transport", "tcp")
            node.setdefault("status", "unknown")
            node.setdefault("fresh", True)
            nodes.append(node)

        edges = []
        for item in payload.get("edges") or []:
            if not isinstance(item, dict):
                continue
            edge = {key: item[key] for key in _EDGE_KEYS if key in item}
            if edge.get("source") and edge.get("target"):
                edges.append(edge)

        report = {
            "site": report_site,
            "device": device,
            "nodes": nodes,
            "edges": edges,
            "agent_version": str(payload.get("agent_version") or ""),
            "sent_at": payload.get("sent_at"),
        }
        with self._lock:
            self._reports[(report_site, device)] = {"received_at": now, "report": report}
            self.accepted += 1
        return {"device": device, "nodes": len(nodes), "accepted_at": now}

    # -- 读取 ----------------------------------------------------------
    def prune(self, now: float) -> list[str]:
        dropped: list[str] = []
        with self._lock:
            for key in list(self._reports):
                if now - self._reports[key]["received_at"] > self.forget_after:
                    dropped.append(key[1])
                    del self._reports[key]
        return dropped

    def devices(self, now: float) -> list[dict]:
        out: list[dict] = []
        with self._lock:
            items = list(self._reports.items())
        for (site, device), entry in sorted(items, key=lambda kv: kv[0][1]):
            age = now - entry["received_at"]
            if age <= self.offline_after:
                status = "online"
            elif age <= self.forget_after:
                status = "stale"
            else:
                status = "forgotten"
            out.append({
                "device": device,
                "site": site,
                "status": status,
                "nodes": len(entry["report"]["nodes"]),
                "received_at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(entry["received_at"])),
                "age": round(age, 1),
            })
        return out

    def snapshots(self, now: float) -> list[tuple[dict, float, str]]:
        """返回 (report, received_at, device_status)。"""
        with self._lock:
            items = list(self._reports.values())
        result = []
        for entry in items:
            age = now - entry["received_at"]
            status = "online" if age <= self.offline_after else "stale"
            result.append((entry["report"], entry["received_at"], status))
        return result
