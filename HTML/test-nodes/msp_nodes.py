#!/usr/bin/env python3
"""N 个轻量 TCP 测试节点，按 MSP 节点注册目录的约定落盘。

用途：给 msp-graph 的「MSP 节点注册目录」做多节点压测/演示（默认 1000 个）。

行为：

- 监听 ``127.0.0.1:10001`` 起的连续端口（被占用自动顺延）；
- 在 ``HTML/.msp/nodes/`` 下写 ``<node_id>.json`` 声明，每 5 秒刷新 timestamp；
- ``config/agent.msp.json`` 扫描这个目录，所有节点属于同一个 network；
- 一万级端口用非阻塞 accept 轮询，不依赖 select（Windows 上 select 上限 512）。

声明格式（与 MSP 的 ``nodes_dir`` 约定一致）::

    {"node_id": "test-001",
     "endpoint": {"transport_type": "tcp",
                  "address": {"host": "127.0.0.1", "port": 10001}},
     "timestamp": 1796396804.6}

它不是完整的 MSP 节点：只监听、接受连接后立即关闭，不做 MSP 握手。
图里的“在线”只代表 TCP 可达，不代表完成握手。

用法::

    python test-nodes/msp_nodes.py                 # 1000 个
    python test-nodes/msp_nodes.py --count 100     # 100 个
    python test-nodes/msp_nodes.py --base-port 7401
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
#: MSP 节点注册目录：HTML/.msp/nodes（与启动器 .msp/nodes 同一约定）
MSP_NODES = HERE.parent / ".msp" / "nodes"
DEFAULT_COUNT = 1000
DEFAULT_BASE_PORT = 10001
DEFAULT_REFRESH = 5.0
HOST = "127.0.0.1"
NODE_PREFIX = "test-"

_STOP = False


def _handle_stop(*_args) -> None:
    global _STOP
    _STOP = True


def write_declarations(
    directory: Path, specs: list[tuple[str, int]], now: float | None = None
) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    stamp = time.time() if now is None else now
    current = {f"{node_id}.json" for node_id, _port in specs}
    # 只清理本脚本以前生成、这一轮不再需要的声明，别碰其它节点的 json
    for stale in directory.glob(f"{NODE_PREFIX}*.json"):
        if stale.name not in current:
            try:
                stale.unlink()
            except OSError:
                pass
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
        try:
            temporary.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            os.replace(temporary, target)
        except OSError:
            # 杀毒/索引器短暂占用文件时跳过本轮，别让一次写盘失败把 1000 个节点全带崩
            try:
                temporary.unlink()
            except OSError:
                pass


def open_listeners(count: int, base_port: int) -> list[tuple[str, int, socket.socket]]:
    """按顺序绑端口；被占用的端口直接跳过，保证凑够 count 个监听。

    返回 (node_id, port, socket)；node_id 按实际拿到的端口顺序编号。
    """
    opened: list[tuple[str, int, socket.socket]] = []
    port = base_port
    limit = base_port + max(1000, count * 3)
    skipped: list[int] = []
    while len(opened) < count:
        if port >= limit:
            for _node_id, _port, sock in opened:
                sock.close()
            raise SystemExit(
                f"[错误] 从 {base_port} 开始找不到 {count} 个空闲端口（已跳过 {len(skipped)} 个）。\n"
                "       用 --base-port 换一段端口。"
            )
        node_id = f"{NODE_PREFIX}{len(opened) + 1:03d}"
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((HOST, port))
        except OSError:
            sock.close()
            skipped.append(port)
            port += 1
            continue
        sock.listen(128)
        sock.setblocking(False)
        opened.append((node_id, port, sock))
        port += 1
    if skipped:
        print(f"[提示] 跳过被占用的端口：{', '.join(map(str, skipped))}", flush=True)
    return opened


def sweep_accepts(listeners: list[socket.socket]) -> int:
    """非阻塞地把所有待处理连接 accept 后立刻关闭。

    节点只用来表达“TCP 可达”，不需要读数据；accept 后马上 close 即可。
    Windows 上 select 最多 512 个 socket，所以这里用轮询而不是 selector。
    """
    accepted = 0
    for sock in listeners:
        try:
            connection, _address = sock.accept()
        except (BlockingIOError, OSError):
            continue
        try:
            connection.close()
        except OSError:
            pass
        accepted += 1
    return accepted


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="启动 N 个轻量 TCP 测试节点，并写 MSP 声明")
    parser.add_argument("--count", type=int, default=DEFAULT_COUNT)
    parser.add_argument("--base-port", type=int, default=DEFAULT_BASE_PORT)
    parser.add_argument("--refresh", type=float, default=DEFAULT_REFRESH, help="声明刷新秒数")
    parser.add_argument("--dir", default=str(MSP_NODES), help="声明目录（默认 HTML/.msp/nodes）")
    args = parser.parse_args(argv)

    if args.count <= 0:
        parser.error("--count 必须大于 0")
    if args.refresh < 0.5:
        parser.error("--refresh 不能小于 0.5 秒")

    nodes_dir = Path(args.dir).resolve()

    for sig in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, sig):
            signal.signal(getattr(signal, sig), _handle_stop)

    # 先占端口，再按实际端口写声明：避免端口冲突时留下过期声明
    opened = open_listeners(args.count, args.base_port)
    specs = [(node_id, port) for node_id, port, _sock in opened]
    listeners = [sock for _node_id, _port, sock in opened]
    write_declarations(nodes_dir, specs)

    first_port = min(port for _node_id, port, _sock in opened)
    last_port = max(port for _node_id, port, _sock in opened)
    print(
        f"[{args.count} nodes] 已启动 {args.count} 个 TCP 测试节点："
        f"{HOST}:{first_port}-{last_port}",
        flush=True,
    )
    print(f"[{args.count} nodes] MSP 声明目录：{nodes_dir}（每 {args.refresh:g}s 续租）", flush=True)
    print(f"[{args.count} nodes] 用 config/agent.msp.json 起 agent 即可看到这张图", flush=True)
    print("[节点] 保持运行中，Ctrl+C 退出", flush=True)

    next_refresh = time.monotonic() + args.refresh
    try:
        while not _STOP:
            sweep_accepts(listeners)
            if time.monotonic() >= next_refresh:
                try:
                    write_declarations(nodes_dir, specs)
                except Exception as exc:  # noqa: BLE001 - 一轮写失败不能让节点进程退出
                    print(f"[警告] 写声明失败，下一轮重试：{exc}", flush=True)
                next_refresh = time.monotonic() + args.refresh
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        for sock in listeners:
            sock.close()
        print("[节点] 已停止监听（声明文件保留，agent 会在 stale_after 后判过期）", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001 - 窗口被最小化时至少留一份崩溃日志
        import traceback

        log_path = MSP_NODES.parent / "run.log"
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text(traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
        raise
