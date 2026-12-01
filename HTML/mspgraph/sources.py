"""数据源扫描：directory / manual peers / 外部命令。

三种源产出的声明结构一致：``node_id`` + ``endpoint`` + ``timestamp``。
差别只在过期语义：

- ``dir`` 有租约：``timestamp`` 由节点续租，超过 ``stale_after`` 视为不新鲜；
- ``peers`` / ``cmd`` 没有租约：``timestamp`` 不可信，一律视为“本次采集到的新鲜条目”。
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .config import SourceConfig

CMD_TIMEOUT = 8.0


class SourceScanError(RuntimeError):
    """某个数据源扫描失败（不影响其它源）。"""


@dataclass(frozen=True)
class Declaration:
    node_id: str
    endpoint: str
    transport: str
    timestamp: float | None
    source: str
    fresh: bool


def endpoint_to_str(endpoint: dict) -> str | None:
    """把 Endpoint 的 address 压成可展示/可探活的字符串。"""
    if not isinstance(endpoint, dict):
        return None
    address = endpoint.get("address")
    if not isinstance(address, dict):
        return None
    host, port = address.get("host"), address.get("port")
    if host and port:
        return f"{host}:{port}"
    for key in ("path", "url", "socket"):
        value = address.get(key)
        if value:
            return str(value)
    return None


def _declaration(entry: dict, source: str, fresh: bool) -> Declaration | None:
    node_id = str(entry.get("node_id") or "").strip()
    endpoint = endpoint_to_str(entry.get("endpoint") or {})
    if not node_id or not endpoint:
        return None
    transport = str((entry.get("endpoint") or {}).get("transport_type") or "tcp")
    raw_ts = entry.get("timestamp")
    timestamp = float(raw_ts) if isinstance(raw_ts, (int, float)) else None
    return Declaration(
        node_id=node_id,
        endpoint=endpoint,
        transport=transport,
        timestamp=timestamp,
        source=source,
        fresh=fresh,
    )


def _scan_dir(source: SourceConfig, stale_after: float, now: float) -> list[Declaration]:
    directory = Path(source.path or "")
    if not directory.is_dir():
        raise SourceScanError(f"目录不存在：{directory}")
    found: list[Declaration] = []
    for path in sorted(directory.iterdir()):
        if path.suffix != ".json" or path.name.endswith(".tmp"):
            continue
        try:
            entry = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue  # 声明可能正在原子替换，跳过本次
        if not isinstance(entry, dict):
            continue
        timestamp = entry.get("timestamp")
        fresh = True
        if isinstance(timestamp, (int, float)):
            fresh = (now - float(timestamp)) <= stale_after
        item = _declaration(entry, source.name, fresh)
        if item is not None:
            found.append(item)
    return found


def _scan_peers(source: SourceConfig, now: float) -> list[Declaration]:
    path = Path(source.path or "")
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise SourceScanError(f"读取 peer 表失败：{path}：{exc}") from exc
    except ValueError as exc:
        raise SourceScanError(f"peer 表不是合法 JSON：{path}：{exc}") from exc
    entries = payload.get("nodes") if isinstance(payload, dict) else payload
    if not isinstance(entries, list):
        raise SourceScanError(f"peer 表格式不支持：{path}")
    found: list[Declaration] = []
    for entry in entries:
        if isinstance(entry, dict):
            item = _declaration(entry, source.name, True)
            if item is not None:
                found.append(item)
    return found


def _scan_cmd(source: SourceConfig, now: float) -> list[Declaration]:
    try:
        proc = subprocess.run(
            list(source.argv),
            capture_output=True,
            text=True,
            timeout=CMD_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SourceScanError(f"命令执行失败：{source.argv[0]}：{exc}") from exc
    if proc.returncode != 0:
        raise SourceScanError(f"命令返回 {proc.returncode}：{proc.stderr.strip()[:200]}")
    try:
        payload = json.loads(proc.stdout)
    except ValueError as exc:
        raise SourceScanError(f"命令输出不是 JSON：{exc}") from exc
    entries = payload.get("nodes") if isinstance(payload, dict) else payload
    if not isinstance(entries, list):
        raise SourceScanError("命令输出既不是数组，也没有 nodes 数组")
    found: list[Declaration] = []
    for entry in entries:
        if isinstance(entry, dict):
            item = _declaration(entry, source.name, True)
            if item is not None:
                found.append(item)
    return found


def scan_source(source: SourceConfig, *, stale_after: float, now: float) -> list[Declaration]:
    """扫描单个数据源；失败抛 SourceScanError，由调用方决定降级。"""
    if source.type == "dir":
        return _scan_dir(source, stale_after, now)
    if source.type == "peers":
        return _scan_peers(source, now)
    return _scan_cmd(source, now)


def describe_source(source: SourceConfig) -> dict:
    payload = {"name": source.name, "type": source.type}
    if source.path:
        payload["path"] = source.path
    if source.argv:
        payload["argv"] = list(source.argv)
    return payload
