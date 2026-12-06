# MSP 节点网络可视化

[MSP（Model Sensing Protocol）](https://github.com/hxh230802/MSP) 节点网络的可视化工具仓库。
同一套只读可视化方案的不同实现放在各自目录中：

| 目录 | 状态 | 技术栈 |
|---|---|---|
| [HTML](HTML/) | ✅ 可用 | 原生 HTML / CSS / Canvas + Python 标准库服务（agent / hub） |
| [PyQt](PyQt/) | ✅ 可用 | Python + PyQt6 + QtWebEngine（内嵌 HTML 桌面容器） |
| [C++](C++/) | ⏳ 规划 | C++ 实现 |

> 原来的 `Python/` 占位目录已改名为 `PyQt/`。

## HTML 实现

只读节点图：主页是节点网络，点击节点查看详情；支持 **图 / 列表** 两种视图、**力学开关**、
按网络筛选、触摸屏与教室一体机。数据来自节点声明目录、peer 表或聚合服务器，不做 MSP 握手、
不执行写操作。

当前演示拓扑是 **3 个测试节点、单个“测试网络”**；原来的树莓派 / 阿里云节点已删除。

- **角色**：`legacy`（静态拓扑）/ `agent`（设备采集 + 本地上报）/ `hub`（服务器聚合）
- **依赖**：Python 3.10+，零第三方依赖；前端不使用 CDN
- **快速开始**：

```bash
cd HTML

# 1) 起 3 个轻量 TCP 测试节点（同一个发现网络，端口 7401-7403）
python test-nodes/local_nodes_3.py

# 2) 设备（采集 + 本地页）
python server.py --role agent --config config/agent.local.json

# 3) 可选：服务器（聚合）；需要在 agent 配置里加 hub_url
python server.py --role hub --config config/hub.local.json

# 4) 静态拓扑模式：不启动测试节点也能看到 3 个节点（离线状态）
python server.py --host 127.0.0.1 --port 8090
```

浏览器打开 <http://127.0.0.1:8091/>（本机 3 节点）或 <http://127.0.0.1:8090/>（全局 / 静态）。

1000 节点演示（MSP 节点注册目录约定）：`python test-nodes/msp_nodes.py` 起 1000 个测试节点，
声明写到 `HTML/.msp/nodes/`；再用 `python server.py --role agent --config config/agent.msp.json`
起 agent，打开 <http://127.0.0.1:8091/>。Windows 下也可以直接 `start-html.bat msp`（默认网格 + 力学关）。

详细说明见 [HTML/README.md](HTML/README.md)；
跨机节点网络发现的设计文档在 [HTML/docs/MSP-跨机节点网络发现方案.md](HTML/docs/MSP-跨机节点网络发现方案.md)。

## PyQt 桌面容器

把上面的 HTML 实现装进一个原生 Qt 窗口，适合教室一体机 / Windows 教师机：

```powershell
cd PyQt
python -m venv --prompt MSP-Graph-Qt .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

`.venv/` 不入库；首次使用运行 `setup-venv.bat` 创建，`run.bat` 会自动优先使用它。

- 进程内启动 HTML 自带后端（`legacy` / `agent` / `hub`），默认只绑 `127.0.0.1`；
- 默认静态拓扑为 3 个测试节点；启动 `HTML/test-nodes/local_nodes_3.py` 后可在线；
- 不复制前端资源，直接读取 `../HTML`，HTML 更新后重启即可；
- 顶部工具条、全屏 / kiosk、状态轮询、错误重试、QWebChannel 桥、窗口状态持久化；
- 支持 `--url` 连接已有服务，或用 `--self-test` 无头自检。

详见 [PyQt/README.md](PyQt/README.md)。

## 目录结构

```text
.
├── HTML/                 # 当前实现（服务端 + 前端 + 测试 + 部署脚本）
│   ├── server.py         # 入口：--role legacy|agent|hub
│   ├── mspgraph/         # 发现、探活、图构建、hub 存储、HTTP
│   ├── web/              # 前端（Canvas 力导向图 / 列表视图）
│   ├── config/           # agent / hub 配置样例
│   ├── test-nodes/       # 3 节点 TCP 测试网络启动器
│   ├── tests/            # 单元 + HTTP 集成测试
│   └── docs/             # 方案与实现文档
├── PyQt/                 # PyQt6 桌面容器（复用 HTML 后端与前端）
│   ├── main.py           # 入口
│   ├── msp_qt/           # 后端管理、窗口、桥、主题
│   └── assets/           # 注入网页的 bridge.js
└── C++/                  # 预留：C++ 实现
```

## 边界

- 只读：不写节点配置、不重启节点、不暴露 grants / token；
- `connected` 只代表两端 TCP 可达，不代表已完成 MSP 握手；
- 页面无登录，部署时应只绑内网 / tailnet，必要时启用 token。
