# MSP 节点网络讨论整理（14:03 之后）

> **整理时间**：2026-11-29
> **起点**：2026-11-29 14:03 的“局域网多用户机 + 管理员机 + 每台机器本地插件网络”场景讨论
> **范围**：只整理这次讨论之后与 **MSP 节点网络** 有关的内容：网络划分、peer 表、双宿主网关、单设置节点、虚拟设置节点、节点标签、插件调用流程、测试节点与四条通道。
> **不包含**：展示站 UI、运维站页面、唤醒按钮、截图管理等非 MSP 节点网络内容。

---

## 0. 起点场景

```text
局域网
  ├─ 管理员机
  ├─ 用户机 A ── 本地插件网络 A
  ├─ 用户机 B ── 本地插件网络 B
  └─ 用户机 C ── 本地插件网络 C
```

需求：

1. 管理员可以统一修改任意用户机上的软件配置；
2. 用户可以在本机修改自己的配置；
3. 用户 A 不能修改用户 B 的配置；
4. 每台用户机上的插件功能各自组成一个本地 MSP 网络；
5. 管理员不需要直接接触每个插件，只需要面对每台用户机的一个统一入口。

这个场景引出了后面所有关于“大网络 / 小网络 / 网关 / 设置节点 / 虚拟节点”的讨论。

---

## 1. MSP 的基本模型

### 1.1 节点是什么

MSP 节点由三样东西组成：

```text
node_id
  + Endpoint（transport_type + address）
  + Manifest（patterns / capabilities / tools / signals / ...）
```

- `node_id` 是节点身份；
- `Endpoint` 决定怎么连；
- `Manifest` 决定“这个节点会什么”；
- `grants` 决定“允许谁调什么”。

### 1.2 MSP 没有“网络”对象

MSP 没有正式的 `network` / `subnet` / `tenant` 对象。所谓“一个 MSP 网络”，实际是指：

> **一组共享同一个发现源（peers / 共享目录 / HTTP 注册表）的节点。**

因此：

- 同一个局域网可以有一个或多个 MSP 网络；
- 是否同一个网络，取决于是否共享发现源，不取决于是否在同一 LAN；
- 不同发现源的节点不会自动互相发现。

### 1.3 发现方式

| 方式 | 表在哪里 | 特点 |
|---|---|---|
| 共享目录 | `nodes_dir`，默认 `~/.msp/nodes` | 每个节点写 `<node_id>.json`，适合本机/共享文件系统；有租约 |
| 手动文件注册表 | 每个节点自己的 `peers.json` | 静态、简单、无自动过期 |
| HTTP 注册表 | 注册表服务 | 多节点共享一张表；需要自己加鉴权/TLS |
| DHT | 分布式 | 规划中，当前未实现 |

### 1.4 授权

- `grants` 是**本地**的，不随 manifest 交换；
- `grants` 按 `node_id` 判断；
- `node_id` 是节点自报的，当前实现没有强身份认证；
- 敏感场景必须配合 Tailscale/mTLS/UDS 权限等传输层身份，不能只靠 grants。

---

## 2. 如果只有一个 MSP 网络，会怎样

如果所有节点共享同一个发现源：

```text
admin
user-A 主机节点
user-B 主机节点
plugin-A1 / plugin-A2
plugin-B1 / plugin-B2
...
```

那么：

- 所有节点在**同一个发现域**；
- 所有节点互相可见（至少能看到 node_id 和 endpoint）；
- `node_id` 必须全局唯一；
- `grants` 可以拒绝调用，但不能隐藏发现；
- 如果 grants 配得宽，用户 A 理论上可以调用用户 B 的插件。

所以：

> **一个 MSP 网络 ≠ 一个安全的隔离域。**
> 把管理员、用户机、所有插件塞进一个发现域，会带来插件暴露、用户互相发现、插件命名冲突和权限表膨胀。

同一个局域网可以跑多个逻辑 MSP 网络：

```text
大网络：admin + 每台用户机的网关
小网络 A：网关 + A 的插件
小网络 B：网关 + B 的插件
```

这才是实际场景更合适的结构。

---

## 3. 方案一：双宿主网关

### 3.1 结构

```text
大 MSP 网络（局域网）
  ├─ admin
  ├─ gw-alice（外部节点）
  ├─ gw-bob
  └─ gw-carol

用户机 A 本地小网络（UDS）
  ├─ gw-alice-local（内部节点）
  ├─ plugin-a1
  ├─ plugin-a2
  └─ plugin-a3
```

- 大网络只看到 `admin` + 每台用户机一个网关；
- 小网络只看到本机网关内部节点 + 本机插件；
- 插件节点永远不加入大网络；
- 小网络之间不共享发现源，不能互相发现。

### 3.2 一个网关进程，两个 MSPNode

`msp-gateway` 是**一个 OS 进程**，进程内有两个 `MSPNode`：

| 节点 | node_id | 传输 | 加入 |
|---|---|---|---|
| 外部节点 | `gw-<user>` | TCP（LAN/tailnet） | 大网络 |
| 内部节点 | `gw-<user>-local` | UDS | 本机小网络 |

桥接代码在同一个进程内，不是独立进程，也不是第三个 MSPNode。

```text
admin
  │ tool_call: gw-alice.apply_config
  ▼
gw-alice（外部节点）
  │
  │ 进程内桥：鉴权、校验、映射
  ▼
gw-alice-local（内部节点）
  │ tool_call
  ▼
plugin-a1 / plugin-a2 / plugin-a3
```

### 3.3 桥不是通用转发

桥只做白名单工具映射：

- `get_status`
- `list_plugins`
- `get_config`
- `apply_config`
- `rollback_config`

不暴露：

- `call_any`
- `exec`
- `shell`
- 任意 `peer + tool + args` 的通用转发

### 3.4 注册表与路径

大网络：

- 静态 `big-peers.json`，或 HTTP 注册表；
- 只放 admin + 网关；
- 不放插件。

小网络：

- 每台用户机本地 `/run/msp/<user>/nodes`，或 `local-peers.json`；
- 插件只绑 UDS；
- UDS `0600`。

两个节点的 `nodes_dir`、peers、grants、manifest 都必须分开，不能共用。

### 3.5 配置与权限

配置分成两个域：

```text
managed：admin 可写
local：本机用户可写
```

- `revision` 做并发控制；
- `request_id` 做幂等；
- 写前备份，失败回滚；
- 单用户一把配置锁；
- 管理员用 Tailscale/mTLS 认证，不能只看 `node_id`；
- 本机用户走 UDS/本地身份。

### 3.6 实现路径与方法（摘要）

```text
/opt/msp-gateway/
├── gateway.py
├── nodes.py
├── bridge.py
├── config_store.py
├── auth.py
├── plugins.py
├── audit.py
├── tools.py
└── gatewayctl.py

/etc/msp-gateway/<user>/
├── gateway.json
├── big-peers.json
├── local-peers.json
├── grants-big.json
├── grants-local.json
├── tools.json
├── config-schema.json
└── auth.json

/run/msp/<user>/
├── gateway.sock
├── nodes/
└── plugin-*.sock

/var/lib/msp-gateway/<user>/
├── config.json
├── backups/
├── audit.jsonl
└── requests.jsonl
```

关键方法：

- `build_external_node()`
- `build_internal_node()`
- `GatewayBridge.apply_config()`
- `GatewayBridge.update_local_config()`
- `ConfigStore.load/backup/commit/rollback`
- `auth.identify(peer)`
- `auth.require_admin()`

### 3.7 优点

- 隔离性好：插件不进入大网络；
- 权限边界清晰；
- 管理员入口统一；
- 小网络可用 UDS；
- 审计、限流、回滚集中；
- 进程内桥比独立桥少一层 IPC。

### 3.8 缺点

- 多一跳；
- 两个 MSPNode 编解码；
- 网关单点；
- 并发/GIL 瓶颈；
- 复杂度高；
- 工具面/认证依赖网关；
- 不适合高频/大流量。

---

## 4. 当前实际的 MSP 节点与 peer 表

### 4.1 节点进程

| 主机 | 服务 | node_id | 端口 |
|---|---|---|---|
| Pi | `msp-pi` | `pi` | 100.64.0.1:7100 |
| Pi | `msp-metrics-publisher` | `pi`（默认） | 出站 47800 |
| Pi | `msp-docsync` | `pi-docs` | 127.0.0.1:47801 |
| 阿里云 | `msp-cloud` | `cloud` | 100.64.0.2:7100 |
| 阿里云 | `msp-metrics-subscriber` | `cloud`（默认） | 100.64.0.2:47800 |
| 阿里云 | `msp-docsync` | `cloud-docs` | 100.64.0.2:47801 |

没有网关/桥进程。

### 4.2 peer 表是分开的

| 通道 | peer 表 | 是否共享 |
|---|---|---|
| 主通道 7100 | 两边各自的 `/etc/msp/peers.json` | 否 |
| 文档同步 47801 | 两边各自的 `/etc/msp-docsync/peers.json` | 否 |
| 指标 47800 | Pi `/etc/msp-metrics/peers.json` | 独立 |
| 测试网络 7301–7303 | `/etc/msp-test/peers.json` | 三个测试节点共用 |

要点：

- 没有中心注册表；
- 主通道两边各一份 `pi + cloud`；
- 文档、指标各自独立；
- 添加节点要改对应网络的 peers，不会自动同步到其他网络；
- `topology.json` 是可视化展示配置，不是 MSP peer 表；
- 我这个 agent 实际连阿里云用 SSH，不是 MSP。

### 4.3 四条通道

可视化上看到的四条通道：

1. 主通道：`pi` ↔ `cloud`
2. 文档同步：`pi-docs` ↔ `cloud-docs`
3. 指标：`pi-metrics` ↔ `cloud-metrics`
4. 测试网络：`test-alpha` / `test-beta` / `test-gamma`

它们不是同一个 MSP 网络：

- 只有测试节点共用一份 peer 表；
- 其他三条通道各自独立；
- 可视化把它们画在一张图里，不代表 MSP 合并了它们。

---

## 5. MSP 节点有没有标签

当前 `msp-py 0.1.0a2`：

- **没有节点级 tags / labels / annotations**；
- `node_id` 是唯一身份；
- `Manifest.capabilities`、`patterns`、`tools`、`signals` 是能力，不是标签；
- `ToolDescriptor.annotations` 是**工具级**注释；
- `Manifest.pattern_metadata` 是**模式级**任意元数据；
- `grants` 是授权，不是标签；
- 可视化里的“测试节点 A / 测试网络 / 主节点”是 `topology.json` 的展示字段。

替代方案：

1. 外部管理表（推荐，用于展示/筛选）；
2. `node_id` 命名约定（如 `test-alpha`）；
3. `pattern_metadata` 自定义约定（非标准，不应用作授权）。

---

## 6. 调用插件节点某一功能的全过程

场景：

```text
plugin-a1:
  tools: get_status / get_config / set_config / reload
```

调用 `set_config`：

```text
调用方                         plugin-a1
  │ 1. 发现 Endpoint             │
  │ 2. TCP/UDS connect           │
  │ 3. HELLO(manifest)           │
  │─────────────────────────────►│
  │ 4. ACK(manifest)             │
  │◄─────────────────────────────│
  │ 5. tool_call                 │
  │    reqid=...                 │
  │    tool=set_config           │
  │    args={...}                │
  │─────────────────────────────►│
  │                              │ 6. grants 校验
  │                              │ 7. 执行 handler
  │                              │ 8. 写配置
  │ 9. tool_result               │
  │    reqid=...                 │
  │    structuredContent={...}   │
  │◄─────────────────────────────│
  │ 10. 匹配 reqid、解析、审计   │
```

关键点：

- 一个节点多个功能 = manifest 里多个 tool；
- 不需要每个功能一个节点；
- `grants` 在插件侧决定谁能调；
- 参数校验、超时、幂等由业务处理；
- 失败/断线由调用方处理。

---

## 7. 方案二：单设置节点双归属

### 7.1 想法

每台用户机加一个设置程序，作为**一个节点**同时加入：

- 管理员网络；
- 本机小网络。

### 7.2 结构

```text
管理员网络
  admin
    │
settings-node（每台用户机一个）
    │ 同一个 MSPNode、同一个 node_id、同一份 manifest
    ├── 管理员可以调用
    └── 本机用户/插件也可以调用
```

### 7.3 优点

- 一个进程、一个 node_id、一份 manifest；
- 比双节点网关少一跳；
- 配置逻辑集中；
- 延迟更低；
- 仍可利用 MSP 发现/授权。

### 7.4 缺点

- 工具面对两个网络都可见；
- 权限主要靠 grants + 认证；
- 一个节点同时暴露给管理员和本机；
- 端点宣告有取舍：UDS 隔离 vs TCP 可达；
- 单点故障；
- 安全爆炸半径更大。

### 7.5 端点限制

一个 MSPNode 可以监听多个 transport，但通常只宣告一个 `primary_transport`：

- 只 UDS：本机方便，管理员连不到；
- 只 TCP：管理员能连，本机插件也能走 loopback；
- 同时 TCP + UDS：都能用，但自动宣告通常只覆盖 primary，另一边要手动 peers。

这就是双节点网关更自然的原因：两个节点可以各自宣告 TCP 和 UDS。

---

## 8. 方案三：虚拟设置节点 + 分布式工具

### 8.1 想法

设置节点没有固定设置程序，而是：

1. 先注册一个稳定的节点（node_id + endpoint）；
2. 各设置程序作为 provider，把自己的工具注册进来；
3. 宿主聚合 manifest，收到调用后路由到对应 provider。

### 8.2 结构

```text
settings-node（固定宿主）
  ├─ 工具路由表
  │    ├─ config.get   → provider-config
  │    ├─ config.apply → provider-config
  │    ├── ui.reload   → provider-ui
  │    └─ network.set  → provider-network
  │
  ├─ provider-config
  ├─ provider-ui
  └─ provider-network
```

### 8.3 流程

1. 宿主启动，注册 node_id/endpoint，初始 manifest 可为空；
2. provider 通过本地 UDS 注册工具；
3. 宿主校验 provider 身份，检查工具名冲突；
4. 宿主把工具加入 manifest，推送 `manifest_update`；
5. 调用时宿主按工具名找到 provider；
6. 通过本地 IPC 转发参数；
7. provider 执行，返回结果；
8. provider 掉线则标记不可用/超时/移除。

### 8.4 MSP 现状

- 动态 `node.tool()` 添加工具可用，会推送 manifest；
- 没有公开的 `node.remove_tool()`；动态删除要自己做或重启；
- 工具名扁平，没有 provider/owner 字段；
- 可用 `ToolDescriptor.annotations` 放 provider/version；
- 一个 manifest 对两边都可见。

### 8.5 优点

- 节点身份稳定；
- 功能模块化、可热插拔；
- 比双节点网关少一跳；
- 集中认证/审计；
- provider 不需要是 MSP 节点，只需本地 IPC。

### 8.6 缺点

- 宿主仍是固定程序；
- 宿主变成小型注册中心/路由器；
- provider 注册是信任边界；
- 动态删工具不完整；
- 工具可见性/命名冲突/版本/并发/单点；
- 跨 provider 无事务。

---

## 9. 三种方案对比

| 维度 | 双节点网关 | 单设置节点双归属 | 虚拟节点 + provider |
|---|---|---|---|
| 节点数 | 2 个（外/内） | 1 个 | 1 个宿主 |
| 网络成员 | 两边各一个节点 | 一个节点同时在两边 | 一个节点，provider 本地 |
| 工具面 | 两边可不同 | 两边相同，权限区分 | 动态聚合 |
| 延迟 | 多一跳 | 较低 | 低 + 本地 IPC |
| 隔离 | 强 | 中 | 中 |
| 复杂度 | 高 | 低 | 中高 |
| 单点 | 网关/内部节点 | 设置节点 | 宿主 |
| 适合 | 严格隔离 | 统一 API、简化 | 插件式设置 |

---

## 10. 响应速度分析

### 10.1 双节点网关

```text
admin → 外部节点 → 桥 → 内部节点 → 插件
```

- 多一次 MSP 编解码和桥处理；
- 局域网内额外开销通常毫秒级；
- 跨公网主要受 RTT 影响；
- 插件执行/配置写入通常是最大耗时。

### 10.2 单设置节点

```text
admin → settings-node → 配置/插件
```

- 少一跳；
- 比网关快；
- 但工具面对两边可见，隔离弱。

### 10.3 虚拟节点

```text
caller → 宿主 → 本地 IPC → provider
```

- 比固定设置节点多一次本地 IPC（约 0.1–2 ms）；
- 比双节点网关少一跳；
- 网络和 provider 执行仍是主要耗时。

### 10.4 一般结论

- 控制面（配置、状态）：三种方案都够用；
- 高频数据面：都不适合，走专用通道；
- 网关/宿主单进程并发、Python GIL、审计写盘是潜在瓶颈；
- 连接建立/握手只在首次或断线重连时发生，稳定调用不重复握手。

---

## 11. 测试节点与验证

为了验证节点网可视化，临时加入了 3 个真实 MSP 测试节点：

| 节点 | 端口 | 说明 |
|---|---|---|
| `test-alpha` | 127.0.0.1:7301 | 测试节点 A |
| `test-beta` | 127.0.0.1:7302 | 测试节点 B |
| `test-gamma` | 127.0.0.1:7303 | 测试节点 C |

- 一个 `msp-test-nodes` 进程内三个 `MSPNode`；
- manual discovery + TCP loopback + eager 连接；
- 三个节点两两连接，形成三角；
- 每个节点提供 `echo` 工具；
- 仅监听 loopback，不对外暴露；
- 临时 MSP 客户端调用 `echo` 成功；
- 节点网显示 9 节点 / 6 边 / 4 通道。

这些测试节点是独立的“测试网络”，没有接入 `pi`/`cloud` 主通道。

---

## 12. 结论与建议

### 12.1 网络怎么选

- **一个 MSP 网络**：所有节点共享发现源，用户节点和插件节点都会互相可见；
- **多个 MSP 网络**：用独立 peers/目录/端口隔离；推荐大网络 + 每用户小网络；
- **小网络之间**：不共享发现源、没有路由，才真正互相发现不了。

### 12.2 方案怎么选

- **严格隔离、管理员不能直接碰插件** → 双节点网关；
- **管理员和本机用户用同一套设置 API** → 单设置节点双归属；
- **设置功能很多、由不同程序负责、希望稳定入口** → 虚拟节点 + provider 注册；
- **功能稳定、追求最简单** → 固定设置节点。

### 12.3 关键限制

- MSP 没有节点级标签；
- MSP 没有中心注册表；
- 一个节点一份 manifest，工具面对所有网络可见；
- `node_id` 自报，不能只靠 grants 做安全；
- 动态删工具在当前实现里不完整；
- 网关/宿主是单点，必须做认证、审计、超时、幂等和回滚。

---

## 13. 主题时间线（14:03 之后）

| 主题 | 结论 |
|---|---|
| 14:03 多用户/管理员场景 | 引出大网络 + 每用户小网络 |
| 单网络 vs 多网络 | 一个发现域会让插件互相暴露 |
| 方案一：双宿主网关 | 两个 MSPNode + 进程内桥 |
| 桥是否独立进程 | 不是；一个网关进程两个节点 |
| 当前 MSP 进程 | Pi/云各 3 个，无网关 |
| Pi ↔ 阿里云注册表 | 各自 local peers，无中心表 |
| 节点标签 | 无节点级 tags；只有工具/模式级元数据 |
| 插件调用流程 | 发现 → 握手 → tool_call → grants → handler → tool_result |
| 网关优缺点/延迟 | 隔离强、多一跳；控制面可用 |
| 单设置节点 | 一个节点双归属；简单但工具面共享 |
| 虚拟设置节点 | 宿主 + provider 注册/路由；动态但复杂 |
| 测试节点 | 3 个真实 MSP 节点，三角连接，echo 验证 |
| 四条通道 | 各自独立 peer 表，只有测试节点共用一份 |
