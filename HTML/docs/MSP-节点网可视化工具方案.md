# MSP 节点网可视化工具方案

> **版本**：v0.1（方案草案）
> **日期**：2026-11-29
> **目标**：做一个以 MSP 节点关系为核心的可视化管理工具：主页是节点网络图，节点可点击进入详情页；以 HTML 项目实现，并可嵌入 PyQt / C++ Qt。
> **参考视觉**：浅色背景、蓝色圆形节点、红色焦点节点、细蓝连线，力导向布局。

---

## 1. 目标与范围

### 1.1 要做什么

1. **主页节点网**：像参考图一样展示 MSP 节点及关系；
2. **节点可点击**：打开详情页/侧边面板，查看节点身份、端点、状态、能力、连接、授权；
3. **关系可解释**：能看到“谁发现了谁”“谁和谁已连接”，而不是只画一张漂亮的图；
4. **HTML 实现**：浏览器可直接打开，也可以作为静态资源嵌入桌面应用；
5. **可嵌入 Qt**：PyQt5/6、PySide6、C++ Qt6 的 WebEngine 都能加载；
6. **先只读**：第一版不提供改配置、重启节点等写操作；后续再加受控操作。

### 1.2 不做什么

- 不替代 MSP 本身的发现/授权/传输；
- 不做中心化注册服务；
- 不在图里展示密码、token、私钥；
- 不默认暴露到公网；
- 不把“红色节点”画成 MSP 的“主节点”——MSP 没有主节点。

---

## 2. 设计原则

### 2.1 红色节点 = 当前焦点，不是中心权威

参考图里有一个红色节点，视觉上像中心。但 MSP 是节点对等的，没有“主节点”。因此本工具定义：

- **红色**：当前选中的节点 / 当前视角节点（focus）；
- **蓝色**：其他节点；
- **灰色**：离线/未知；
- **红色边框/角标**：错误或认证失败；
- 点击任意节点，都可以把它设为新的红色焦点。

这样既保留了参考图的视觉中心，又不会误导 MSP 原理。

### 2.2 图要表达两层关系

MSP 里最容易画错的是把“发现”和“连接”混成一条线。本工具区分：

| 边类型 | 含义 | 视觉 |
|---|---|---|
| **discovered** | 通过注册表/共享目录/peers 知道对方存在，但未必已连接 | 虚线、浅色 |
| **connected** | 已完成 MSP 握手，有活动连接 | 实线、较深 |
| **error/backoff** | 连接失败/冷却中 | 橙色/红色虚线 |
| **activity** | 最近有 tool_call / publish 活动（瞬时动画） | 沿边脉冲，不持久 |

### 2.3 以“焦点图”为主，全量图为辅

节点一多，全量图会变成毛线球。参考图本身更像一个**以红色节点为中心的 ego network**（焦点 + 一跳邻居 + 邻居之间的边）。

建议：

- 默认进入 **焦点图**：红色节点 + 它的邻居；
- 可切换到 **全量图**：显示所有节点；
- 支持“只看已连接”“只看某类节点”“搜索节点”；
- 支持“以某节点为中心”重新布局。

---

## 3. 视觉与交互设计

### 3.1 主页布局

```text
┌──────────────────────────────────────────────────────────────┐
│ MSP 节点网   [焦点图|全量图]  [搜索]  [筛选]  [刷新]  状态栏 │
├──────────────────────────────────────────────────────────────┤
│                                                              │
│                  ●────●                                      │
│                 / \    \                                     │
│                ●   ●────●                                    │
│                 \ /                                          │
│                  ●  ← 红色焦点                                │
│                 / \                                          │
│                ●   ●────●                                    │
│                                                              │
│  图例：● 焦点  ● 节点  --- 已发现  ── 已连接                  │
├──────────────────────────────────────────────────────────────┤
│ 节点详情（点击后从右侧滑出）                                   │
│ node_id / role / endpoint / status / manifest / connections  │
└──────────────────────────────────────────────────────────────┘
```

- 顶部：标题、视图切换、搜索、筛选、刷新、最后更新时间；
- 中间：力导向图，支持缩放、拖拽、平移、节点固定；
- 右侧：点击节点后滑出详情面板；
- 底部：图例、节点数/边数、数据源状态；
- 颜色尽量贴近参考图：浅灰蓝背景、蓝色节点、红色焦点、细蓝边。

### 3.2 节点编码

| 属性 | 视觉 |
|---|---|
| focus/选中 | 红色填充 + 白色描边 |
| 普通在线 | 蓝色填充 |
| 离线/失联 | 灰色填充、低透明度 |
| 错误/拒绝 | 红色描边或角标 |
| admin | 小盾牌/角标 |
| gateway | 方形或双环（与普通 peer 区分） |
| plugin/本地节点 | 小圆点/内圈 |
| 标签 | 默认悬停显示；放大后常显；焦点节点常显 |

节点大小建议：

- 固定大小优先，避免“大小=重要性”的误导；
- 可选“按度数缩放”，但必须在图例中说明；
- 不要按“中心性”自动把某个节点画得特别大。

### 3.3 边编码

| 属性 | 视觉 |
|---|---|
| discovered | 虚线、细、浅蓝 |
| connected | 实线、稍粗、深蓝 |
| error | 橙色/红色虚线 |
| activity | 沿边短暂流动的光点 |
| 方向 | MSP 连接本身是双向的，不画永久箭头；tool_call 动画可临时表示方向 |

### 3.4 交互

- 单击节点：选中 + 右侧详情；
- 双击节点：设为焦点并重新布局；
- 单击边：显示边详情（发现/连接、transport、RTT、最近活动）；
- 拖拽节点：固定位置，保存到 localStorage；
- 滚轮缩放、拖拽画布平移；
- 搜索：按 node_id / role / tool / endpoint 过滤；
- 筛选：在线/离线、节点类型、transport、只看已连接；
- 布局：力导向 / 环形 / 网格 / 以焦点为中心；
- 导出：PNG、JSON 快照；
- 刷新：手动 + 自动（5–10 秒），可暂停；
- 深链接：`#/node/<node_id>` 可直接打开详情；返回保留图状态。

### 3.5 详情页

路由：`#/node/<node_id>`，或右侧抽屉（桌面）/整页（窄屏）。

建议分区：

1. **身份**：node_id、role、preset、版本、标签；
2. **端点**：transport（tcp/uds/websocket）、host/port 或 socket path；
3. **状态**：在线/离线、最后心跳、连接数、RTT、错误；
4. **能力清单**：patterns、tools、signals、capabilities（pub/sub/req/rep）；
5. **连接**：当前 connected peers、方向、建立时间、最近活动；
6. **发现**：从哪个 discovery source 发现、是否只在 peers 表里；
7. **授权**：谁能调这个节点、它能调谁（只展示摘要，不展示敏感信息）；
8. **指标**：消息数、工具调用数、拒绝数、错误数；
9. **原始数据**：折叠的 JSON，便于排障；
10. **操作**（后续）：复制 endpoint、打开日志、定位到图——第一版只读。

边详情：

- source/target、edge type、transport、连接状态、握手时间、RTT、最近 tool_call、错误信息。

---

## 4. 总体架构

```text
┌────────────────────── MSP 网络 / 各主机 ──────────────────────┐
│  MSP 节点 A        MSP 节点 B        MSP 节点 C               │
│  （msp-pi）        （msp-cloud）     （插件/网关）             │
│      │                 │                  │                   │
│      └───────┬─────────┴──────────────────┘                   │
│              ▼                                                │
│      Collector / Aggregator（只读）                            │
│      - 读 peers/grants/status/manifest                        │
│      - 汇总 nodes/edges                                       │
│              │                                                │
│              ▼  HTTP / SSE / WebSocket                        │
│      HTML 前端（Cytoscape.js）                                 │
│              │                                                │
│      ┌───────┴────────┐                                       │
│      ▼                ▼                                       │
│   浏览器           Qt WebEngine（PyQt / C++ Qt）              │
└──────────────────────────────────────────────────────────────┘
```

### 4.1 三种数据接入方式

| 方式 | 适用 | 特点 |
|---|---|---|
| **A. 静态 JSON** | 演示、离线查看 | 最简单；无实时数据；可直接 `file://` 打开 |
| **B. 本地 Collector + HTTP API** | 单机/小规模 | 推荐；实时刷新；HTML 与 Qt 共用同一套 API |
| **C. MSP 原生 `graph.snapshot` 工具** | 想“用 MSP 管理 MSP” | 每个节点暴露只读图快照工具；聚合器作为 MSP 节点调用；无需额外 HTTP 采集 |

建议第一版用 **A + B**：先用静态样例把图做出来，再接本地 Collector；C 作为后续增强。

### 4.2 为什么需要 Collector

MSP 本身没有一个“全局拓扑 API”。当前能拿到的是：

- `mspctl status`：role、listen、neighbors、connections、metrics；
- `/etc/msp/peers.json`、`grants.json`；
- 节点握手后的 manifest：patterns/tools/signals；
- 各节点的连接状态。

所以需要一个只读的 Collector：

- 单机：读本机 MSP 节点的状态和配置；
- 多机：每台主机跑一个 Collector，聚合器轮询各 Collector；
- 或者每个节点暴露一个 `graph.snapshot` MSP 工具，聚合器通过 MSP 调用；
- **不要用 SSH 作为长期数据通道**。

---

## 5. 数据模型与 API

### 5.1 图 JSON

```json
{
  "generated_at": "2026-11-29T15:00:00+08:00",
  "focus_node": "pi",
  "source": "collector",
  "nodes": [
    {
      "id": "pi",
      "label": "pi",
      "role": "node",
      "kind": "peer",
      "status": "online",
      "transport": "tcp",
      "endpoint": "100.64.0.1:7100",
      "preset": "TAILNET_PEER",
      "capabilities": ["pub", "sub", "req", "rep"],
      "patterns": ["msp/request-reply", "msp/publish-subscribe"],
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

### 5.2 API

| 方法 | 路径 | 用途 |
|---|---|---|
| `GET` | `/api/graph?focus=<id>&include=discovered,connected` | 图数据 |
| `GET` | `/api/node/<id>` | 节点详情 |
| `GET` | `/api/edge?source=&target=` | 边详情 |
| `GET` | `/api/health` | Collector 健康 |
| `GET` | `/api/events` | SSE 增量更新（可选） |
| `GET` | `/api/snapshot` | 导出 JSON |

- 默认只读；
- JSON 不包含密码/token/私钥；
- 端点信息可展示，但看情况脱敏；
- 支持 `ETag`/`If-None-Match` 或 `revision` 做增量。

### 5.3 数据源映射

| 图字段 | 来源 |
|---|---|
| node_id / role | MSP 节点身份、`mspctl status` |
| endpoint | listen 地址 / peer 表 |
| preset/capabilities/patterns/tools | manifest / 节点配置 |
| discovered | peers / 注册表 / 目录扫描结果 |
| connected | `mspctl status` 的 connections / 协议层连接 |
| rtt/last_activity | 心跳、握手、调用统计 |
| errors | 连接失败、握手失败、grants 拒绝 |

---

## 6. 前端实现

### 6.1 技术栈

- 纯 HTML + CSS + ES Modules；
- 图库：**Cytoscape.js**（推荐，支持 SVG/Canvas、布局、事件、样式）；
- 可选：`cytoscape-fcose` 力导向布局；
- 不依赖框架；不需要构建也能跑；需要打包时用 Vite；
- 所有依赖本地 vendored，**不使用 CDN**，保证 Qt 离线可用。

### 6.2 为什么选 Cytoscape.js

| 方案 | 适合 | 取舍 |
|---|---|---|
| **Cytoscape.js** | 几十到几百节点、强交互、样式丰富 | 推荐；DOM/SVG/Canvas 都可；API 成熟 |
| Sigma.js + Graphology | 上千节点、WebGL | 大规模更强；定制样式稍复杂 |
| D3.js | 完全自定义 | 灵活但工作量大 |
| vis-network | 快速原型 | 样式/长期维护一般 |

第一版目标几十到几百节点，Cytoscape.js 足够；如果未来上千节点，再换 Sigma。

### 6.3 布局

- 默认 `fcose` / `cose` 力导向，接近参考图；
- 焦点图：焦点节点固定在中心，邻居环绕；
- 全量图：力导向 + 可拖拽；
- 节点位置保存 localStorage，刷新不跳；
- 切换布局时用动画过渡，不重置选中状态；
- 减少 `layout` 重跑频率，增量更新只改数据。

### 6.4 数据源适配

前端定义统一接口：

```text
GraphDataSource
  loadGraph()
  loadNode(id)
  loadEdge(source, target)
  subscribe(callback)   # 可选
```

实现：

- `HttpDataSource`：浏览器/Qt 本地 HTTP；
- `EmbeddedDataSource`：Qt 通过 QWebChannel 注入 JSON；
- `StaticDataSource`：读取 `data/sample-graph.json`，用于演示。

这样同一份 HTML 可以：

- 浏览器直开（静态）；
- 浏览器连本地 Collector；
- 嵌入 Qt（HTTP 或 QWebChannel）。

---

## 7. Qt / PyQt 嵌入方案

### 7.1 推荐方式：Qt WebEngine + 本地 HTTP

```text
Qt 应用
 ├─ 启动本地 Collector/HTTP 服务（127.0.0.1:随机端口）
 ├─ QWebEngineView 加载 http://127.0.0.1:<port>/
 └─ 可选 QWebChannel：原生动作（打开日志、复制端点、导出）
```

原因：

- `file://` 下 ES Modules、`fetch`、CORS 容易出问题；
- 本地 HTTP 与浏览器行为一致；
- Qt 只负责窗口和原生能力，前端保持独立；
- PyQt/PySide/C++ Qt 都能用。

### 7.2 PyQt / PySide

- `QWebEngineView` 加载本地 URL；
- 后端可用 FastAPI/Flask，在 `QThread` 或子进程运行；
- `QWebChannel` 注册 `NativeBridge`：
  - `openLogs(node_id)`
  - `copyText(text)`
  - `exportPng()`
  - `getGraph()`（如果不用 HTTP）
- 注意 `QtWebEngine` 需要单独安装（PyQt6-WebEngine / PySide6-Addons）。

### 7.3 C++ Qt

- Qt6 `QtWebEngineWidgets` + `QWebEngineView`；
- 本地 HTTP 可用 `QHttpServer`（Qt 6.4+）或嵌入现有服务；
- 或 `QWebChannel` 把图数据推给页面；
- 打包时把 `web/` 放进资源目录，运行时由本地 HTTP 服务提供。

### 7.4 嵌入注意

- 禁用远程 URL，只允许本地/白名单；
- 关闭开发者工具或仅调试模式开启；
- 固定 WebEngine 版本，避免离线机器缺库；
- 高 DPI、缩放、暗色模式要测；
- 大图性能不足时，Qt 侧可先做数据裁剪（焦点图优先）。

---

## 8. 安全设计

- **只读优先**：第一版不提供修改/重启/执行工具；
- Collector 绑定 `127.0.0.1`；远程访问必须走 tailnet + token；
- 不在图 JSON 中放密码、token、私钥；
- 端点可展示，必要时脱敏；
- 所有节点标签/字段做 HTML 转义，防 XSS；
- CSP 只允许本地脚本/样式/图片；
- Qt WebEngine 禁止远程内容；
- 后续写操作必须：二次确认 + 身份认证 + 审计，且不能复用只读 token。

---

## 9. 性能与规模

| 规模 | 策略 |
|---|---|
| < 100 节点 | Cytoscape SVG/Canvas，力导向，5 秒轮询 |
| 100–500 | Canvas、增量 diff、减少布局重跑 |
| > 500 | 焦点图默认、全量图按需；考虑 Sigma/WebGL |
| > 2000 | 只显示聚合/采样；服务端分页；不要一次画全量 |

其他：

- 轮询只更新变化的节点/边，不整图重建；
- 布局位置持久化；
- 节点详情按需加载，不随图一次拉全；
- 大图默认关闭动画。

---

## 10. 项目结构

```text
msp-graph/
├── index.html
├── src/
│   ├── main.js              # 启动、路由
│   ├── graph.js             # Cytoscape 初始化/布局/事件
│   ├── datasource.js        # Http/Embedded/Static 适配
│   ├── details.js           # 节点/边详情
│   ├── filters.js           # 搜索/筛选/图例
│   └── styles.css
├── vendor/
│   ├── cytoscape.min.js
│   └── cytoscape-fcose.min.js
├── data/
│   └── sample-graph.json
├── backend/
│   ├── collector.py         # 只读采集
│   ├── aggregator.py        # 多主机聚合（可选）
│   └── api.py               # /api/graph, /api/node
├── qt/
│   ├── pyqt_app.py          # PyQt6/PySide6 WebEngine
│   └── cpp_app/             # C++ Qt6 WebEngine
└── docs/
    └── 方案.md
```

---

## 11. 开发阶段

| 阶段 | 内容 | 验收 |
|---|---|---|
| P0 | 静态 HTML + 样例 JSON + Cytoscape 力导向图 | 图能显示、可点击、详情可用 |
| P1 | 本地 Collector 读 `mspctl status`/peers/grants | 图与真实节点一致 |
| P2 | 焦点图/全量图、筛选、搜索、边详情 | 交互完整 |
| P3 | 多主机聚合器 + 只读 token | 多机拓扑汇总 |
| P4 | PyQt/C++ Qt WebEngine 嵌入 | 桌面窗口可用 |
| P5 | 性能、离线打包、细节打磨 | 目标规模流畅 |

---

## 12. 测试与验收

- 节点/边数量与 `mspctl status` 一致；
- discovered 与 connected 不混；
- 离线节点显示灰色，错误边显示红色/橙色；
- 点击节点打开正确详情，深链接可复现；
- 焦点切换后布局合理；
- 筛选/搜索正确；
- Qt 嵌入后点击、缩放、详情正常；
- 断网/刷新/SSE 重连不崩；
- 大图（500 节点）仍可操作；
- 不泄露 token/密码；
- 前端无 XSS。

---

## 13. 风险与开放问题

1. **MSP 没有统一拓扑 API**：Collector 需要适配不同节点/版本；`graph.snapshot` 工具需要各节点支持。
2. **多主机聚合的认证**：Collector 之间用什么身份？tailnet + token，还是 MSP 自身？
3. **节点规模**：全量图在几百节点后仍可能过密，焦点图是主路径。
4. **“中心节点”语义**：必须在 UI 中明确红色=焦点，不是主节点。
5. **授权展示**：grants 可能含敏感信息，详情页只展示摘要。
6. **Qt 版本**：QtWebEngine 在部分发行版需要额外包；离线部署要提前验证。
7. **实时性**：5 秒轮询足够，还是要 SSE/WebSocket？第一版轮询即可。
8. **写操作**：后续如果要“点节点重启/改配置”，必须重新设计认证、确认、审计，不能直接复用只读接口。

---

## 14. 结论

- 用 **HTML + Cytoscape.js** 做主页节点网，最贴近参考图，也最容易嵌入 Qt；
- 红色节点定义为**当前焦点**，不是 MSP 主节点；
- 图必须区分 **discovered / connected**，并保留节点详情、边详情、manifest、grants 摘要；
- 数据层用 **只读 Collector**，单机先做，多机再聚合；也可用 MSP 原生 `graph.snapshot` 工具做“用 MSP 管理 MSP”；
- Qt 侧用 **Qt WebEngine + 本地 HTTP** 最稳，`QWebChannel` 只做原生增强；
- 第一版只读，先解决“看得见、看得懂、点得开”，再考虑写操作。
