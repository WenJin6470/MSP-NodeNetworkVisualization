#!/usr/bin/env python3
"""3 个轻量 TCP 测试节点，全部放在一个发现网络里。

用途：给 MSP 节点图做 3 节点布局 / 联调测试。它不是完整的 MSP
节点，只监听 TCP 并接受连接；图里的状态因此只代表“TCP 可达”，不代表完成
了 MSP 握手。这样不需要 msp-py，也不会产生真实 MSP 节点的全连接风暴。

行为：

- 监听 ``127.0.0.1:7401-7403``；
- 在 ``test-nodes/.nodes-3/`` 下写 3 个声明文件，每 5 秒刷新 timestamp；
- agent 配置 ``config/agent.local.json`` 只扫描这个目录，所以所有节点属于
  同一个 network（channel = ``测试网络``）。

用法::

    python test-nodes/local_nodes_3.py
    python test-nodes/local_nodes_3.py --refresh 2
    python test-nodes/local_nodes_3.py --base-port 8401
"""
from __future__ import annotations

import argparse
import json
import os
import selectors
import signal
import socket
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_COUNT = 3
DEFAULT_BASE_PORT = 7401
DEFAULT_REFRESH = 5.0
HOST = "127.0.0.1"
NODES_DIRNAME = ".nodes-3"

_STOP = False


def _handle_stop(*_args) -> None:
    global _STOP
    _STOP = True


def node_specs(count: int, base_port: int) -> list[tuple[str, int]]:
    return [(f"test-{index:03d}", base_port + index - 1) for index in range(1, count + 1)]


def write_declarations(
    directory: Path, specs: list[tuple[str, int]], now: float | None = None
) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    stamp = time.time() if now is None else now
    for node_id, port in specs:
        payload = {
            "node_id": node_id,
            "endpoint": {
                "transport_type": "tcp",
                "address": {"host": HOST, "port": port},
            },
            "timestamp": stamp,
        }
        target = directory / f"{node_id}.json"
        temporary = target.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, target)


def open_listeners(specs: list[tuple[str, int]]) -> list[socket.socket]:
    listeners: list[socket.socket] = []
    for node_id, port in specs:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((HOST, port))
        except OSError as exc:
            sock.close()
            for opened in listeners:
                opened.close()
            raise SystemExit(
                f"[错误] {node_id} 无法监听 {HOST}:{port}：{exc}\n"
                "       端口被占用时，用 --base-port 换一组端口，"
                "并同步修改 topology.json / agent 配置。"
            ) from exc
        sock.listen(64)
        sock.setblocking(False)
        listeners.append(sock)
    return listeners


def accept_ready(selector: selectors.BaseSelector) -> int:
    accepted = 0
    for key, _mask in selector.select(timeout=0.5):
        try:
            connection, _address = key.fileobj.accept()
        except OSError:
            continue
        connection.close()
        accepted += 1
    return accepted


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="启动 3 个轻量 TCP 测试节点")
    parser.add_argument("--count", type=int, default=DEFAULT_COUNT)
    parser.add_argument("--base-port", type=int, default=DEFAULT_BASE_PORT)
    parser.add_argument("--refresh", type=float, default=DEFAULT_REFRESH, help="声明刷新秒数")
    args = parser.parse_args(argv)

    if args.count <= 0:
        parser.error("--count 必须大于 0")
    if args.refresh < 0.5:
        parser.error("--refresh 不能小于 0.5 秒")

    specs = node_specs(args.count, args.base_port)
    nodes_dir = HERE / NODES_DIRNAME

    for sig in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, sig):
            signal.signal(getattr(signal, sig), _handle_stop)

    write_declarations(nodes_dir, specs)
    listeners = open_listeners(specs)
    selector = selectors.DefaultSelector()
    for sock in listeners:
        selector.register(sock, selectors.EVENT_READ)

    last_port = args.base_port + args.count - 1
    print(
        f"[3 nodes] 已启动 {args.count} 个 TCP 测试节点："
        f"{HOST}:{args.base_port}-{last_port}",
        flush=True,
    )
    print(f"[3 nodes] 声明目录：{nodes_dir}（每 {args.refresh:g}s 刷新）", flush=True)
    print("[3 nodes] 保持运行中，Ctrl+C 退出", flush=True)

    next_refresh = time.monotonic() + args.refresh
    try:
        while not _STOP:
            accept_ready(selector)
            if time.monotonic() >= next_refresh:
                write_declarations(nodes_dir, specs)
                next_refresh = time.monotonic() + args.refresh
    except KeyboardInterrupt:
        pass
    finally:
        selector.close()
        for sock in listeners:
            sock.close()
        print("[3 nodes] 已停止监听（声明文件保留，agent 会在 stale_after 后判过期）", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
