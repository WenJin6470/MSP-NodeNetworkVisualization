# MSP 节点网可视化工具实现文档

> **版本**：v0.1
> **日期**：2026-11-29
> **定位**：这是一份“怎么做出来”的实现文档，不是需求/方案概览。
> **目标**：实现一个只读的 MSP 节点网可视化工具：主页是节点图，点击节点看详情；HTML 项目可独立运行，也可嵌入 PyQt / C++ Qt。
> **前提**：第一版不做写操作，不修改 MSP 节点，不暴露到公网。

---

## 1. 最终形态

```text
浏览器 / Qt WebEngine
        │
        ▼
HTML + Cytoscape.js 前端
        │  fetch /api/graph, /api/node/<id>
        ▼
Collector（FastAPI，127.0.0.1）
        │  读 mspctl status / peers.json / grants.json
        ▼
本机 MSP 节点
```

交付物：

```text
msp-graph/
├── index.html
├── src/
│   ├── main.js
│   ├── graph.js
│   ├── datasource.js
│   ├── details.js
│   ├── filters.js
│   └── styles.css
├── vendor/
│   ├── cytoscape.min.js
│   └── cytoscape-fcose.min.js
├── data/
│   └── sample-graph.json
├── backend/
│   ├── collector.py
│   ├── graph_builder.py
│   ├── msp_adapter.py
│   └── requirements.txt
├── qt/
│   ├── pyqt_app.py
│   └── cpp_app/
└── docs/
    └── 实现文档.md
```

---

## 2. 技术选型

| 层 | 选择 | 原因 |
|---|---|---|
| 图渲染 | **Cytoscape.js** | 几十到几百节点足够；事件、样式、布局成熟；Canvas/SVG 都可 |
| 布局 | `cytoscape-fcose` | 力导向，接近参考图；支持固定节点 |
| 前端 | 原生 HTML + CSS + ES Modules | 不引入框架；可直接静态部署；Qt 易嵌入 |
| 数据服务 | Python + FastAPI + Uvicorn | 本机只读采集；和现有 MSP 生态一致 |
| 采集 | `mspctl status` + peers/grants 文件 | 第一版不侵入 MSP 节点 |
| Qt | Qt WebEngine（PyQt6/PySide6/C++ Qt6） | 直接复用 HTML 页面 |
| 打包 | 本地 vendored JS，无 CDN | 离线可用 |

---

## 3. 实现步骤总览

| 阶段 | 产出 | 关键文件 |
|---|---|---|
| P0 | 静态样例图，能点开详情 | `index.html`、`src/graph.js`、`data/sample-graph.json` |
| P1 | Collector 读本机 MSP 状态 | `backend/collector.py`、`msp_adapter.py` |
| P2 | 前端接真实 API，焦点图/全量图 | `src/datasource.js`、`src/main.js` |
| P3 | 筛选、搜索、边详情、刷新 | `src/filters.js`、`src/details.js` |
| P4 | PyQt / C++ Qt 嵌入 | `qt/pyqt_app.py`、`qt/cpp_app/` |
| P5 | 多主机聚合、只读鉴权 | `backend/collector.py` 扩展 |

---

## 4. P0：静态 HTML + Cytoscape

### 4.1 `index.html`

```html
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>MSP 节点网</title>
  <link rel="stylesheet" href="src/styles.css">
</head>
<body>
  <header class="topbar">
    <strong>MSP 节点网</strong>
    <span id="status">加载中…</span>
    <input id="search" placeholder="搜索 node_id / role / endpoint">
    <select id="viewMode">
      <option value="focus">焦点图</option>
      <option value="all">全量图</option>
    </select>
    <button id="refresh">刷新</button>
  </header>

  <main class="layout">
    <section id="graph" class="graph"></section>
    <aside id="details" class="details" hidden></aside>
  </main>

  <footer class="legend">
    <span class="dot focus"></span>焦点
    <span class="dot online"></span>在线
    <span class="dot offline"></span>离线
    <span class="line discovered"></span>已发现
    <span class="line connected"></span>已连接
  </footer>

  <script src="vendor/cytoscape.min.js"></script>
  <script src="vendor/cytoscape-fcose.min.js"></script>
  <script type="module" src="src/main.js"></script>
</body>
</html>
```

### 4.2 `src/graph.js`

初始化 Cytoscape：

```js
let cy;

export function createGraph(container) {
  cy = cytoscape({
    container,
    elements: [],
    style: [
      {
        selector: 'node',
        style: {
          'background-color': '#8fb8e8',
          'border-color': '#4a78b8',
          'border-width': 1,
          'width': 26,
          'height': 26,
          'label': 'data(label)',
          'font-size': 10,
          'color': '#24415f',
          'text-valign': 'bottom',
          'text-margin-y': 4,
          'text-opacity': 0.85,
        },
      },
      {
        selector: 'node.focus',
        style: {
          'background-color': '#d9534f',
          'border-color': '#a94442',
          'border-width': 2,
          'width': 34,
          'height': 34,
          'color': '#7a1f1f',
          'font-weight': 'bold',
        },
      },
      {
        selector: 'node.offline',
        style: {
          'background-color': '#b8c2cc',
          'border-color': '#8a97a6',
          'opacity': 0.55,
        },
      },
      {
        selector: 'node.error',
        style: {
          'border-color': '#d9534f',
          'border-width': 3,
        },
      },
      {
        selector: 'edge',
        style: {
          'width': 1.2,
          'line-color': '#9bb8d8',
          'curve-style': 'bezier',
          'opacity': 0.7,
        },
      },
      {
        selector: 'edge.discovered',
        style: {
          'line-style': 'dashed',
          'line-color': '#b7c9dd',
          'opacity': 0.55,
        },
      },
      {
        selector: 'edge.connected',
        style: {
          'line-style': 'solid',
          'line-color': '#6f9bc9',
          'width': 1.8,
          'opacity': 0.9,
        },
      },
      {
        selector: 'edge.error',
        style: {
          'line-style': 'dashed',
          'line-color': '#d9534f',
          'opacity': 0.8,
        },
      },
    ],
    layout: { name: 'preset' },
  });

  cy.on('tap', 'node', (event) => {
    const id = event.target.id();
    window.location.hash = `#/node/${encodeURIComponent(id)}`;
  });

  cy.on('tap', 'edge', (event) => {
    const edge = event.target.data();
    window.dispatchEvent(new CustomEvent('msp-edge-selected', { detail: edge }));
  });

  return cy;
}

export function renderGraph(graph) {
  const elements = [];
  for (const node of graph.nodes) {
    elements.push({
      group: 'nodes',
      data: { ...node, id: node.id, label: node.label || node.id },
      classes: [
        node.id === graph.focus_node ? 'focus' : '',
        node.status === 'offline' ? 'offline' : '',
        node.status === 'error' ? 'error' : '',
      ].filter(Boolean).join(' '),
    });
  }
  for (const edge of graph.edges) {
    elements.push({
      group: 'edges',
      data: { ...edge, id: edge.id || `${edge.source}->${edge.target}` },
      classes: edge.kind === 'connected' ? 'connected' : 'discovered',
    });
  }

  cy.elements().remove();
  cy.add(elements);
  cy.layout({
    name: 'fcose',
    animate: true,
    animationDuration: 350,
    randomize: false,
    fit: true,
    padding: 40,
  }).run();
}
```

### 4.3 `src/main.js`

```js
import { createGraph, renderGraph } from './graph.js';
import { getGraph, getNode } from './datasource.js';
import { renderNodeDetails, hideDetails } from './details.js';

const cy = createGraph(document.getElementById('graph'));
let state = { graph: null, focus: null, mode: 'focus' };

async function load() {
  const graph = await getGraph(state.focus, state.mode);
  state.graph = graph;
  renderGraph(graph);
  document.getElementById('status').textContent =
    `节点 ${graph.nodes.length} / 边 ${graph.edges.length} · ${graph.generated_at}`;
}

window.addEventListener('hashchange', async () => {
  const match = location.hash.match(/^#\/node\/(.+)$/);
  if (!match) {
    hideDetails();
    return;
  }
  const id = decodeURIComponent(match[1]);
  const node = await getNode(id);
  renderNodeDetails(node);
});

document.getElementById('refresh').addEventListener('click', load);
document.getElementById('viewMode').addEventListener('change', (e) => {
  state.mode = e.target.value;
  load();
});
document.getElementById('search').addEventListener('input', (e) => {
  const q = e.target.value.trim().toLowerCase();
  cy.nodes().forEach((n) => {
    const text = `${n.id()} ${n.data('role') || ''} ${n.data('endpoint') || ''}`.toLowerCase();
    n.style('display', q && !text.includes(q) ? 'none' : 'element');
  });
});

load();
setInterval(load, 5000);
```

### 4.4 焦点图 vs 全量图

```js
export function focusGraph(graph, focusId) {
  if (!focusId) return graph;
  const keep = new Set([focusId]);
  graph.edges.forEach((e) => {
    if (e.source === focusId) keep.add(e.target);
    if (e.target === focusId) keep.add(e.source);
  });
  const nodes = graph.nodes.filter((n) => keep.has(n.id));
  const edges = graph.edges.filter((e) => keep.has(e.source) && keep.has(e.target));
  return { ...graph, focus_node: focusId, nodes, edges };
}
```

- 默认 `focus` 模式：红色焦点 + 一跳邻居；
- 切换 `all` 显示全量；
- 双击节点可把该节点设为焦点（`state.focus = id; load()`）。

---

## 5. 数据契约

### 5.1 `graph.json`

```json
{
  "generated_at": "2026-11-29T15:00:00+08:00",
  "focus_node": "pi",
  "nodes": [
    {
      "id": "pi",
      "label": "pi",
      "role": "node",
      "status": "online",
      "transport": "tcp",
      "endpoint": "100.64.0.1:7100",
      "preset": "TAILNET_PEER",
      "capabilities": ["req", "rep", "pub", "sub"],
      "tools": ["system_info", "service_status", "recent_errors"],
      "last_seen": "2026-11-29T14:59:55+08:00",
      "metrics": {"connections": 1, "tool_calls": 12, "errors": 0}
    }
  ],
  "edges": [
    {
      "id": "pi->cloud",
      "source": "pi",
      "target": "cloud",
      "kind": "connected",
      "transport": "tcp",
      "status": "ok",
      "rtt_ms": 12,
      "since": "2026-11-29T14:00:00+08:00",
      "last_activity": "2026-11-29T14:59:50+08:00"
    }
  ]
}
```

### 5.2 字段来源

| 字段 | 来源 |
|---|---|
| `id` / `role` | MSP 节点身份 / `mspctl status` |
| `endpoint` | `listen` 或 peers 条目 |
| `preset` / `capabilities` / `tools` | 节点 manifest（第一版可留空） |
| `edges.discovered` | `neighbors` / peers |
| `edges.connected` | `connections` |
| `rtt_ms` / `last_activity` | 心跳、握手、调用统计 |
| `status` | online / offline / error |

> 第一版不要求完整 manifest。`mspctl status` 能提供 role / listen / neighbors / connections / metrics；tools/capabilities 可作为 P2/P3 增强，来源是节点库的 `fetch_manifest()` 或 Collector 内置节点。

---

## 6. P1：Collector

### 6.1 `backend/requirements.txt`

```text
fastapi
uvicorn[standard]
```

### 6.2 `backend/msp_adapter.py`

```python
import json
import subprocess
import time
from pathlib import Path

MSPCTL = "/usr/local/bin/mspctl"
PEERS = Path("/etc/msp/peers.json")
GRANTS = Path("/etc/msp/grants.json")


def _run_status() -> dict:
    proc = subprocess.run(
        [MSPCTL, "status"],
        capture_output=True,
        text=True,
        timeout=8,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "mspctl failed").strip())
    return json.loads(proc.stdout)


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def local_snapshot() -> dict:
    status = _run_status()
    peers = _read_json(PEERS) or []
    grants = _read_json(GRANTS) or {}

    nodes = []
    edges = []
    seen = set()

    role = status.get("role") or "unknown"
    listen = status.get("listen") or {}
    listen_tcp = listen.get("tcp") or {}
    address = listen_tcp.get("address") or {}
    node_id = role
    nodes.append({
        "id": node_id,
        "label": node_id,
        "role": role,
        "status": "online",
        "transport": "tcp",
        "endpoint": f"{address.get('host')}:{address.get('port')}",
        "last_seen": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "metrics": status.get("metrics") or {},
    })
    seen.add(node_id)

    for peer in peers:
        pid = peer.get("node_id")
        if not pid or pid in seen:
            continue
        endpoint = peer.get("endpoint") or {}
        addr = endpoint.get("address") or {}
        nodes.append({
            "id": pid,
            "label": pid,
            "role": "peer",
            "status": "unknown",
            "transport": endpoint.get("transport_type"),
            "endpoint": f"{addr.get('host')}:{addr.get('port')}",
            "last_seen": None,
        })
        seen.add(pid)

    for peer in peers:
        pid = peer.get("node_id")
        if not pid or pid == node_id:
            continue
        edges.append({
            "id": f"{node_id}->{pid}",
            "source": node_id,
            "target": pid,
            "kind": "discovered",
            "transport": (peer.get("endpoint") or {}).get("transport_type"),
            "status": "unknown",
        })

    # neighbors = 已发现但未必连接；connections = 已连接
    for pid in status.get("neighbors") or []:
        if pid == node_id:
            continue
        edges.append({
            "id": f"{node_id}->{pid}",
            "source": node_id,
            "target": pid,
            "kind": "discovered",
            "transport": "tcp",
            "status": "discovered",
        })

    for conn in status.get("connections") or []:
        pid = conn.get("node_id") or conn.get("peer") or conn.get("id")
        if not pid:
            continue
        edges.append({
            "id": f"{node_id}->{pid}",
            "source": node_id,
            "target": pid,
            "kind": "connected",
            "transport": conn.get("transport_type") or "tcp",
            "status": "ok",
            "since": conn.get("since"),
            "rtt_ms": conn.get("rtt_ms"),
        })

    # 同一个 pair 以 connected 覆盖 discovered
    dedup = {}
    for edge in edges:
        key = (edge["source"], edge["target"])
        if key not in dedup or edge["kind"] == "connected":
            dedup[key] = edge

    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "focus_node": node_id,
        "nodes": nodes,
        "edges": list(dedup.values()),
        "grants_summary": {k: v.get("req", []) for k, v in grants.items() if isinstance(v, dict)}
        if isinstance(grants, dict) else {},
    }
```

> 以上是采集骨架。真实实现要按当前 `mspctl status` 的实际 JSON 字段调整；`connections` 的字段名以现场为准。第一版可以只做 `neighbors`/`connections`，manifest 留空。

### 6.3 `backend/graph_builder.py`

```python
def build_graph(snapshot: dict, focus: str | None = None, mode: str = "focus") -> dict:
    nodes = {n["id"]: n for n in snapshot["nodes"]}
    edges = snapshot["edges"]

    if focus:
        neighbors = {focus}
        for edge in edges:
            if edge["source"] == focus:
                neighbors.add(edge["target"])
            if edge["target"] == focus:
                neighbors.add(edge["source"])
        nodes = {k: v for k, v in nodes.items() if k in neighbors}
        edges = [e for e in edges if e["source"] in neighbors and e["target"] in neighbors]

    # 节点状态：已连接=online；只发现未连接=unknown/offline
    connected = set()
    for edge in edges:
        if edge["kind"] == "connected":
            connected.add(edge["source"])
            connected.add(edge["target"])
    for node in nodes.values():
        if node["id"] in connected:
            node["status"] = "online"
        elif node["status"] == "unknown":
            node["status"] = "offline"

    return {
        **snapshot,
        "focus_node": focus or snapshot.get("focus_node"),
        "nodes": list(nodes.values()),
        "edges": edges,
    }
```

### 6.4 `backend/collector.py`

```python
from fastapi import FastAPI, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from .graph_builder import build_graph
from .msp_adapter import local_snapshot

app = FastAPI(title="MSP Graph Collector")
ROOT = Path(__file__).resolve().parent.parent

_cache = {"at": 0.0, "snapshot": None}


def snapshot():
    import time
    now = time.monotonic()
    if _cache["snapshot"] is None or now - _cache["at"] > 3:
        _cache["snapshot"] = local_snapshot()
        _cache["at"] = now
    return _cache["snapshot"]


@app.get("/api/graph")
def graph(focus: str | None = Query(default=None), mode: str = "focus"):
    return build_graph(snapshot(), focus=focus, mode=mode)


@app.get("/api/node/{node_id}")
def node(node_id: str):
    snap = snapshot()
    for item in snap["nodes"]:
        if item["id"] == node_id:
            return item
    return {"error": "not found"}


@app.get("/api/health")
def health():
    return {"status": "ok"}


app.mount("/", StaticFiles(directory=ROOT, html=True), name="static")
```

启动：

```bash
cd msp-graph
python3 -m venv .venv
. .venv/bin/activate
pip install -r backend/requirements.txt
uvicorn backend.collector:app --host 127.0.0.1 --port 8765
```

打开 `http://127.0.0.1:8765/`。

### 6.5 多主机扩展

每台机器跑一个 Collector：

```text
host A: collector :8765  → /api/graph/local
host B: collector :8765  → /api/graph/local
aggregator :8766       → 轮询 A/B，合并 nodes/edges
```

- 只监听 tailnet 或 127.0.0.1；
- 远端 Collector 加只读 token；
- 节点合并按 `node_id`，边合并按 `(source,target)`；
- 同一节点多处出现时，以 connected 优先；
- 聚合器只允许 GET，不接受写操作。

---

## 7. P3：详情页

### 7.1 路由

- 点击节点：`location.hash = '#/node/' + encodeURIComponent(id)`；
- `hashchange` 时 `GET /api/node/<id>`；
- 详情渲染到 `#details`；
- 关闭详情：`#` 或点击空白；
- 深链接可复制。

### 7.2 `src/details.js`

```js
function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
}

export function renderNodeDetails(node) {
  const el = document.getElementById('details');
  el.hidden = false;
  el.innerHTML = `
    <button id="closeDetails">×</button>
    <h2>${esc(node.label || node.id)}</h2>
    <dl>
      <dt>node_id</dt><dd>${esc(node.id)}</dd>
      <dt>role</dt><dd>${esc(node.role)}</dd>
      <dt>status</dt><dd>${esc(node.status)}</dd>
      <dt>transport</dt><dd>${esc(node.transport)}</dd>
      <dt>endpoint</dt><dd>${esc(node.endpoint)}</dd>
      <dt>last_seen</dt><dd>${esc(node.last_seen || '—')}</dd>
      <dt>tools</dt><dd>${(node.tools || []).map(esc).join(', ') || '—'}</dd>
      <dt>metrics</dt><dd><pre>${esc(JSON.stringify(node.metrics || {}, null, 2))}</pre></dd>
    </dl>
  `;
  document.getElementById('closeDetails').onclick = hideDetails;
}

export function hideDetails() {
  const el = document.getElementById('details');
  el.hidden = true;
  el.innerHTML = '';
}
```

### 7.3 边详情

`msp-edge-selected` 事件中显示：

- source / target；
- discovered 还是 connected；
- transport；
- since / rtt_ms / last_activity；
- 错误信息。

---

## 8. P4：Qt 嵌入

### 8.1 PyQt6 / PySide6

```python
import subprocess
import sys
import time
import urllib.request

from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import QApplication, QMainWindow
from PyQt6.QtWebEngineWidgets import QWebEngineView


def wait_for_server(url: str, timeout: float = 15.0) -> None:
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=1) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.3)
    raise RuntimeError("collector 未启动")


def main() -> int:
    proc = subprocess.Popen(
        [
            sys.executable, "-m", "uvicorn",
            "backend.collector:app",
            "--host", "127.0.0.1", "--port", "8765",
        ],
        cwd="/path/to/msp-graph",
    )
    try:
        wait_for_server("http://127.0.0.1:8765/api/health")
        app = QApplication(sys.argv)
        window = QMainWindow()
        view = QWebEngineView()
        view.load(QUrl("http://127.0.0.1:8765/"))
        window.setCentralWidget(view)
        window.resize(1280, 800)
        window.show()
        return app.exec()
    finally:
        proc.terminate()
        proc.wait(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
```

- 需要安装 `PyQt6-WebEngine` / `PySide6-Addons`；
- 用本地 HTTP，不用 `file://`，避免 ES Modules/fetch/CORS 问题；
- 可选 `QWebChannel`：打开日志、复制端点、导出 PNG。

### 8.2 C++ Qt6

```cpp
#include <QApplication>
#include <QMainWindow>
#include <QWebEngineView>

int main(int argc, char *argv[]) {
    QApplication app(argc, argv);
    QMainWindow window;
    auto *view = new QWebEngineView(&window);
    view->load(QUrl("http://127.0.0.1:8765/"));
    window.setCentralWidget(view);
    window.resize(1280, 800);
    window.show();
    return app.exec();
}
```

- `.pro` / CMake 加 `Qt6::WebEngineWidgets`；
- 本地 Collector 由 Qt 应用启动，或作为独立 systemd 服务；
- 生产环境禁用远程 URL、开发者工具默认关闭。

---

## 9. 实现顺序（建议按此提交）

### P0：静态原型

1. 建 `index.html`、`styles.css`、`sample-graph.json`；
2. Cytoscape 渲染样例；
3. 点击节点打开详情；
4. 焦点/全量切换；
5. 验收：不接任何后端也能看到图。

### P1：Collector

1. 写 `msp_adapter.local_snapshot()`；
2. 写 `graph_builder.build_graph()`；
3. 写 FastAPI 三个接口；
4. 验收：`curl /api/graph` 与 `mspctl status` 对得上。

### P2：接真实数据

1. `datasource.js` 改 `fetch('/api/graph')`；
2. 5 秒轮询 + 手动刷新；
3. 对比图与 `mspctl status` 的 neighbors/connections。

### P3：交互完善

1. 边详情；
2. 搜索/筛选；
3. 节点位置持久化；
4. URL 深链接；
5. 导出 JSON/PNG。

### P4：Qt

1. PyQt6/PySide6 WebEngine 加载本地 URL；
2. 本地 Collector 随窗口启动/退出；
3. C++ Qt 版本；
4. 验收：点击、缩放、详情、刷新正常。

### P5：多主机

1. 每台机器 Collector；
2. 聚合器合并；
3. 只读 token；
4. 焦点图默认，避免全量大图。

---

## 10. 测试清单

- [ ] 图节点/边数量与 `mspctl status` 一致；
- [ ] discovered 与 connected 样式不同；
- [ ] 离线节点灰色，错误边红色/橙色；
- [ ] 点击节点打开正确详情，深链接可复现；
- [ ] 焦点切换后布局合理；
- [ ] 搜索/筛选正确；
- [ ] 5 秒刷新不重置布局/选中；
- [ ] Qt 嵌入后点击、缩放、详情正常；
- [ ] 页面不加载远程 CDN；
- [ ] 不展示 token/密码/私钥；
- [ ] 500 节点时仍可缩放/点击（必要时只开焦点图）。

---

## 11. 已知限制

1. `mspctl status` 的 JSON 字段随版本变化，`msp_adapter` 要做兼容；
2. 第一版没有完整 manifest/tools，详情页这些字段可能为空；
3. 多主机 Collector 需要额外部署和 token；
4. 全量图在几百节点后仍会过密，焦点图是主路径；
5. Qt WebEngine 在部分 Linux 发行版需要额外安装；
6. 第一版只读，不能从图上重启/改配置——写操作要另做认证、确认、审计。

---

## 12. 最小可交付版本（MVP）

只做以下内容即可验收：

```text
HTML 页面
  ├─ Cytoscape 力导向图
  ├─ 红焦点 + 蓝节点
  ├─ discovered 虚线 / connected 实线
  ├─ 点击节点 → 右侧详情
  └─ 5 秒刷新

FastAPI Collector
  ├─ GET /api/graph
  ├─ GET /api/node/<id>
  └─ 读 mspctl status + peers.json

Qt
  └─ QWebEngineView 加载 http://127.0.0.1:8765/
```

MVP 不包含：多主机、写操作、完整 manifest、权限编辑、历史回放。先让“图正确、点得开、能刷新”，再扩展。
