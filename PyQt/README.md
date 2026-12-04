# MSP 节点网 · PyQt6 桌面容器

把仓库 `HTML/` 里的只读节点网装进一个 **PyQt6 + QtWebEngine** 窗口：
Python 负责启动后端、承载网页、管理窗口和系统集成；节点图仍然由原来的
`HTML/web/index.html` + `app.js` 绘制。

桌面版直接读取 `../HTML`，不复制前端资源；HTML 更新后重启容器即可生效。

## 目录

```text
PyQt/
├── main.py                 # 入口：python main.py
├── msp_qt/
│   ├── app.py              # 参数解析、QApplication、启动/收尾
│   ├── backend.py          # 进程内 HTTP 后端（legacy / agent / hub）
│   ├── window.py           # 主窗口、工具栏、状态轮询、错误页、自检
│   ├── bridge.py           # QWebChannel：window.mspShell
│   ├── paths.py            # 定位 ../HTML
│   └── theme.py            # Qt 侧配色与 QSS
├── assets/bridge.js        # 注入网页的桥接脚本（不改 DOM 业务逻辑）
├── run.bat / run.ps1       # Windows 启动脚本（优先用 .venv）
├── setup-venv.bat          # 创建 .venv 并安装依赖
├── requirements.txt
└── README.md
```

## 架构

```text
┌──────────────────────────── PyQt 进程 ────────────────────────────┐
│  QApplication                                                    │
│    └─ MainWindow                                                 │
│         ├─ 顶部工具条（导航 / 全屏 / 浏览器 / 菜单）             │
│         ├─ QWebEngineView  ──http──┐                             │
│         ├─ QWebChannel  bridge     │                             │
│         └─ 状态栏（节点数 / 地址 / 缩放）                           │
│                                    │                             │
│  EmbeddedBackend（后台线程）        │                             │
│    ├─ sys.path.insert(../HTML)     │                             │
│    ├─ HTML/server.py LegacyHandler │  ← 复用原后端，不重写 API   │
│    │   或 mspgraph.httpd.make_handler                            │
│    └─ 监听 127.0.0.1:8095（legacy）◄┘                            │
│         ├─ GET /            HTML/web/*                           │
│         ├─ GET /api/graph   节点/边                              │
│         └─ GET /api/health  角色/版本                            │
└──────────────────────────────────────────────────────────────────┘
```

- **后端在进程内线程里运行**，退出窗口时 `server.shutdown()` + `server_close()`；
- **网页通过 HTTP 加载**，所以 `fetch('api/graph')`、localStorage、相对路径都和
  浏览器里完全一致，不需要给 `file://` 打补丁；
- **`window.mspShell`** 由 QWebChannel 注入，网页可以主动调 Qt（见下）。

## 安装

要求 Python 3.10+（当前在 Python 3.14.6 / PyQt6 6.12.1 / Qt 6.12.0 上验证）。

`.venv/` 不入库。首次使用运行 `setup-venv.bat`，或手动创建：

```powershell
cd PyQt
python -m venv --prompt MSP-Graph-Qt .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

`run.bat` / `run.ps1` 会自动优先使用 `.venv`。

`PyQt6-WebEngine` 会带一个约 130 MB 的 Qt WebEngine 运行时，第一次安装稍慢；
`.venv` 完整大小约 570 MB。

## 运行

先激活虚拟环境（`run.bat` 会自动找 `.venv`，可跳过）：

```powershell
cd PyQt
.\.venv\Scripts\Activate.ps1
```

```powershell
# 默认：legacy 静态拓扑（3 个测试节点，127.0.0.1:8095）
python main.py

# 双击也可（自动优先 .venv）
run.bat

# 本机 agent（读取 HTML/config/agent.local.json 的 .nodes-3）
python main.py --mode agent --config ..\HTML\config\agent.local.json

# 服务器 hub
python main.py --mode hub --config ..\HTML\config\hub.local.json

# 连接已经在跑的服务，不在本进程里起后端
python main.py --url http://127.0.0.1:8090/

# 教室一体机 kiosk（全屏，Esc 退出全屏，Ctrl+Q 退出）
python main.py --kiosk --mode agent --config ..\HTML\config\agent.local.json
```

默认模式是 `auto`：

- 没给 `--config` → `legacy`；
- 给了 `--config`，按配置里有没有 `sources` 自动判断 `agent` / `hub`；
- 给了 `--url` → 外部模式。

### 3 个测试节点

`HTML/test-nodes/local_nodes_3.py` 会启动 3 个轻量 TCP 监听节点
（`127.0.0.1:7401-7403`），并持续刷新 `HTML/test-nodes/.nodes-3/` 下的声明：

```powershell
# 终端 1
cd PyQt
.\.venv\Scripts\python.exe ..\HTML\test-nodes\local_nodes_3.py

# 终端 2
.\.venv\Scripts\python.exe main.py --mode agent --config ..\HTML\config\agent.local.json
```

3 个节点都属于同一个发现网络 **`测试网络`**。不启动监听也可以直接
`python main.py`：3 个静态节点都在，只是状态显示为离线。

### 如果 IDE / 命令行用了别的 Python

`main.py` 会检测：当前解释器没有 PyQt6 时，只要 `PyQt/.venv` 存在，就自动用它
重新执行；`run.bat` 也会优先用 `.venv`。VS Code 里建议把右下角解释器切到
`PyQt/.venv/Scripts/python.exe`。

### 端口

| 模式 | 默认监听 | 说明 |
|---|---|---|
| `legacy` | `127.0.0.1:8095` | 被占用时尝试 8096、8097，最后用临时端口 |
| `agent` | 配置里的 `listen`，默认 `127.0.0.1:8091` | `--port 0` 可让系统分配 |
| `hub` | 配置里的 `listen`，默认 `0.0.0.0:8090` | 只在本机用时建议加 `--host 127.0.0.1` |
| `--url` | 不启动后端 | 只加载指定服务根地址 |

## 桌面壳功能

- **导航**：后退 / 前进 / 刷新 / 首页；站外链接交给系统浏览器；
- **全屏**：F11 或顶栏「全屏」，Esc 退出；kiosk 启动即全屏；
- **状态轮询**：独立请求 `/api/graph`，顶栏显示「N 节点 · M 在线」；
- **错误页**：页面加载失败 / 渲染进程退出时显示可重试的 Qt 错误层；
- **持久化**：窗口大小/位置、缩放比例存在 `QSettings`；网页的图/列表/力学开关
  存在 WebEngine 的 localStorage；
- **网络隔离**：legacy 默认只绑 `127.0.0.1`；hub 是否对外由配置和 `--host` 决定。

### 快捷键

| 快捷键 | 动作 |
|---|---|
| `F5` / `Ctrl+R` | 刷新页面 |
| `Alt+←` / `Alt+→` | 后退 / 前进 |
| `F11` | 全屏 / 退出全屏 |
| `Esc` | 全屏时退出全屏 |
| `Ctrl+=` / `Ctrl+-` / `Ctrl+0` | 放大 / 缩小 / 重置缩放 |
| `Ctrl+Shift+O` | 在系统浏览器打开当前地址 |
| `F12` | 开发者工具 |
| `Ctrl+Q` | 退出 |

## 网页 ↔ Qt 桥

`assets/bridge.js` 在 `DocumentReady` 注入，只做增强，不改 HTML 结构：

```js
window.addEventListener('msp-shell-ready', () => {
  window.mspShell.appInfo((info) => console.log(info));
  window.mspShell.openExternal('https://example.com');
  window.mspShell.setFullscreen(true);
  window.mspShell.reload();
  window.mspShell.log('来自网页的日志');
});
```

即使 HTML 完全不调用这些接口，容器也能正常工作。

## 自检

```powershell
cd PyQt
.\.venv\Scripts\python.exe main.py --self-test
```

自检会在无头模式加载页面，检查 `msp-qt-shell` 标记、QWebChannel、canvas、
节点数量，并输出一行 `SELFTEST_OK {...}`；失败退出码非 0。

> 无头 `offscreen` 平台可能没有中文字体，截图里的 Qt 顶栏会显示方框；
> 这是 Qt offscreen 插件的字体限制，原生 Windows 桌面显示正常。

## 常见问题

**`ModuleNotFoundError: No module named 'PyQt6'`**

当前解释器没有 PyQt6。使用虚拟环境：

```powershell
.\.venv\Scripts\python.exe main.py
```

或安装依赖：

```powershell
python -m pip install -r requirements.txt
```

**页面空白 / GPU 报错**

Qt WebEngine 在远程桌面、虚拟机、老显卡上可能创建 GL 上下文失败：

```powershell
$env:QTWEBENGINE_CHROMIUM_FLAGS = "--disable-gpu"
python main.py
```

**3 个节点全离线**

`legacy` 只做 TCP 探活；先启动 `HTML/test-nodes/local_nodes_3.py`，或使用 agent 模式。

**Linux 下以 root 运行**

```bash
QTWEBENGINE_CHROMIUM_FLAGS="--no-sandbox" python main.py
```

## 边界

- 只读：容器不写节点配置、不执行 MSP 写操作；
- `connected` 仍只代表 TCP 可达，不代表 MSP 握手完成；
- 默认只绑本机；hub 若绑 `0.0.0.0`，请自行加防火墙 / 内网限制 / token；
- 网页没有登录，桌面容器也不额外加认证。
