"""在 Qt 进程内启动 HTML 目录自带的后端。

这里刻意**复用** ``HTML/mspgraph`` 与 ``HTML/server.py``，而不是另写一套
API：前端请求什么，桌面容器就原样提供什么。后端监听 127.0.0.1 的临时端口，
默认不对外暴露，也不改动原部署方式。

角色：

- ``legacy``：静态拓扑 + systemd/TCP 探活（原 8090 模式）；
- ``agent``：读配置里的发现源，生成本机图，并按配置向 hub 上报；
- ``hub``：接收各设备上报，按 TTL 合并成全局视图。
"""
from __future__ import annotations

import contextlib
import dataclasses
import importlib.util
import json
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from dataclasses import dataclass
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import ModuleType

ROLE_LABELS = {
    "legacy": "静态拓扑",
    "agent": "本机采集",
    "hub": "全局聚合",
}

#: legacy 桌面模式默认用固定端口，保证 localStorage（图/列表、力学开关）
#: 在多次启动之间仍然属于同一个 origin；被占用时自动顺延。
DEFAULT_LEGACY_PORT = 8095

_READY_TIMEOUT = 12.0
_STOP_TIMEOUT = 5.0


class BackendError(RuntimeError):
    """后端启动失败（配置错误、端口占用、HTML 缺失等）。"""


@dataclass(frozen=True)
class BackendInfo:
    """启动完成后的后端信息。"""

    mode: str
    host: str
    port: int
    base_path: str = ""

    @property
    def display_host(self) -> str:
        if self.host in {"", "0.0.0.0", "::", "[::]"}:
            return "127.0.0.1"
        return self.host

    @property
    def root_url(self) -> str:
        host = self.display_host
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        prefix = ""
        clean = self.base_path.strip("/")
        if clean:
            prefix = f"/{clean}"
        return f"http://{host}:{self.port}{prefix}/"

    @property
    def label(self) -> str:
        return ROLE_LABELS.get(self.mode, self.mode)


def _load_legacy_module(html_dir: Path) -> ModuleType:
    """按文件路径加载 ``HTML/server.py``，避免和别的 ``server`` 模块冲突。"""
    name = "_msp_html_server"
    existing = sys.modules.get(name)
    if existing is not None:
        return existing

    path = html_dir / "server.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise BackendError(f"无法加载后端入口：{path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        sys.modules.pop(name, None)
        raise BackendError(f"加载 {path} 失败：{exc}") from exc
    return module


class EmbeddedBackend:
    """管理一个在后台线程运行的 ThreadingHTTPServer。"""

    def __init__(
        self,
        html_dir: Path,
        *,
        mode: str = "legacy",
        config_path: Path | None = None,
        host: str | None = None,
        port: int | None = None,
        verbose: bool = False,
    ) -> None:
        if mode not in ROLE_LABELS:
            raise BackendError(f"未知模式：{mode}")
        self.html_dir = Path(html_dir).resolve()
        self.mode = mode
        self.config_path = Path(config_path).resolve() if config_path else None
        self.host = host
        self.port = port
        self.verbose = verbose

        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._service = None
        self._info: BackendInfo | None = None
        self._error: str | None = None
        self._lock = threading.Lock()

    # -- 生命周期 ------------------------------------------------------
    def start(self) -> BackendInfo:
        with self._lock:
            if self._server is not None and self._info is not None:
                return self._info

        self._error = None
        if not self.html_dir.is_dir():
            raise BackendError(f"HTML 目录不存在：{self.html_dir}")

        self._prepare_imports()
        try:
            if self.mode == "legacy":
                server, base_path = self._build_legacy()
            elif self.mode == "agent":
                server, base_path = self._build_agent()
            else:
                server, base_path = self._build_hub()
        except BackendError:
            self._stop_service()
            raise
        except Exception as exc:
            self._stop_service()
            raise BackendError(f"启动 {self.mode} 后端失败：{exc}") from exc

        server.daemon_threads = True
        server.allow_reuse_address = True

        self._server = server
        bound_host, bound_port = server.server_address[:2]
        info = BackendInfo(
            mode=self.mode,
            host=str(bound_host),
            port=int(bound_port),
            base_path=base_path,
        )
        self._info = info

        self._thread = threading.Thread(
            target=self._serve,
            args=(server,),
            name=f"msp-{self.mode}-http",
            daemon=True,
        )
        self._thread.start()

        try:
            self._wait_ready(info)
        except BackendError:
            self.stop()
            raise
        self._log(f"{info.label} 后端已就绪：{info.root_url}")
        return info

    def stop(self) -> None:
        with self._lock:
            server = self._server
            thread = self._thread
            self._server = None
            self._thread = None
            self._info = None

        self._stop_service()

        if server is not None:
            # shutdown() 会等待 serve_forever 退出；必须先从别的线程调用。
            if thread is not None and thread.is_alive():
                with contextlib.suppress(Exception):
                    server.shutdown()
            with contextlib.suppress(Exception):
                server.server_close()
            if thread is not None and thread.is_alive():
                thread.join(timeout=_STOP_TIMEOUT)
            self._log("后端已停止")

    def __enter__(self) -> EmbeddedBackend:  # noqa: PYI034 - 不引入 3.11 的 Self
        self.start()
        return self

    def __exit__(self, *_exc) -> None:
        self.stop()

    @property
    def info(self) -> BackendInfo | None:
        return self._info

    @property
    def running(self) -> bool:
        return self._server is not None

    # -- 内部：导入与构建 ---------------------------------------------
    def _prepare_imports(self) -> None:
        root = str(self.html_dir)
        if root not in sys.path:
            sys.path.insert(0, root)
        try:
            import mspgraph  # noqa: F401
            from mspgraph import httpd  # noqa: F401
        except Exception as exc:
            raise BackendError(
                f"无法导入 {self.html_dir / 'mspgraph'}：{exc}"
            ) from exc

    def _build_legacy(self) -> tuple[ThreadingHTTPServer, str]:
        html_server = _load_legacy_module(self.html_dir)
        host = self.host or "127.0.0.1"
        handler = self._quiet_handler(html_server.LegacyHandler)

        if self.port is None:
            # 固定端口优先，端口冲突时顺延，最后才让系统分配临时端口。
            candidates = [DEFAULT_LEGACY_PORT, DEFAULT_LEGACY_PORT + 1, DEFAULT_LEGACY_PORT + 2, 0]
        else:
            candidates = [self.port]

        last_error: OSError | None = None
        for port in candidates:
            try:
                server = ThreadingHTTPServer((host, port), handler)
            except OSError as exc:
                last_error = exc
                continue
            return server, ""
        assert last_error is not None
        raise BackendError(self._bind_error(host, candidates[-1], last_error))

    def _build_agent(self) -> tuple[ThreadingHTTPServer, str]:
        from mspgraph import httpd
        from mspgraph.agent import AgentService
        from mspgraph.config import ConfigError, load_agent_config

        cfg_path = self._require_config()
        try:
            cfg = load_agent_config(cfg_path)
        except ConfigError as exc:
            raise BackendError(str(exc)) from exc

        if self.host:
            cfg = dataclasses.replace(cfg, listen_host=self.host)
        if self.port is not None:
            cfg = dataclasses.replace(cfg, listen_port=self.port)

        service = AgentService(cfg)
        self._service = service
        handler = httpd.make_handler(
            role="agent",
            service=service,
            web_dir=self.html_dir / "web",
            token=None,
            base_path=cfg.base_path,
        )
        try:
            server = ThreadingHTTPServer(
                (cfg.listen_host, cfg.listen_port), self._quiet_handler(handler)
            )
        except OSError as exc:
            raise BackendError(
                self._bind_error(cfg.listen_host, cfg.listen_port, exc)
            ) from exc
        service.start_pusher()
        return server, cfg.base_path

    def _build_hub(self) -> tuple[ThreadingHTTPServer, str]:
        from mspgraph import httpd
        from mspgraph.config import ConfigError, load_hub_config
        from mspgraph.hub import HubService

        cfg_path = self._require_config()
        try:
            cfg = load_hub_config(cfg_path)
        except ConfigError as exc:
            raise BackendError(str(exc)) from exc

        if self.host:
            cfg = dataclasses.replace(cfg, listen_host=self.host)
        if self.port is not None:
            cfg = dataclasses.replace(cfg, listen_port=self.port)

        # 与 HTML/server.py 的 run_hub 保持一致：没配 overlay 就用仓库里的
        # topology.json 补展示字段。
        overlay = cfg.overlay
        if overlay is None:
            topology = self.html_dir / "topology.json"
            if topology.is_file():
                overlay = str(topology)
        cfg = dataclasses.replace(cfg, overlay=overlay)

        service = HubService(cfg)
        self._service = service
        handler = httpd.make_handler(
            role="hub",
            service=service,
            web_dir=self.html_dir / "web",
            token=cfg.token,
            base_path=cfg.base_path,
        )
        try:
            server = ThreadingHTTPServer(
                (cfg.listen_host, cfg.listen_port), self._quiet_handler(handler)
            )
        except OSError as exc:
            raise BackendError(
                self._bind_error(cfg.listen_host, cfg.listen_port, exc)
            ) from exc
        return server, cfg.base_path

    def _quiet_handler(self, base):
        """桌面容器的轮询会频繁打 /api/ 日志；默认静音，--verbose 再打开。"""
        verbose = self.verbose

        class Handler(base):
            def log_message(self, fmt, *args):
                if verbose:
                    super().log_message(fmt, *args)

        return Handler

    def _require_config(self) -> Path:
        if self.config_path is None:
            raise BackendError(f"{self.mode} 模式需要 --config 指定配置文件")
        if not self.config_path.is_file():
            raise BackendError(f"配置文件不存在：{self.config_path}")
        return self.config_path

    @staticmethod
    def _bind_error(host: str, port: int, exc: OSError) -> str:
        detail = f"无法监听 {host}:{port}：{exc}"
        if getattr(exc, "winerror", None) == 10048 or getattr(exc, "errno", None) == 98:
            detail += "\n端口已被占用：请换一个 --port，或先关掉占用该端口的程序。"
        return detail

    # -- 内部：运行与就绪 ---------------------------------------------
    def _serve(self, server: ThreadingHTTPServer) -> None:
        try:
            server.serve_forever(poll_interval=0.2)
        except Exception:  # noqa: BLE001 - 记录到状态里，便于界面展示
            self._error = traceback.format_exc()
            print(f"[backend] HTTP 服务异常：\n{self._error}", flush=True)

    def _wait_ready(self, info: BackendInfo) -> None:
        url = info.root_url + "api/health"
        deadline = time.monotonic() + _READY_TIMEOUT
        last_error: str = ""
        while time.monotonic() < deadline:
            if self._error:
                raise BackendError(f"HTTP 服务启动失败：\n{self._error}")
            try:
                request = urllib.request.Request(url, headers={"Cache-Control": "no-store"})
                with urllib.request.urlopen(request, timeout=0.8) as response:
                    if response.status == 200:
                        json.loads(response.read().decode("utf-8"))
                        return
            except (urllib.error.URLError, OSError, ValueError) as exc:
                last_error = str(exc)
            time.sleep(0.1)
        raise BackendError(f"后端在 {_READY_TIMEOUT:.0f}s 内没有响应：{url}\n{last_error}")

    def _stop_service(self) -> None:
        service = self._service
        self._service = None
        if service is not None:
            with contextlib.suppress(Exception):
                service.stop()

    def _log(self, message: str) -> None:
        if self.verbose:
            print(f"[backend] {message}", flush=True)
