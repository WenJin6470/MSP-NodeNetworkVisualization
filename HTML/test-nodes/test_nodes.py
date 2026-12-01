#!/usr/bin/env python3
"""Three tiny local MSP nodes used to exercise the graph UI.

They are real MSPNode instances: manual discovery, TCP loopback, eager
connections, and one echo tool each. They are intentionally local-only.
"""
from __future__ import annotations

import json
import signal
import time
from pathlib import Path

from msp import MSPNode, Preset

PEERS = "/etc/msp-test/peers.json"
NODE_DIR = Path("/var/lib/msp-test/nodes")
NODE_SPECS = [
    ("test-alpha", 7301),
    ("test-beta", 7302),
    ("test-gamma", 7303),
]

PRESET = Preset(
    name="TEST_PEER",
    discovery=frozenset({"manual"}),
    presence=frozenset(),
    transports=frozenset({"tcp"}),
    patterns=frozenset({"msp/request-reply"}),
    primary_transport="tcp",
    capabilities=frozenset({"req", "rep"}),
    connect_policy="eager",
)

stop = False


def _handle_stop(signum, frame):  # noqa: ARG001
    global stop
    stop = True


def build(node_id: str, port: int) -> MSPNode:
    nodes_dir = NODE_DIR / node_id
    nodes_dir.mkdir(parents=True, exist_ok=True)
    node = MSPNode(
        node_id,
        preset=PRESET,
        nodes_dir=str(nodes_dir),
        config={
            "listen": {"tcp": {"host": "127.0.0.1", "port": port}},
            "discovery": {
                "manual": {"source": PEERS, "poll_interval": 5.0}
            },
            "grants": {
                "*": {
                    "req": ["echo"],
                    "pub": False,
                    "sub": False,
                    "rep": True,
                }
            },
        },
    )

    @node.tool("echo", "回显参数，用于验证链路")
    def echo(**kwargs):
        return {"node": node_id, "echo": kwargs}

    return node


def main() -> int:
    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    nodes = []
    for node_id, port in NODE_SPECS:
        node = build(node_id, port)
        node.start(settle=True)
        nodes.append(node)
        print(f"test node {node_id} listening on 127.0.0.1:{port}", flush=True)

    while not stop:
        time.sleep(1)

    for node in reversed(nodes):
        try:
            node.stop()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
