"""应用启动：解析参数、起后端、装主窗口。"""
from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path

from . import __version__
from .backend import BackendError, EmbeddedBackend
from .paths import resolve_html_dir


def _detect_mode(config_path: Path) -> str:
    try:
        data = json.loads(config_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return "hub"
    return "agent" if isinstance(data, dict) and data.get("sources") else "hub"


def _normalise_url(raw: str) -> str:
    value = raw.strip()
    if not value:
        raise ValueError("--url 不能为空")
    if "://" not in value:
        value = "http://" + value
    return value if value.endswith("/") else value + "/"


def run(args) -> int:
    # Qt 相关模块必须在环境变量（offscreen / Chromium flags）设置之后再导入。
    # 默认只保留致命日志；显卡/VM 上的 GL 回退提示会刷满控制台。
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--log-level=3")
    from PyQt6.QtCore import Qt, QTimer
    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import QApplication, QMessageBox

    from .theme import apply_theme
    from .window import MainWindow

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication([sys.argv[0]])
    app.setOrganizationName("MSP")
    app.setApplicationName("MSPGraphQt")

    try:
        html_dir = resolve_html_dir(args.html_dir)
    except FileNotFoundError as exc:
        if args.self_test:
            print("SELFTEST_FAIL " + json.dumps({"error": str(exc)}, ensure_ascii=False))
            return 2
        QMessageBox.critical(None, "找不到 HTML", str(exc))
        return 2

    if args.verbose:
        print(f"[msp-qt] HTML 目录：{html_dir}", flush=True)

    icon_path = html_dir / "web" / "favicon.svg"
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))
    apply_theme(app)

    backend: EmbeddedBackend | None = None
    if args.url:
        try:
            base_url = _normalise_url(args.url)
        except ValueError as exc:
            if args.self_test:
                print("SELFTEST_FAIL " + json.dumps({"error": str(exc)}, ensure_ascii=False))
                return 2
            QMessageBox.critical(None, "地址无效", str(exc))
            return 2
        mode = "external"
    else:
        mode = args.mode
        if mode == "auto":
            mode = _detect_mode(Path(args.config)) if args.config else "legacy"
        config_path = Path(args.config) if args.config else None
        backend = EmbeddedBackend(
            html_dir,
            mode=mode,
            config_path=config_path,
            host=args.host,
            port=args.port,
            verbose=args.verbose,
        )
        try:
            info = backend.start()
        except BackendError as exc:
            if args.self_test:
                print(
                    "SELFTEST_FAIL "
                    + json.dumps({"error": str(exc), "mode": mode}, ensure_ascii=False)
                )
                return 2
            QMessageBox.critical(
                None,
                "本地后端启动失败",
                f"{exc}\n\nHTML 目录：{html_dir}\n"
                "可以先用 `python HTML/server.py` 手动启动，"
                "再用本程序加 `--url http://127.0.0.1:8090/` 连接。",
            )
            return 2
        base_url = info.root_url
        print(f"[msp-qt] {mode} 后端：{base_url}", flush=True)

    window = None
    timeout_timer = None
    exit_code = 0
    try:
        window = MainWindow(
            backend=backend,
            base_url=base_url,
            mode=mode,
            html_dir=html_dir,
            kiosk=bool(args.kiosk and not args.self_test),
            auto_devtools=bool(args.devtools and not args.self_test),
            verbose=args.verbose,
            selftest=args.self_test,
            screenshot=Path(args.screenshot).resolve() if args.screenshot else None,
        )

        if backend is not None:
            app.aboutToQuit.connect(backend.stop)

        if args.self_test:
            timeout_ms = max(5000, int(args.selftest_timeout * 1000))
            timeout_timer = QTimer(window)
            timeout_timer.setSingleShot(True)
            timeout_timer.timeout.connect(
                lambda: window.abort_selftest(f"自检超时（{args.selftest_timeout:.0f}s）")
            )
            timeout_timer.start(timeout_ms)

        window.show_shell()
        exit_code = app.exec()
    finally:
        if timeout_timer is not None:
            timeout_timer.stop()
        if backend is not None:
            backend.stop()
    return int(exit_code)


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="msp-graph-qt",
        description="MSP 节点网 PyQt6 桌面容器（内嵌 HTML 实现）",
    )
    parser.add_argument(
        "--mode",
        choices=("auto", "legacy", "agent", "hub"),
        default="auto",
        help="后端角色；auto：无配置用 legacy，有配置按内容判断（默认）",
    )
    parser.add_argument("--config", help="agent / hub 配置文件路径")
    parser.add_argument("--host", help="覆盖监听地址（默认 legacy=127.0.0.1，其余按配置）")
    parser.add_argument("--port", type=int, help="覆盖监听端口（0 = 临时端口）")
    parser.add_argument("--url", help="不启动内置后端，直接加载已有服务根地址")
    parser.add_argument("--html-dir", help="HTML 根目录（也可用 MSP_HTML_DIR）")
    parser.add_argument("--kiosk", action="store_true", help="全屏展示，Esc 退出全屏")
    parser.add_argument("--devtools", action="store_true", help="启动后打开开发者工具")
    parser.add_argument("--verbose", "-v", action="store_true", help="输出后端与网页日志")
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="无头自检：加载页面、检查桥/画布/节点，成功后退出",
    )
    parser.add_argument("--screenshot", help="配合 --self-test：把窗口截图保存到该路径")
    parser.add_argument(
        "--selftest-timeout",
        type=float,
        default=35.0,
        help="自检超时秒数（默认 35）",
    )
    parser.add_argument("--version", action="version", version=f"MSP Graph Qt {__version__}")
    args = parser.parse_args(argv)

    if args.self_test:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        os.environ.setdefault(
            "QTWEBENGINE_CHROMIUM_FLAGS",
            "--disable-gpu --disable-gpu-compositing --no-sandbox",
        )
        os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
    if args.mode in {"agent", "hub"} and not args.config and not args.url:
        parser.error(f"--mode {args.mode} 需要 --config，或用 --url 连接已有服务")
    if args.screenshot and not args.self_test:
        parser.error("--screenshot 只能和 --self-test 一起使用")

    try:
        return run(args)
    except Exception as exc:  # noqa: BLE001 - 入口兜底，避免 GUI 静默消失
        traceback.print_exc()
        if args.self_test:
            print(
                "SELFTEST_FAIL "
                + json.dumps(
                    {"error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()},
                    ensure_ascii=False,
                ),
                flush=True,
            )
        return 1
