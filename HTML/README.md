# MSP 节点网可视化工具

只读的 MSP 节点图：主页是节点网络，点击节点看详情；纯 Python 标准库 + 原生 HTML/CSS/JS，可嵌入 Qt WebEngine。

三种角色：

| 角色 | 用途 | 监听 | 说明 |
|---|---|---|---|
| `legacy` | 静态拓扑 / 兼容旧部署 | 8090 | 读 `topology.json` + TCP 探活 |
| `agent` | 教室一体机 / 教师机 | 127.0.0.1:8091 | 扫本机发现源，本地页 + 定时上报 hub |
| `hub` | 学校服务器 | 8090 | 接收上报，按 TTL 合并成全局视图 |

当前 `topology.json` 演示的是一张 **3 节点、单个“测试网络”** 的图，原来的
树莓派 / 阿里云节点已删除。

网络方向只有“设备 → 服务器”一个方向，设备不需要任何入站端口。设计细节见
[docs/MSP-跨机节点网络发现方案.md](docs/MSP-跨机节点网络发现方案.md)。

## 目录

```text
msp-graph/
├── server.py                # 入口：--role legacy|agent|hub
├── topology.json            # overlay：静态节点 + 展示元数据（不再决定在线状态）
├── mspgraph/
│   ├── config.py            # agent/hub 配置加载
│   ├── sources.py           # 声明目录 / peer 表 / 外部命令
│   ├── probe.py             # TCP 探活
│   ├── graph.py             # 图构建、自动边、overlay 合并
│   ├── store.py             # hub 快照存储 + TTL
│   ├── agent.py             # 本机角色
│   ├── hub.py               # 服务器角色
│   └── httpd.py             # HTTP 路由（token、base_path）
├── config/
│   ├── agent.local.json     # 本机演示：3 节点单网络
│   ├── hub.local.json
│   ├── agent.example.json   # 部署模板（D 盘路径 + token 文件）
│   └── hub.example.json
├── web/                     # 前端（Canvas 力导向图 + 网络下拉框）
├── test-nodes/              # 3 节点 TCP 测试网络启动器
├── deploy/                  # systemd 单元（legacy / 测试节点）
├── tests/                   # 单元 + HTTP 集成测试
└── docs/
```

## 运行

```bash
# 静态拓扑模式（3 个测试节点，不需要启动测试节点也能看到图）
python3 server.py --host 127.0.0.1 --port 8090

# 服务器（hub）
python server.py --role hub --config config/hub.local.json

# 设备（agent）——本机演示时用 agent.local.json
python server.py --role agent --config config/agent.local.json
```

`--role` 省略且给了 `--config` 时，按配置内容自动判断：有 `sources` 就是 agent，否则 hub。

3 节点本机演示（一个发现网络）：

```bash
# 终端 1：启动 3 个轻量 TCP 测试节点，并持续刷新 .nodes-3 声明
python test-nodes/local_nodes_3.py

# 终端 2：agent 扫描同一个目录，所有节点都属于“测试网络”
python server.py --role agent --config config/agent.local.json  # 127.0.0.1:8091
```

浏览器打开 `http://127.0.0.1:8091/` 看 3 节点本机页。
`agent.local.json` 默认不配 `hub_url`；要测试 hub，在配置里加
`"hub_url": "http://127.0.0.1:8090"`，再启动 hub 即可。

旧的 `test-nodes/local_nodes.py` 是依赖 msp-py 的真实 MSP 三节点示例，仍然保留；
`local_nodes_3.py` 则是不依赖第三方包、纯 TCP 的三节点演示。

## 配置要点

- `site`：站点标识，hub 只接受白名单里的 site；
- `device`：设备标识（ASCII `[a-z0-9_-]`），教师机建议部署时写死；
- `sources`：`dir`（声明目录，有租约）/ `peers`（manual 表，无租约）/ `cmd`（外部命令）；
- `token`：支持 `{"file": "token.txt"}`，只从文件读，不进仓库；
- `overlay`：`topology.json`，只覆盖展示字段（`label/role/description/tools/signals/service`），
  **不覆盖 `status/endpoint/channel`**；标了 `"discover": "static"` 的条目会作为静态节点入图；
- `base_path`：反代到子路径（如 `/msp-graph/`）时使用。


### overlay 里的工具与信号（可选，用于详情面板）

`tools` 里的每一项既可以是**字符串**（只显示名字），也可以是**对象**（展开成卡片）：

```jsonc
{
  "nodes": [
    {
      "node_id": "schedule4",
      "label": "电子课表",
      "role": "启动器插件",
      "description": "完整的电子课表程序……",
      "tools": [
        "simple-tool",
        {
          "name": "get-lesson-state",
          "description": "查询当前实时上课状态",
          "inputs": [],
          "returns": [
            { "name": "isInClass", "type": "bool", "description": "是否在上课" }
          ]
        }
      ],
      "signals": [
        {
          "name": "schedule.class.start",
          "description": "上课事件（非上课 → 上课时发布一次）",
          "trigger": "每次上课时",
          "payload": [
            { "name": "subject", "type": "string", "description": "科目" }
          ]
        }
      ]
    }
  ]
}
```

字段说明：

| 字段 | 说明 |
|---|---|
| `tools[].name` | 工具名（等宽显示） |
| `tools[].description` | 一句话说明 |
| `tools[].inputs[]` | `{name, type, description, required?}` |
| `tools[].returns[]` | `{name, type, description}` |
| `signals[].name` | 信号路径，例如 `schedule.class.start` |
| `signals[].description` | 信号说明 |
| `signals[].trigger` | 触发时机，例如「每次上课时」「每天 12:00」 |
| `signals[].payload[]` | `{name, type, description}` |

老的字符串写法完全兼容，不需要改配置文件。

## 部署（Windows 一体机 / 服务器）

```text
D:\MSPGraph\                 ← 非还原分区（C 盘有冰点，重启会回滚）
├── server.py  mspgraph\  web\  topology.json
├── config\agent.json        ← 每台设备唯一：site / device / hub_url / sources
├── config\token.txt
└── nodes\a\  nodes\b\       ← 节点声明目录（MSP 节点写入）
```

- 服务器：`pwsh -File deploy\windows\start-hub.ps1`，用计划任务（SYSTEM，开机）或 NSSM 常驻；
- 一体机 / 教师机：`pwsh -File deploy\windows\start-agent.ps1`，每台把 `device` 写死；
- 防火墙：**只在服务器**放行 TCP 8090；一体机不需要任何入站规则；
- 自启：C 盘的启动项会被冰点回滚 → 要么进一次镜像（计划任务），要么由桌面应用拉起；
- 反代：hub 配 `"base_path": "msp-graph"`，前端全部使用相对路径，可直接挂在 `/msp-graph/`；
- 更新：直接覆盖 D 盘文件，不需要解冻。

## 上报协议

agent 每 `interval` 秒向 `POST {hub_url}/api/report` 发一次全量快照：

```jsonc
{
  "proto": "msp-graph/1",
  "site": "school-a",
  "device": "classroom-03",
  "agent_version": "0.4.0",
  "nodes": [{"node_id": "...", "source": "...", "endpoint": "127.0.0.1:7401",
             "transport": "tcp", "status": "online", "fresh": true}],
  "edges": [{"source": "...", "target": "...", "kind": "connected"}]
}
```

hub 按 `(site, device)` 保存最新快照：30 s 未上报 → 该设备节点标 `unreachable`，
600 s 后移除并在 `degraded` 里留记录。上报失败时 agent 指数退避（上限 5 分钟），
本地页不受影响。

## 接口

| 方法 | 路径 | 归属 |
|---|---|---|
| GET | `/api/graph` | agent / hub |
| GET | `/api/node/<id>` | agent / hub |
| GET | `/api/health` | agent / hub |
| POST | `/api/report` | hub（可选 Bearer token） |

前端按 `channel`（= 数据源名）分组，顶部下拉框可只看某一个网络。

## 图 / 列表两种视图

- 顶栏「图 / 列表」切换；列表按 `设备 → 网络 → 节点` 排序，含状态点、名称、设备·网络、endpoint、状态（含“本机 / 声明过期”标签）；
- 与网络下拉框、搜索联动；点任意一行打开右侧/底部详情；
- 选择记在 `localStorage`，也可用 `?view=list` 直接打开列表；
- 列表模式不跑力导向、也不重绘画布；图模式在布局预热约 3 秒后冻结并自动取景，避免节点持续漂移导致取景失效。

## 力学开关

顶栏「力学」按钮控制力导向布局：

- **开**（绿点）：重新触发布局，最多迭代约 5 秒，静稳或达到预算即停并自动取景；
- **关**（灰点）：冻结当前坐标，不再模拟，节点位置只会因手动拖拽改变；
- 拖拽节点松手后会自动重新收敛（力学关闭时保持手动位置）；
- 状态记在 `localStorage`，也可用 `?physics=0` 默认关闭。

实现上把力导向从“永不停止/固定帧数硬停”改成“固定迭代预算 + 提前静稳退出 + 停稳归零速度”：
向心力随迭代衰减，避免整张图被缓慢拖向原点导致“看起来一直在动、又像失效”。

## 触摸与一体机

- **命中半径**：触摸时节点命中半径放大（`pointerPad` 24 px），手指点偏一点也能选中；
- **双指缩放**：两指张合缩放，双指中点跟随平移；单指拖动平移、点节点看详情；
- **底部抽屉**：窄屏（≤900 px）详情面板从右侧改为底部抽屉，带拖动提示条，关闭按钮 44 px；
- **控件尺寸**：`pointer: coarse` 下按钮/下拉项/详情行高 ≥ 44 px，字号加大一档，画布标签同步放大；
- **kiosk 手势**：`touch-action: none`（画布）、`overscroll-behavior: none`、点击高亮关闭、长按菜单屏蔽；
- **提示文案**：触摸设备自动显示“单指拖动 · 双指缩放”，鼠标设备显示“拖拽移动 · 滚轮缩放”。

自动化验证时可用 `?debug=1` 暴露 `window.__msp`（只读状态与 `hitNode` 等，便于 CDP 断言）。

## 测试

```bash
python -m unittest discover -s tests -v
```

覆盖：目录租约新鲜/过期、peers 忽略时间戳、节点 id 与状态、自动边与截断、
overlay 只改展示字段、静态节点、hub 的 site 白名单与 TTL、token 校验、agent 上报结构。

## 已知限制

- 不做 MSP 握手：`status` 只是 TCP 可达性，`connected` 也只代表两端都探活成功；
- overlay 不能改写在线状态，静态节点只认 `tcp`/`service` 两种 check（Windows 上 `systemctl` 不存在 → `unknown`）；
- 网络分组靠发现源名称，不支持“跨源自动连边”；
- 页面无登录：hub 只暴露只读数据，但仍应只绑内网 / tailnet，必要时开 token；
- agent 的 `queue` 只保留最新快照，不补发历史。
