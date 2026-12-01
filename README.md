# MSP 节点网络可视化

[MSP（Model Sensing Protocol）](https://github.com/hxh230802/MSP) 节点网络的可视化工具仓库。
同一套只读可视化方案的不同实现放在各自目录中：

| 目录 | 状态 | 技术栈 |
|---|---|---|
| [HTML](HTML/) | ✅ 可用 | 原生 HTML / CSS / Canvas + Python 标准库服务（agent / hub） |
| [Python](Python/) | ⏳ 规划 | 纯 Python 实现 |
| [C++](C++/) | ⏳ 规划 | C++ 实现 |

## HTML 实现

只读节点图：主页是节点网络，点击节点查看详情；支持 **图 / 列表** 两种视图、**力学开关**、
按网络筛选、触摸屏与教室一体机。数据来自节点声明目录、peer 表或聚合服务器，不做 MSP 握手、
不执行写操作。

- **角色**：`legacy`（静态拓扑）/ `agent`（设备采集 + 本地上报）/ `hub`（服务器聚合）
- **依赖**：Python 3.10+，零第三方依赖；前端不使用 CDN
- **快速开始**：

```bash
cd HTML

# 1) 可选：起两组本机测试节点（7301-7307）
python test-nodes/local_nodes.py

# 2) 服务器（聚合）
python server.py --role hub --config config/hub.local.json

# 3) 设备（采集 + 本地页）
python server.py --role agent --config config/agent.local.json

# 4) 旧的静态拓扑模式
python server.py --host 127.0.0.1 --port 8090
```

浏览器打开 <http://127.0.0.1:8090/>（全局）或 <http://127.0.0.1:8091/>（本机）。

详细说明见 [HTML/README.md](HTML/README.md)；
跨机节点网络发现的设计文档在 [HTML/docs/MSP-跨机节点网络发现方案.md](HTML/docs/MSP-跨机节点网络发现方案.md)。

## 目录结构

```text
.
├── HTML/                 # 当前实现（服务端 + 前端 + 测试 + 部署脚本）
│   ├── server.py         # 入口：--role legacy|agent|hub
│   ├── mspgraph/         # 发现、探活、图构建、hub 存储、HTTP
│   ├── web/              # 前端（Canvas 力导向图 / 列表视图）
│   ├── config/           # agent / hub 配置样例
│   ├── test-nodes/       # 本机 MSP 测试节点启动器
│   ├── tests/            # 单元 + HTTP 集成测试
│   └── docs/             # 方案与实现文档
├── Python/               # 预留：纯 Python 实现
└── C++/                  # 预留：C++ 实现
```

## 边界

- 只读：不写节点配置、不重启节点、不暴露 grants / token；
- `connected` 只代表两端 TCP 可达，不代表已完成 MSP 握手；
- 页面无登录，部署时应只绑内网 / tailnet，必要时启用 token。
