"""图构建：节点、边、overlay 合并。

节点 id 统一为 ``site:device:node_id``；overlay（原 topology.json）只覆盖
展示字段，绝不覆盖 ``status`` / ``endpoint`` / ``fresh``。
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .probe import probe_endpoint
from .sources import Declaration

#: overlay 允许覆盖的字段（展示用）。
#: 注意不含 ``channel``：发现出来的节点的通道必须等于数据源名，
#: 否则“网络下拉框按 channel 过滤”会与发现结果对不上。
#: tools 可以是字符串（只要名字），也可以是对象：
#:   {"name", "description", "inputs": [...], "returns": [...]}
#: signals 用来描述节点会广播哪些信号：
#:   {"name", "description", "trigger", "payload": [...]}
DISPLAY_KEYS = ("label", "role", "description", "tools", "signals",
                "service", "msp_node_id")


def iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(ts))


def make_node_id(site: str, device: str, node_id: str) -> str:
    return f"{site}:{device}:{node_id}"


def natural_key(value: str) -> tuple:
    """node_id 的自然排序键：test-2 排在 test-10 前面，test-1000 排最后。"""
    return tuple(
        (1, int(part)) if part.isdigit() else (0, part)
        for part in re.split(r"(\d+)", str(value))
    )


def load_overlay(path: str | None) -> dict:
    if not path:
        return {}
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _service_active(name: str) -> bool:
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


def static_status(node: dict, probe_timeout: float) -> str:
    """overlay 里静态节点的状态：只认 tcp / service 两种 check。"""
    check = node.get("check") or {}
    kind = check.get("type")
    if kind == "tcp":
        ok = probe_endpoint(f"{check.get('host')}:{check.get('port')}", probe_timeout)
        return "online" if ok else "unknown"
    if kind == "service":
        return "online" if _service_active(str(check.get("name") or "")) else "unknown"
    return "unknown"


def build_local_graph(
    *,
    site: str,
    device: str,
    declarations: list[Declaration],
    probe_enabled: bool,
    probe_timeout: float,
    now: float,
    overlay: dict | None = None,
    edge_clique_max: int = 8,
    is_self: bool = True,
) -> dict:
    """把本机的声明列表变成图（节点 + 自动边 + overlay）。"""
    overlay = overlay or {}
    checked_at = iso(now)
    nodes: list[dict] = []
    seen: dict[str, dict] = {}

    # 节点多时并发探活：1000 个端点串行会拖到秒级，图接口要等太久。
    probe_cache: dict[str, bool | None] = {}
    if probe_enabled and declarations:
        endpoints = sorted({decl.endpoint for decl in declarations})
        workers = min(32, len(endpoints))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = pool.map(lambda endpoint: probe_endpoint(endpoint, probe_timeout), endpoints)
        probe_cache = dict(zip(endpoints, results))

    for decl in declarations:
        key = make_node_id(site, device, decl.node_id)
        if key in seen:
            seen[key].setdefault("duplicate_sources", []).append(decl.source)
            continue
        status = "unknown"
        if probe_enabled:
            probed = probe_cache.get(decl.endpoint)
            status = "online" if probed else ("offline" if probed is False else "unknown")
        node = {
            "id": key,
            "node_id": decl.node_id,
            "site": site,
            "device": device,
            "source": decl.source,
            "channel": decl.source,
            "label": decl.node_id,
            "endpoint": decl.endpoint,
            "transport": decl.transport,
            "status": status,
            "fresh": decl.fresh,
            "is_self": is_self,
            "last_seen": iso(decl.timestamp),
            "checked_at": checked_at,
        }
        nodes.append(node)
        seen[key] = node

    nodes.sort(key=lambda n: (n["source"], natural_key(n["node_id"])))
    edges = auto_edges(nodes, edge_clique_max)
    return apply_overlay(
        {
            "generated_at": checked_at,
            "view": "local-only",
            "focus_node": nodes[0]["id"] if nodes else None,
            "nodes": nodes,
            "edges": edges,
        },
        overlay,
        site=site,
        device=device,
        probe_timeout=probe_timeout,
    )


def auto_edges(nodes: list[dict], clique_max: int) -> list[dict]:
    """同一 device + 同一 source 内生成候选边；节点太多时退化为“只有 overlay 边”。"""
    groups: dict[tuple[str, str], list[dict]] = {}
    for node in nodes:
        if node.get("source"):
            groups.setdefault((node["device"], node["source"]), []).append(node)

    edges: list[dict] = []
    for (device, source), group in groups.items():
        if len(group) > clique_max or len(group) < 2:
            continue
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                connected = a["status"] == "online" and b["status"] == "online"
                edges.append({
                    "id": f"auto:{a['node_id']}~{b['node_id']}",
                    "source": a["id"],
                    "target": b["id"],
                    "channel": source,
                    "kind": "connected" if connected else "discovered",
                    "status": "connected" if connected else "discovered",
                })
    return edges


def apply_overlay(
    graph: dict,
    overlay: dict,
    *,
    site: str,
    device: str,
    probe_timeout: float,
) -> dict:
    """把 overlay 的展示字段与静态节点/边并入图。"""
    nodes = graph["nodes"]
    by_id = {node["id"]: node for node in nodes}
    by_node_id: dict[str, dict] = {}
    ambiguous: set[str] = set()
    for node in nodes:
        short = node["node_id"]
        if short in by_node_id:
            ambiguous.add(short)
        else:
            by_node_id[short] = node
    for short in ambiguous:
        by_node_id.pop(short, None)

    def resolve(entry: dict) -> dict | None:
        explicit = entry.get("id")
        if explicit and explicit in by_id:
            return by_id[explicit]
        target_device = entry.get("device")
        short = entry.get("node_id") or explicit
        hit = by_node_id.get(short)
        if hit and (not target_device or hit["device"] == target_device):
            return hit
        return None

    for entry in overlay.get("nodes") or []:
        if not isinstance(entry, dict):
            continue
        current = resolve(entry)
        if current is not None:
            for key in DISPLAY_KEYS:
                if key in entry:
                    current[key] = entry[key]
            continue
        if entry.get("discover") != "static":
            continue
        node_id = str(entry.get("node_id") or entry.get("id") or "").strip()
        if not node_id:
            continue
        endpoint = str(entry.get("endpoint") or "")
        nodes.append({
            "id": str(entry.get("id") or make_node_id(site, device, node_id)),
            "node_id": node_id,
            "site": site,
            "device": str(entry.get("device") or "static"),
            "source": str(entry.get("channel") or "静态"),
            "channel": entry.get("channel") or "静态",
            "label": entry.get("label") or node_id,
            "role": entry.get("role") or "",
            "description": entry.get("description") or "",
            "endpoint": endpoint,
            "transport": entry.get("transport") or "tcp",
            "service": entry.get("service") or "",
            "tools": entry.get("tools") or [],
            "signals": entry.get("signals") or [],
            "status": static_status(entry, probe_timeout),
            "fresh": True,
            "is_self": False,
            "last_seen": None,
            "checked_at": graph["generated_at"],
        })

    index = {node["id"]: node for node in nodes}
    short_index: dict[str, dict] = {}
    ambiguous_short: set[str] = set()
    for node in nodes:
        key = node["node_id"]
        if key in short_index:
            ambiguous_short.add(key)
        else:
            short_index[key] = node
    for key in ambiguous_short:
        short_index.pop(key, None)

    def resolve_ref(ref: str) -> dict | None:
        return index.get(ref) or short_index.get(ref)

    existing = {(e["source"], e["target"]) for e in graph["edges"]}
    for entry in overlay.get("edges") or []:
        if not isinstance(entry, dict):
            continue
        source_id = str(entry.get("source") or "")
        target_id = str(entry.get("target") or "")
        resolved_source = resolve_ref(source_id)
        resolved_target = resolve_ref(target_id)
        if resolved_source is None or resolved_target is None:
            continue
        pair = (resolved_source["id"], resolved_target["id"])
        if pair in existing or (pair[1], pair[0]) in existing:
            continue
        connected = resolved_source["status"] == "online" and resolved_target["status"] == "online"
        graph["edges"].append({
            "id": str(entry.get("id") or f"{resolved_source['node_id']}~{resolved_target['node_id']}"),
            "source": resolved_source["id"],
            "target": resolved_target["id"],
            "label": entry.get("label"),
            "channel": entry.get("channel"),
            "kind": "connected" if connected else "discovered",
            "status": "connected" if connected else "discovered",
        })
        existing.add(pair)

    if not graph.get("focus_node") and nodes:
        graph["focus_node"] = nodes[0]["id"]
    return graph
