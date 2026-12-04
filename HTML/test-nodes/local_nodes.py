#!/usr/bin/env python3
"""本机 MSP 测试节点启动器（Windows / Linux 通用）。

在一个进程里启动若干个**真实** MSPNode，供 msp-graph 的“测试网络”使用：

- 固定端口：默认 7301 / 7302 / 7303；
- 共享目录发现：test-nodes/.nodes，零配置互相发现；
- 每个节点一个 echo 工具，用于验证“发现 → 握手 → tool_call → tool_result”；
- 只监听 127.0.0.1，不对外暴露。

这是依赖 msp-py 的真实 MSP 示例。3 节点轻量演示请用
``test-nodes/local_nodes_3.py``（纯 TCP、无第三方依赖）。

单独开一个进程内的三个节点（而不是三个进程），是为了让“两个节点互相调用”
这件事在一个终端里就能验证完；MSP 本身不在乎 node 在哪个进程里。

关于固定端口：msp-py 0.1.0 的 TransportRegistry.listen_all() 写死调用
transport.listen({})，端口只能由系统动态分配，没有配置入口（见 msp_demo/README）。
这里在**本进程内**把每个节点的 listen_all 换成本地实现，不改动已安装的 msp 包。

依赖：msp-py（本机装在 msp_demo 的 venv 里）。若当前解释器没有 msp，
脚本会自动改用 msp_demo 的 venv 解释器重新执行。

用法::

    python test-nodes/local_nodes.py                 # alpha/beta/gamma, 7301-7303
    python test-nodes/local_nodes.py --ports 7601,7602,7603
    python test-nodes/local_nodes.py --ids n1,n2     # 任意 [a-z0-9_-]+ 的 id
"""
from __future__ import annotations

import argparse
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_NODES_DIR = HERE / ".nodes"
HOST = "127.0.0.1"
DEFAULT_IDS = ("test-alpha", "test-beta", "test-gamma")
DEFAULT_PORTS = (7301, 7302, 7303)

#: 本机已知装了 msp-py 的解释器（可用环境变量 MSP_VENV_PY 覆盖）
PY_CANDIDATES = (
    os.environ.get("MSP_VENV_PY", ""),
    r"D:\DELL\Code\课堂助手\其他文件\msp_demo\.venv\Scripts\python.exe",
)


# ----------------------------------------------------------------------
# 解释器守卫：没有 msp 就改用 demo 的 venv 重新执行
# ----------------------------------------------------------------------

def _usage_hint() -> None:
    print(
        "\n[错误] 找不到 msp 包。本脚本需要 msp-py 0.1.0。\n"
        "  方式一：用装了 msp 的解释器运行，例如\n"
        f"      {PY_CANDIDATES[1]} {Path(__file__).resolve()}\n"
        "  方式二：设置环境变量 MSP_VENV_PY 指向该解释器，再运行\n"
        "  方式三：pip install msp-py（私有仓库，需要凭据）\n",
        flush=True,
    )


def _bootstrap_interpreter() -> None:
    try:
        import msp  # noqa: F401
        return
    except ImportError:
        pass

    if os.environ.get("MSP_TEST_REEXEC") == "1":
        _usage_hint()
        raise SystemExit(1)

    for cand in PY_CANDIDATES:
        py = Path(cand) if cand else None
        if not py or not py.exists():
            continue
        if py.resolve() == Path(sys.executable).resolve():
            continue
        print(f"[bootstrap] 当前解释器没有 msp，改用：{py}", flush=True)
        env = dict(os.environ, MSP_TEST_REEXEC="1",
                   PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        rc = subprocess.call(
            [str(py), str(Path(__file__).resolve()), *sys.argv[1:]],
            env=env,
        )
        raise SystemExit(rc)

    _usage_hint()
    raise SystemExit(1)


_bootstrap_interpreter()

from msp import MSPNode, Preset  # noqa: E402  必须在守卫之后导入

#: 测试网络节点只做两件事：互相发现、提供 echo。eager 是为了启动即建连。
TEST_PRESET = Preset(
    name="TEST_PEER",
    discovery=frozenset({"directory"}),
    presence=frozenset({"directory"}),
    transports=frozenset({"tcp"}),
    patterns=frozenset({"msp/request-reply", "msp/publish-subscribe"}),
    primary_transport="tcp",
    capabilities=frozenset({"pub", "sub", "req", "rep"}),
    connect_policy="eager",
)

#: 发现轮询调快（Windows 上 watchdog 看不见原子宣告，只能靠轮询）。
#: stale_after 放宽到 60 s：即使某次续租失败，也不会立刻被判死。
TEST_CONFIG = {
    "connect_backoff": 2.0,
    "discovery": {"directory": {"poll_interval": 2.0, "stale_after": 60.0}},
    "presence": {"directory": {"renew_interval": 4.0}},
}


def log(tag: str, msg: str = "") -> None:
    stamp = time.strftime("%H:%M:%S")
    print(f"[{stamp}] [{tag}] {msg}" if msg else f"[{stamp}] [{tag}]", flush=True)


def harden_declaration_writes() -> None:
    """给声明续租加一层重试，规避 msp-py 0.1.0 在 Windows 上的已知缺陷。

    msp/presence/directory.py 的续租线程用 ``os.replace(tmp, <id>.json)``
    做原子写入；Windows 上这会偶发 ``PermissionError [WinError 5]``，而该
    线程没有异常保护 —— 一触发就退出，本节点随后会被对端判死（见
    msp_demo/README「6. Windows 上…」）。这里在**本进程内**包一层重试，
    不改动已安装的 msp 包。
    """
    from msp.presence.directory import DirectoryWrite

    original = DirectoryWrite._write

    def write_with_retry(self, declaration: dict) -> None:
        for attempt in range(6):
            try:
                return original(self, declaration)
            except PermissionError:
                time.sleep(0.05 * (attempt + 1))
        log("警告", f"{self.self_node_id} 声明续租连续失败，等待下一轮重试")

    DirectoryWrite._write = write_with_retry


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((HOST, port))
            return True
        except OSError:
            return False


def pin_tcp_port(node: MSPNode, port: int) -> None:
    """把该节点的 TCP 后端钉在指定端口（仅本进程生效）。"""
    registry = node.transport

    def listen_all() -> dict:
        result = {}
        for ttype, transport in registry.items():
            addr = transport.listen({"host": HOST, "port": port}) if ttype == "tcp" \
                else transport.listen({})
            registry._endpoints[ttype] = addr   # 与 msp 自身实现保持一致
            result[ttype] = addr
        return result

    registry.listen_all = listen_all


def build_node(node_id: str, port: int, nodes_dir: Path) -> MSPNode:
    node = MSPNode(
        node_id,
        preset=TEST_PRESET,
        nodes_dir=str(nodes_dir),
        config=TEST_CONFIG,
    )
    pin_tcp_port(node, port)

    @node.tool("echo", "回显参数，用于验证链路")
    def echo(**kwargs):
        return {"node": node_id, "echo": kwargs}

    node.on_connected(
        lambda peer_id, manifest: log("连接", f"{node_id} <- {peer_id}")
    )
    node.on_disconnected(
        lambda peer_id: log("断开", f"{node_id} x {peer_id}")
    )
    return node


def wait_mesh(nodes: list[MSPNode], timeout: float = 25.0) -> bool:
    """等到每个节点都连上其余所有节点。"""
    need = len(nodes) - 1
    deadline = time.time() + timeout
    while time.time() < deadline:
        if all(len(node.connections()) >= need for node in nodes):
            return True
        time.sleep(0.3)
    return False


def self_test(nodes: list[MSPNode]) -> None:
    """跨节点调一次 echo，验证 tool_call 往返。"""
    caller, callee = nodes[0], nodes[1]
    result = caller.call(callee.node_id, "echo", {"from": caller.node_id,
                                                  "msg": "hello"})
    if result.is_error:
        log("自检", f"echo 调用失败：{result.error}")
    else:
        log("自检", f"{caller.node_id} -> {callee.node_id} echo 返回 {result.unwrap()}")


def parse_specs(ids_arg: str, ports_arg: str):
    ids = [item.strip() for item in ids_arg.split(",") if item.strip()]
    ports = [int(item.strip()) for item in ports_arg.split(",") if item.strip()]
    if len(ids) != len(ports):
        raise SystemExit(f"--ids 与 --ports 数量不一致：{len(ids)} vs {len(ports)}")
    for node_id in ids:
        if not all(ch.islower() or ch.isdigit() or ch in "-_" for ch in node_id):
            raise SystemExit(f"非法 node_id（只允许 [a-z0-9_-]）：{node_id}")
    return list(zip(ids, ports))


def main() -> int:
    parser = argparse.ArgumentParser(description="启动本机 MSP 测试节点")
    parser.add_argument("--ids", default=",".join(DEFAULT_IDS), help="逗号分隔的 node_id")
    parser.add_argument("--ports", default=",".join(map(str, DEFAULT_PORTS)),
                        help="逗号分隔的监听端口")
    parser.add_argument("--nodes-dir", default=str(DEFAULT_NODES_DIR),
                        help="共享发现目录")
    parser.add_argument("--no-self-test", action="store_true", help="跳过 echo 自检")
    args = parser.parse_args()

    specs = parse_specs(args.ids, args.ports)
    nodes_dir = Path(args.nodes_dir)
    nodes_dir.mkdir(parents=True, exist_ok=True)

    busy = [port for _, port in specs if not port_free(port)]
    if busy:
        raise SystemExit(f"端口被占用：{busy}（先停掉旧节点，或用 --ports 换一组）")

    log("启动", f"{len(specs)} 个节点 · 声明目录 {nodes_dir}")
    harden_declaration_writes()
    nodes: list[MSPNode] = []
    try:
        for node_id, port in specs:
            node = build_node(node_id, port, nodes_dir)
            node.start(settle=False)
            nodes.append(node)
            log("就绪", f"{node_id:12s} {node.endpoint}")

        if not wait_mesh(nodes):
            log("警告", "25 秒内没有形成全连接，仍继续运行（可能是对端声明过期）")

        log("网络", "已完成建连")
        for node in nodes:
            peers = node.connections()
            log("状态", f"{node.node_id:12s} 邻居={node.neighbors()} 连接={peers}")
        if not args.no_self_test and len(nodes) >= 2:
            self_test(nodes)

        log("运行", "保持运行中，Ctrl+C 退出")
        while not _STOP:
            time.sleep(0.5)
    except KeyboardInterrupt:
        log("退出", "收到 Ctrl+C")
    finally:
        for node in reversed(nodes):
            try:
                node.stop()
            except Exception:  # noqa: BLE001  退出路径不抛错
                pass
        log("退出", "节点已停止，声明文件已撤销")
    return 0


if __name__ == "__main__":
    _STOP = False

    def _handle_stop(*_args) -> None:  # SIGTERM / 强杀前的一手
        global _STOP
        _STOP = True

    for _sig in ("SIGTERM", "SIGBREAK"):
        if hasattr(signal, _sig):
            signal.signal(getattr(signal, _sig), _handle_stop)
    raise SystemExit(main())
