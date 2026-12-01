"""TCP 探活。

只做“能不能建连”，不做 MSP 握手——这是只读展示工具的边界。
端点不是 host:port（例如 UDS 路径）时返回 None，表示“无法探活”。
"""
from __future__ import annotations

import socket


def probe_endpoint(endpoint: str, timeout: float = 0.8) -> bool | None:
    """返回 True/False 表示 TCP 可达性；None 表示不可探活。"""
    if not endpoint or ":" not in endpoint:
        return None
    host, _, port_text = endpoint.rpartition(":")
    if not host or not port_text.isdigit():
        return None
    try:
        with socket.create_connection((host, int(port_text)), timeout=timeout):
            return True
    except OSError:
        return False
