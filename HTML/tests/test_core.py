"""核心逻辑测试：数据源、图构建、overlay、hub 存储、HTTP 契约。

运行：``python -m unittest discover -s tests -v``
"""
from __future__ import annotations

import json
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mspgraph import httpd  # noqa: E402
from mspgraph.agent import AgentService  # noqa: E402
from mspgraph.config import AgentConfig, HubConfig, SourceConfig, load_agent_config  # noqa: E402
from mspgraph.graph import build_local_graph, make_node_id  # noqa: E402
from mspgraph.hub import HubService  # noqa: E402
from mspgraph.sources import scan_source  # noqa: E402
from mspgraph.store import HubStore, ReportError  # noqa: E402


def write_decl(directory: Path, node_id: str, port: int, timestamp: float | None = None) -> Path:
    payload = {
        "node_id": node_id,
        "endpoint": {"transport_type": "tcp", "address": {"host": "127.0.0.1", "port": port}},
    }
    if timestamp is not None:
        payload["timestamp"] = timestamp
    path = directory / f"{node_id}.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def open_listener() -> tuple[socket.socket, int]:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(8)
    return sock, sock.getsockname()[1]


def closed_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class SourceTests(unittest.TestCase):
    def test_dir_fresh_and_stale(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            now = time.time()
            write_decl(directory, "fresh", 7301, now)
            write_decl(directory, "stale", 7302, now - 3600)
            source = SourceConfig(name="网络 A", type="dir", path=str(directory))
            decls = scan_source(source, stale_after=60, now=now)
            by_id = {d.node_id: d for d in decls}
            self.assertTrue(by_id["fresh"].fresh)
            self.assertFalse(by_id["stale"].fresh)
            self.assertEqual(by_id["fresh"].endpoint, "127.0.0.1:7301")

    def test_peers_ignores_timestamp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "peers.json"
            path.write_text(json.dumps([{
                "node_id": "pi",
                "endpoint": {"transport_type": "tcp", "address": {"host": "100.64.0.1", "port": 7100}},
                "timestamp": 0,
            }]), encoding="utf-8")
            source = SourceConfig(name="主通道", type="peers", path=str(path))
            decls = scan_source(source, stale_after=60, now=time.time())
            self.assertEqual(len(decls), 1)
            self.assertTrue(decls[0].fresh)

    def test_missing_dir_raises(self) -> None:
        source = SourceConfig(name="x", type="dir", path=str(Path(tempfile.gettempdir()) / "nope-msp"))
        with self.assertRaises(Exception):
            scan_source(source, stale_after=60, now=time.time())


class GraphTests(unittest.TestCase):
    def test_ids_status_and_edges(self) -> None:
        listener, port = open_listener()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                now = time.time()
                write_decl(directory, "a", port, now)
                write_decl(directory, "b", port, now)
                write_decl(directory, "c", closed_port(), now)
                source = SourceConfig(name="网络 A", type="dir", path=str(directory))
                decls = scan_source(source, stale_after=60, now=now)
                graph = build_local_graph(
                    site="school-a", device="dev1", declarations=decls,
                    probe_enabled=True, probe_timeout=0.5, now=now, edge_clique_max=8,
                )
                ids = {n["node_id"]: n for n in graph["nodes"]}
                self.assertEqual(ids["a"]["id"], make_node_id("school-a", "dev1", "a"))
                self.assertEqual(ids["a"]["status"], "online")
                self.assertEqual(ids["c"]["status"], "offline")
                self.assertEqual(ids["a"]["channel"], "网络 A")
                self.assertTrue(ids["a"]["is_self"])
                self.assertEqual(len(graph["edges"]), 3)
                kinds = {e["kind"] for e in graph["edges"]}
                self.assertIn("discovered", kinds)
        finally:
            listener.close()

    def test_clique_cap(self) -> None:
        nodes = [{
            "id": make_node_id("s", "d", f"n{i}"), "node_id": f"n{i}", "device": "d",
            "source": "网络", "channel": "网络", "status": "online", "fresh": True,
        } for i in range(9)]
        from mspgraph.graph import auto_edges
        self.assertEqual(auto_edges(nodes, 8), [])
        self.assertEqual(len(auto_edges(nodes[:3], 8)), 3)

    def test_overlay_overrides_display_only_and_adds_static(self) -> None:
        now = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            write_decl(directory, "a", closed_port(), now)
            source = SourceConfig(name="网络 A", type="dir", path=str(directory))
            decls = scan_source(source, stale_after=60, now=now)
            overlay = {
                "nodes": [
                    {"node_id": "a", "label": "甲", "role": "测试节点", "endpoint": "9.9.9.9:1",
                     "status": "online", "channel": "改过的通道"},
                    {"id": "cloud", "node_id": "cloud", "discover": "static", "channel": "主通道",
                     "endpoint": "127.0.0.1:1", "check": {"type": "tcp", "host": "127.0.0.1", "port": 1}},
                ],
                "edges": [{"source": "a", "target": "cloud", "label": "静态边"}],
            }
            graph = build_local_graph(
                site="school-a", device="dev1", declarations=decls,
                probe_enabled=False, probe_timeout=0.2, now=now, overlay=overlay,
            )
            nodes = {n["node_id"]: n for n in graph["nodes"]}
            self.assertEqual(nodes["a"]["label"], "甲")
            # channel 必须等于数据源名，overlay 不能改写，否则网络筛选项会失真
            self.assertEqual(nodes["a"]["channel"], "网络 A")
            self.assertNotEqual(nodes["a"]["channel"], "改过的通道")
            self.assertEqual(nodes["a"]["endpoint"], decls[0].endpoint)  # 端点以实时数据为准
            self.assertNotEqual(nodes["a"]["status"], "online")  # 展示字段不能改写状态
            self.assertIn("cloud", nodes)
            self.assertEqual(nodes["cloud"]["device"], "static")
            self.assertEqual(len(graph["edges"]), 1)
            self.assertEqual(graph["edges"][0]["label"], "静态边")


class StoreTests(unittest.TestCase):
    def report(self, device: str, site: str = "school-a", node: str = "n1") -> dict:
        return {
            "proto": "msp-graph/1", "site": site, "device": device,
            "nodes": [{"node_id": node, "source": "网络 A", "endpoint": "127.0.0.1:7301",
                       "status": "online", "fresh": True}],
            "edges": [],
        }

    def test_site_filter_and_ttl(self) -> None:
        store = HubStore(site="school-a", accept_sites=("school-a",),
                         offline_after=30, forget_after=600)
        now = 1000.0
        store.put(self.report("dev1"), now=now)
        with self.assertRaises(ReportError):
            store.put(self.report("dev2", site="school-b"), now=now)
        self.assertEqual(store.devices(now)[0]["status"], "online")
        self.assertEqual(store.devices(now + 31)[0]["status"], "stale")
        store.prune(now + 700)
        self.assertEqual(store.devices(now + 700), [])

    def test_unknown_node_fields_dropped(self) -> None:
        store = HubStore(site="school-a", accept_sites=("school-a",))
        payload = self.report("dev")
        payload["nodes"][0]["secret"] = "x"
        store.put(payload, now=0)
        stored = store.snapshots(0)[0][0]["nodes"][0]
        self.assertNotIn("secret", stored)


class HubTests(unittest.TestCase):
    def test_merge_two_devices_and_overlay(self) -> None:
        overlay_path = None
        with tempfile.TemporaryDirectory() as tmp:
            overlay_path = Path(tmp) / "topology.json"
            overlay_path.write_text(json.dumps({
                "focus": "cloud",
                "nodes": [{"id": "cloud", "label": "cloud", "discover": "static",
                           "channel": "主通道", "endpoint": "127.0.0.1:1"}],
            }), encoding="utf-8")
            cfg = HubConfig(site="school-a", accept_sites=("school-a",), overlay=str(overlay_path))
            hub = HubService(cfg)
            for device, port in (("dev1", 7301), ("dev2", 7302)):
                hub.accept_report({
                    "proto": "msp-graph/1", "site": "school-a", "device": device,
                    "nodes": [{"node_id": "x", "source": "网络 A",
                               "endpoint": f"127.0.0.1:{port}", "status": "online", "fresh": True}],
                    "edges": [],
                })
            graph = hub.snapshot()
            self.assertEqual(len(graph["devices"]), 2)
            self.assertEqual(graph["view"], "global")
            ids = {n["id"] for n in graph["nodes"]}
            self.assertIn("school-a:dev1:x", ids)
            self.assertIn("school-a:dev2:x", ids)
            self.assertIn("cloud", ids)
            self.assertEqual(graph["focus_node"], "cloud")


class HttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = HubConfig(site="school-a", accept_sites=("school-a",), token="t0ken")
        self.hub = HubService(self.cfg)
        self.server = httpd.serve(
            role="hub", service=self.hub, web_dir=ROOT / "web",
            host="127.0.0.1", port=0, token="t0ken",
        )
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def post(self, payload: dict, token: str | None) -> int:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/report",
            data=json.dumps(payload).encode(),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status
        except urllib.error.HTTPError as exc:
            return exc.code

    def test_token_required(self) -> None:
        payload = {"proto": "msp-graph/1", "site": "school-a", "device": "dev",
                   "nodes": [], "edges": []}
        self.assertEqual(self.post(payload, None), 401)
        self.assertEqual(self.post(payload, "wrong"), 401)
        self.assertEqual(self.post(payload, "t0ken"), 202)

    def test_graph_endpoint(self) -> None:
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/graph", timeout=5) as response:
            graph = json.loads(response.read().decode())
        self.assertEqual(graph["view"], "overlay-only")
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/health", timeout=5) as response:
            health = json.loads(response.read().decode())
        self.assertEqual(health["role"], "hub")


class AgentTests(unittest.TestCase):
    def test_report_payload_shape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "nodes"
            directory.mkdir()
            write_decl(directory, "a", 7301, time.time())
            cfg = AgentConfig(
                site="school-a", device="dev1",
                sources=(SourceConfig(name="网络 A", type="dir", path=str(directory)),),
                probe_enabled=False,
            )
            agent = AgentService(cfg)
            payload = agent.report_payload()
            self.assertEqual(payload["proto"], "msp-graph/1")
            self.assertEqual(payload["device"], "dev1")
            self.assertEqual(len(payload["nodes"]), 1)
            self.assertEqual(payload["nodes"][0]["status"], "unknown")
            snapshot = agent.snapshot()
            self.assertEqual(snapshot["view"], "local-only")

    def test_config_relative_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "nodes").mkdir()
            cfg_path = base / "agent.json"
            cfg_path.write_text(json.dumps({
                "site": "s", "device": "d",
                "sources": [{"name": "A", "type": "dir", "path": "nodes"}],
            }), encoding="utf-8")
            cfg = load_agent_config(cfg_path)
            self.assertEqual(cfg.sources[0].path, str((base / "nodes").resolve()))


if __name__ == "__main__":
    unittest.main()
