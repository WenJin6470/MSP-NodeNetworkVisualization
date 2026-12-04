"""Qt 主窗口：壳层、WebEngine、状态与 JS 桥。"""
from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path

from PyQt6.QtCore import (
    QObject,
    QSettings,
    QStandardPaths,
    Qt,
    QTimer,
    QUrl,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QColor,
    QDesktopServices,
    QGuiApplication,
    QKeySequence,
    QShortcut,
)
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWebEngineCore import (
    QWebEngineFullScreenRequest,
    QWebEngineNewWindowRequest,
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineScript,
    QWebEngineSettings,
)
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStackedLayout,
    QStatusBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .backend import ROLE_LABELS, EmbeddedBackend
from .bridge import ShellBridge
from .paths import APP_DIR
from .theme import BG

BRIDGE_SCRIPT = APP_DIR / "assets" / "bridge.js"


class ShellWebPage(QWebEnginePage):
    """把站外链接交给系统浏览器，避免容器被“导航走”。"""

    externalRequested = pyqtSignal(QUrl)

    def __init__(self, profile: QWebEngineProfile, parent: QObject | None = None) -> None:
        super().__init__(profile, parent)
        self._allowed_base: QUrl | None = None
        self._verbose = False

    def configure(self, *, allowed_base: QUrl, verbose: bool = False) -> None:
        self._allowed_base = allowed_base
        self._verbose = verbose

    def _is_internal(self, url: QUrl) -> bool:
        base = self._allowed_base
        if base is None or not base.isValid():
            return True
        if url.scheme().lower() != base.scheme().lower():
            return False
        if url.host().lower() != base.host().lower():
            return False
        if url.port() != base.port():
            return False
        base_path = base.path() or "/"
        path = url.path() or "/"
        return path.startswith(base_path)

    def acceptNavigationRequest(
        self, url: QUrl, nav_type: QWebEnginePage.NavigationType, is_main_frame: bool
    ) -> bool:
        if is_main_frame and url.isValid():
            scheme = url.scheme().lower()
            if scheme in {"http", "https"} and not self._is_internal(url):
                self.externalRequested.emit(url)
                return False
            if scheme in {"mailto", "tel"}:
                self.externalRequested.emit(url)
                return False
        return super().acceptNavigationRequest(url, nav_type, is_main_frame)

    def createWindow(self, window_type: QWebEnginePage.WebWindowType) -> QWebEnginePage | None:
        # 不创建第二个 WebEngine 窗口；target=_blank 由 newWindowRequested 接管。
        return None

    def javaScriptConsoleMessage(
        self,
        level: QWebEnginePage.JavaScriptConsoleMessageLevel,
        message: str,
        line_number: int,
        source_id: str,
    ) -> None:
        if not self._verbose:
            return
        source = source_id.rsplit("/", 1)[-1] or "page"
        print(f"[web:{level.name}] {source}:{line_number} {message}", flush=True)


class ErrorOverlay(QWidget):
    retryRequested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ErrorOverlay")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(48, 48, 48, 48)
        layout.setSpacing(10)
        layout.addStretch(1)

        glyph = QLabel("!")
        glyph.setObjectName("ErrorGlyph")
        glyph.setFixedSize(64, 64)
        glyph.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(glyph, 0, Qt.AlignmentFlag.AlignHCenter)

        title = QLabel("页面没有加载出来")
        title.setObjectName("ErrorTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        self._detail = QLabel("请检查本地服务是否仍在运行，然后重试。")
        self._detail.setObjectName("ErrorDetail")
        self._detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._detail.setWordWrap(True)
        self._detail.setMaximumWidth(720)
        self._detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._detail, 0, Qt.AlignmentFlag.AlignHCenter)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        retry = QPushButton("重试")
        retry.setObjectName("PrimaryButton")
        retry.clicked.connect(lambda: self.retryRequested.emit())
        buttons.addWidget(retry)
        buttons.addStretch(1)
        layout.addSpacing(6)
        layout.addLayout(buttons)
        layout.addStretch(2)

    def set_error(self, detail: str) -> None:
        self._detail.setText(detail)


class MainWindow(QMainWindow):
    def __init__(
        self,
        *,
        backend: EmbeddedBackend | None,
        base_url: str,
        mode: str,
        html_dir: Path,
        kiosk: bool = False,
        auto_devtools: bool = False,
        verbose: bool = False,
        selftest: bool = False,
        screenshot: Path | None = None,
    ) -> None:
        super().__init__()
        self._backend = backend
        self._base_url = base_url if base_url.endswith("/") else base_url + "/"
        self._mode = mode
        self._html_dir = html_dir
        self._kiosk = kiosk
        self._auto_devtools = auto_devtools
        self._verbose = verbose
        self._selftest = selftest
        self._screenshot = screenshot
        self._selftest_done = False
        self._selftest_started = False
        self._selftest_attempts = 0

        self._fullscreen = False
        self._pre_fullscreen_state = None
        self._pre_fullscreen_geometry = None
        self._devtools_window: QMainWindow | None = None
        self._devtools_page: QWebEnginePage | None = None
        self._last_graph: dict = {}
        self._bridge_ready = False
        self._poll_inflight = False

        self._settings = QSettings("MSP", "MSPGraphQtTest" if selftest else "MSPGraphQt")
        self.setWindowTitle("MSP 节点网 · PyQt6 容器")
        self.setMinimumSize(960, 620)
        self._restore_window()

        self._profile = self._make_profile()
        self._build_web()
        self._build_ui()
        self._connect_page()
        self._restore_zoom()
        self._sync_nav()
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(5000)
        self._poll_timer.timeout.connect(self._poll_graph)
        self._poll_timer.start()
        QTimer.singleShot(900, self._poll_graph)

        self._load_start_page()

    # ------------------------------------------------------------------
    # 构建
    # ------------------------------------------------------------------
    def _make_profile(self) -> QWebEngineProfile:
        profile = QWebEngineProfile.defaultProfile()
        base = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation
        )
        root = Path(base) if base else Path.home() / ".msp_graph_qt"
        # 不同 mode / 端口使用独立 profile：同一台机器同时开 hub 与 agent 时，
        # Chromium 不会争同一个缓存/存储目录。
        parsed = QUrl(self._base_url)
        host = "".join(
            char if (char.isalnum() or char in "-._") else "_"
            for char in (parsed.host() or "local")
        )
        key = f"{self._mode}-{host}-{parsed.port() or 'default'}"
        cache = root / "webengine" / key / "cache"
        storage = root / "webengine" / key / "storage"
        for directory in (cache, storage):
            try:
                directory.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
        profile.setCachePath(str(cache))
        profile.setPersistentStoragePath(str(storage))
        profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.DiskHttpCache)
        profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.AllowPersistentCookies
        )
        return profile

    def _build_web(self) -> None:
        self._view = QWebEngineView(self)
        self._page = ShellWebPage(self._profile, self._view)
        self._page.configure(allowed_base=QUrl(self._base_url), verbose=self._verbose)
        self._view.setPage(self._page)
        self._view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._page.setBackgroundColor(QColor(BG))

        settings = self._page.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False)
        settings.setAttribute(QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.ErrorPageEnabled, False)
        settings.setAttribute(QWebEngineSettings.WebAttribute.ScrollAnimatorEnabled, True)

        self._bridge = ShellBridge(self)
        self._bridge.configure(
            backend_mode=self._mode,
            backend_url=self._base_url,
            verbose=self._verbose,
        )
        self._bridge.ready.connect(self._on_bridge_ready)
        self._bridge.externalRequested.connect(self._open_external)
        self._bridge.fullscreenRequested.connect(self.set_fullscreen)
        self._bridge.reloadRequested.connect(self.reload_page)
        self._bridge.logMessage.connect(self._on_bridge_log)

        self._channel = QWebChannel(self._page)
        self._channel.registerObject("shell", self._bridge)
        self._page.setWebChannel(self._channel)
        self._install_scripts()

    def _install_scripts(self) -> None:
        library = QWebEngineScript()
        library.setName("msp-qwebchannel")
        library.setSourceUrl(QUrl("qrc:///qtwebchannel/qwebchannel.js"))
        library.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        library.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        library.setRunsOnSubFrames(False)
        self._page.scripts().insert(library)

        try:
            source = BRIDGE_SCRIPT.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"[window] 读取 bridge.js 失败：{exc}", file=sys.stderr, flush=True)
            return
        bridge = QWebEngineScript()
        bridge.setName("msp-shell-bridge")
        bridge.setSourceCode(source)
        bridge.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
        bridge.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        bridge.setRunsOnSubFrames(False)
        self._page.scripts().insert(bridge)

    def _build_ui(self) -> None:
        root = QWidget(self)
        root.setObjectName("Root")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        layout.addWidget(self._build_header())

        self._progress = QProgressBar()
        self._progress.setObjectName("LoadProgress")
        self._progress.setRange(0, 100)
        self._progress.setTextVisible(False)
        self._progress.setFixedHeight(3)
        self._progress.hide()
        layout.addWidget(self._progress)

        content = QWidget(root)
        self._stack = QStackedLayout(content)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self._view)
        self._error_overlay = ErrorOverlay(content)
        self._error_overlay.retryRequested.connect(self.reload_page)
        self._stack.addWidget(self._error_overlay)
        self._stack.setCurrentWidget(self._view)
        layout.addWidget(content, 1)

        self.setCentralWidget(root)
        self._build_statusbar()

    def _build_header(self) -> QFrame:
        header = QFrame(self)
        header.setObjectName("ShellHeader")
        header.setFixedHeight(58)
        self._header = header
        row = QHBoxLayout(header)
        row.setContentsMargins(14, 0, 12, 0)
        row.setSpacing(8)

        mark = QLabel("M", header)
        mark.setObjectName("BrandMark")
        mark.setFixedSize(34, 34)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(mark)

        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.setContentsMargins(0, 0, 0, 0)
        title = QLabel("MSP 节点网", header)
        title.setObjectName("BrandTitle")
        subtitle = QLabel("PyQt6 桌面容器", header)
        subtitle.setObjectName("BrandSubtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        row.addLayout(titles)

        role = QLabel(self._mode.upper(), header)
        role.setObjectName("RolePill")
        role.setFixedHeight(22)
        role.setToolTip(f"{ROLE_LABELS.get(self._mode, self._mode)} · {self._base_url}")
        row.addWidget(role, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addSpacing(4)
        row.addWidget(self._separator(header))

        self._back_button = self._nav_button("←", "后退 (Alt+←)", self.go_back, header)
        self._forward_button = self._nav_button("→", "前进 (Alt+→)", self.go_forward, header)
        refresh_button = self._nav_button("↻", "刷新 (F5)", self.reload_page, header)
        home_button = self._nav_button("⌂", "首页", self._go_home, header)
        row.addWidget(self._back_button)
        row.addWidget(self._forward_button)
        row.addWidget(refresh_button)
        row.addWidget(home_button)
        row.addStretch(1)

        self._status_pill = QLabel("● 启动中", header)
        self._status_pill.setObjectName("StatusPill")
        self._status_pill.setFixedHeight(24)
        self._status_pill.setProperty("state", "warn")
        self._status_pill.setToolTip("正在等待页面加载")
        row.addWidget(self._status_pill, 0, Qt.AlignmentFlag.AlignVCenter)

        self._browser_button = self._header_button("浏览器", "在系统浏览器中打开", header)
        self._browser_button.clicked.connect(self.open_in_browser)
        row.addWidget(self._browser_button)

        self._fullscreen_button = self._header_button("全屏", "全屏 (F11)", header)
        self._fullscreen_button.clicked.connect(lambda: self.set_fullscreen(not self._fullscreen))
        row.addWidget(self._fullscreen_button)

        self._menu_button = QToolButton(header)
        self._menu_button.setObjectName("HeaderButton")
        self._menu_button.setText("⋯")
        self._menu_button.setToolTip("更多")
        self._menu_button.setFixedHeight(30)
        self._menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._menu_button.setMenu(self._build_menu())
        row.addWidget(self._menu_button, 0, Qt.AlignmentFlag.AlignVCenter)
        return header

    @staticmethod
    def _separator(parent: QWidget) -> QFrame:
        line = QFrame(parent)
        line.setObjectName("HeaderSep")
        line.setFixedHeight(24)
        return line

    def _nav_button(self, text: str, tip: str, slot, parent: QWidget) -> QToolButton:
        button = QToolButton(parent)
        button.setObjectName("NavButton")
        button.setText(text)
        button.setToolTip(tip)
        button.setFixedSize(30, 30)
        button.clicked.connect(slot)
        return button

    def _header_button(self, text: str, tip: str, parent: QWidget) -> QToolButton:
        button = QToolButton(parent)
        button.setObjectName("HeaderButton")
        button.setText(text)
        button.setToolTip(tip)
        button.setFixedHeight(30)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    def _build_statusbar(self) -> None:
        bar = QStatusBar(self)
        bar.setObjectName("ShellStatus")
        bar.setSizeGripEnabled(False)
        self.setStatusBar(bar)

        self._status_label = QLabel("正在启动本地服务…", bar)
        self._status_label.setObjectName("ShellStatusLabel")
        bar.addWidget(self._status_label, 1)

        self._backend_label = QLabel("", bar)
        self._backend_label.setObjectName("BackendLabel")
        self._backend_label.setToolTip(self._base_url)
        bar.addPermanentWidget(self._backend_label)

        self._zoom_label = QLabel("缩放 100%", bar)
        self._zoom_label.setToolTip("Ctrl+滚轮 / Ctrl+= / Ctrl+- 也可缩放")
        bar.addPermanentWidget(self._zoom_label)

        self._set_backend_label()

    def _set_backend_label(self) -> None:
        label = ROLE_LABELS.get(self._mode, self._mode)
        self._backend_label.setText(f"{label} · {self._base_url}")
        self._backend_label.setToolTip(self._base_url)

    def _build_actions(self) -> None:
        if hasattr(self, "_reload_action"):
            return
        self._reload_action = QAction("刷新页面", self)
        self._reload_action.setShortcuts(
            [QKeySequence("F5"), QKeySequence("Ctrl+R")]
        )
        self._reload_action.triggered.connect(self.reload_page)

        self._back_action = QAction("后退", self)
        self._back_action.setShortcut(QKeySequence("Alt+Left"))
        self._back_action.triggered.connect(self.go_back)

        self._forward_action = QAction("前进", self)
        self._forward_action.setShortcut(QKeySequence("Alt+Right"))
        self._forward_action.triggered.connect(self.go_forward)

        self._browser_action = QAction("在浏览器中打开", self)
        self._browser_action.setShortcut(QKeySequence("Ctrl+Shift+O"))
        self._browser_action.triggered.connect(self.open_in_browser)

        self._copy_action = QAction("复制后端地址", self)
        self._copy_action.triggered.connect(self.copy_backend_url)

        self._zoom_in_action = QAction("放大", self)
        self._zoom_in_action.setShortcuts([QKeySequence("Ctrl+="), QKeySequence("Ctrl++")])
        self._zoom_in_action.triggered.connect(lambda: self.set_zoom(self._zoom + 0.1))

        self._zoom_out_action = QAction("缩小", self)
        self._zoom_out_action.setShortcut(QKeySequence("Ctrl+-"))
        self._zoom_out_action.triggered.connect(lambda: self.set_zoom(self._zoom - 0.1))

        self._zoom_reset_action = QAction("重置缩放", self)
        self._zoom_reset_action.setShortcut(QKeySequence("Ctrl+0"))
        self._zoom_reset_action.triggered.connect(lambda: self.set_zoom(1.0))

        self._devtools_action = QAction("开发者工具", self)
        self._devtools_action.setShortcut(QKeySequence("F12"))
        self._devtools_action.triggered.connect(self.toggle_devtools)

        self._fullscreen_action = QAction("全屏", self)
        self._fullscreen_action.setShortcut(QKeySequence("F11"))
        self._fullscreen_action.setCheckable(True)
        self._fullscreen_action.triggered.connect(self.set_fullscreen)

        self._about_action = QAction("关于 MSP 容器", self)
        self._about_action.triggered.connect(self.show_about)

        self._quit_action = QAction("退出", self)
        self._quit_action.setShortcut(QKeySequence("Ctrl+Q"))
        self._quit_action.triggered.connect(self.close)

        for action in (
            self._reload_action,
            self._back_action,
            self._forward_action,
            self._browser_action,
            self._copy_action,
            self._zoom_in_action,
            self._zoom_out_action,
            self._zoom_reset_action,
            self._devtools_action,
            self._fullscreen_action,
            self._quit_action,
        ):
            self.addAction(action)

        self._escape = QShortcut(QKeySequence("Esc"), self)
        self._escape.setEnabled(False)
        self._escape.activated.connect(lambda: self.set_fullscreen(False))

    def _build_menu(self) -> QMenu:
        menu = QMenu(self)
        self._build_actions()
        menu.addAction(self._reload_action)
        menu.addAction(self._browser_action)
        menu.addAction(self._copy_action)
        menu.addSeparator()
        menu.addAction(self._zoom_in_action)
        menu.addAction(self._zoom_out_action)
        menu.addAction(self._zoom_reset_action)
        menu.addSeparator()
        menu.addAction(self._devtools_action)
        menu.addAction(self._fullscreen_action)
        menu.addSeparator()
        menu.addAction(self._about_action)
        menu.addAction(self._quit_action)
        return menu

    def _connect_page(self) -> None:
        self._page.loadStarted.connect(self._on_load_started)
        self._page.loadProgress.connect(self._on_load_progress)
        self._page.loadFinished.connect(self._on_load_finished)
        self._page.titleChanged.connect(self._on_title_changed)
        self._page.fullScreenRequested.connect(self._on_fullscreen_request)
        self._page.newWindowRequested.connect(self._on_new_window)
        self._page.renderProcessTerminated.connect(self._on_render_terminated)
        self._page.externalRequested.connect(self._open_external)
        self._view.urlChanged.connect(self._sync_nav)

    # ------------------------------------------------------------------
    # 页面加载
    # ------------------------------------------------------------------
    def _load_start_page(self) -> None:
        url = self._base_url
        if self._selftest:
            url += "?debug=1"
        self._view.load(QUrl(url))

    def _on_load_started(self) -> None:
        self._progress.setValue(0)
        self._progress.show()
        self._stack.setCurrentWidget(self._view)
        self._status_label.setText("正在加载页面…")
        self._set_pill("● 加载中", "warn")

    def _on_load_progress(self, value: int) -> None:
        if value < 100:
            self._progress.setValue(value)

    def _on_load_finished(self, ok: bool) -> None:
        self._progress.hide()
        if ok:
            suffix = " · 桌面桥已连接" if self._bridge_ready else ""
            self._status_label.setText("页面已就绪" + suffix)
            self._set_pill("● 已连接", "ok")
            self._view.setFocus()
            # 页面自身的 loadGraph 仍在跑；100ms 后再拉一次，让顶栏尽早显示
            # “N 节点 · M 在线”，而不是只停在“已连接”。
            QTimer.singleShot(100, self._poll_graph)
            if self._auto_devtools:
                QTimer.singleShot(500, self.toggle_devtools)
            if self._selftest and not self._selftest_started:
                self._selftest_started = True
                QTimer.singleShot(2600, self._run_selftest)
            return

        self._set_pill("● 加载失败", "error")
        self._status_label.setText("页面加载失败")
        self._show_error(
            f"无法打开 {self._view.url().toString()}\n"
            "本地后端可能已停止，或端口被占用。可以点“重试”，"
            "也可以从“⋯ → 在浏览器中打开”直接访问。"
        )
        if self._selftest:
            self._finish_selftest(False, {"error": "loadFinished(false)"})

    def _show_error(self, detail: str) -> None:
        self._error_overlay.set_error(detail)
        self._stack.setCurrentWidget(self._error_overlay)

    def _on_title_changed(self, title: str) -> None:
        clean = (title or "").strip()
        if clean and clean != "MSP 节点网":
            self.setWindowTitle(f"{clean} · PyQt6 容器")
        elif clean:
            self.setWindowTitle("MSP 节点网 · PyQt6 容器")

    def _on_render_terminated(
        self, status: QWebEnginePage.RenderProcessTerminationStatus, exit_code: int
    ) -> None:
        self._progress.hide()
        self._set_pill("● 渲染进程退出", "error")
        self._status_label.setText("渲染进程异常退出")
        self._show_error(
            f"Qt WebEngine 渲染进程退出（status={status.name}, code={exit_code}）。\n"
            "可以点“重试”重新加载；若反复出现，请检查显卡/远程桌面环境，"
            "或设置 QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu。"
        )
        if self._selftest:
            self._finish_selftest(False, {"error": "render process terminated"})

    # ------------------------------------------------------------------
    # 导航与窗口
    # ------------------------------------------------------------------
    def go_back(self) -> None:
        self._page.triggerAction(QWebEnginePage.WebAction.Back)

    def go_forward(self) -> None:
        self._page.triggerAction(QWebEnginePage.WebAction.Forward)

    def reload_page(self) -> None:
        self._stack.setCurrentWidget(self._view)
        self._page.triggerAction(QWebEnginePage.WebAction.Reload)

    def _go_home(self) -> None:
        self._stack.setCurrentWidget(self._view)
        self._view.load(QUrl(self._base_url))

    def _sync_nav(self, *_args) -> None:
        self._back_button.setEnabled(self._page.action(QWebEnginePage.WebAction.Back).isEnabled())
        self._forward_button.setEnabled(
            self._page.action(QWebEnginePage.WebAction.Forward).isEnabled()
        )

    def open_in_browser(self) -> None:
        QDesktopServices.openUrl(self._view.url() or QUrl(self._base_url))

    def copy_backend_url(self) -> None:
        QApplication.clipboard().setText(self._base_url)
        self._status_label.setText("后端地址已复制到剪贴板")
        QTimer.singleShot(2200, lambda: self._status_label.setText("页面已就绪"))

    def _open_external(self, url) -> None:
        target = QUrl(url) if not isinstance(url, QUrl) else url
        if target.isValid():
            QDesktopServices.openUrl(target)

    def _on_new_window(self, request: QWebEngineNewWindowRequest) -> None:
        target = request.requestedUrl()
        if target.isValid():
            QDesktopServices.openUrl(target)

    def _on_fullscreen_request(self, request: QWebEngineFullScreenRequest) -> None:
        self.set_fullscreen(request.toggleOn())
        request.accept()

    def set_fullscreen(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._fullscreen:
            self._fullscreen_action.setChecked(enabled)
            return
        if enabled:
            self._pre_fullscreen_state = self.windowState()
            self._pre_fullscreen_geometry = self.saveGeometry()
            self._fullscreen = True
            self._fullscreen_action.setChecked(True)
            self._escape.setEnabled(True)
            self._header_widget().hide()
            self.statusBar().hide()
            self.showFullScreen()
        else:
            self._fullscreen = False
            self._fullscreen_action.setChecked(False)
            self._escape.setEnabled(False)
            self.showNormal()
            if self._pre_fullscreen_geometry is not None:
                self.restoreGeometry(self._pre_fullscreen_geometry)
            if self._pre_fullscreen_state is not None and (
                self._pre_fullscreen_state & Qt.WindowState.WindowMaximized
            ):
                self.setWindowState(self._pre_fullscreen_state)
            self._header_widget().show()
            self.statusBar().show()

    def _header_widget(self) -> QFrame:
        return self._header

    def _set_pill(self, text: str, state: str) -> None:
        self._status_pill.setText(text)
        self._status_pill.setProperty("state", state)
        self._status_pill.style().unpolish(self._status_pill)
        self._status_pill.style().polish(self._status_pill)
        self._status_pill.update()

    def _on_bridge_ready(self) -> None:
        self._bridge_ready = True
        if self._verbose:
            print("[window] QWebChannel 桥已连接", flush=True)
        self._status_label.setText("页面已就绪 · 桌面桥已连接")

    def _on_bridge_log(self, message: str) -> None:
        if self._verbose:
            print(f"[web] {message}", flush=True)

    # ------------------------------------------------------------------
    # 数据轮询、缩放、开发者工具
    # ------------------------------------------------------------------
    def _poll_graph(self) -> None:
        if not self.isVisible() and not self._selftest:
            return
        if self._poll_inflight:
            # agent 模式一次探活可能要好几秒，别让 5s 轮询叠起来。
            return
        self._poll_inflight = True
        request = QNetworkRequest(QUrl(self._base_url + "api/graph"))
        request.setAttribute(
            QNetworkRequest.Attribute.CacheLoadControlAttribute,
            QNetworkRequest.CacheLoadControl.AlwaysNetwork,
        )
        request.setRawHeader(b"Cache-Control", b"no-store")
        request.setTransferTimeout(10000)
        reply = self._net_get(request)
        reply.finished.connect(lambda: self._on_graph_reply(reply))

    def _net_get(self, request: QNetworkRequest) -> QNetworkReply:
        if not hasattr(self, "_network"):
            self._network = QNetworkAccessManager(self)
        return self._network.get(request)

    def _on_graph_reply(self, reply: QNetworkReply) -> None:
        self._poll_inflight = False
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                self._set_pill("● 数据不可达", "error")
                self._status_label.setText(f"接口请求失败：{reply.errorString()}")
                return
            raw = bytes(reply.readAll()).decode("utf-8", "replace")
            data = json.loads(raw)
            nodes = data.get("nodes") or []
            edges = data.get("edges") or []
            online = sum(1 for node in nodes if node.get("status") == "online")
            self._last_graph = data
            label = f"● {len(nodes)} 节点 · {online} 在线"
            self._set_pill(label, "ok" if nodes else "warn")
            generated = data.get("generated_at") or "—"
            self._status_pill.setToolTip(
                f"{len(nodes)} 个节点 / {len(edges)} 条边 · 在线 {online}\n"
                f"生成时间：{generated}\n数据源：{data.get('source') or '—'}"
            )
            if not self._status_label.text().startswith("页面已就绪"):
                self._status_label.setText("页面已就绪")
        except (ValueError, KeyError, TypeError) as exc:
            self._set_pill("● 数据格式错误", "error")
            self._status_label.setText(f"解析接口数据失败：{exc}")
        finally:
            reply.deleteLater()

    def set_zoom(self, value: float) -> None:
        value = max(0.5, min(2.0, round(float(value), 2)))
        self._zoom = value
        self._view.setZoomFactor(value)
        self._zoom_label.setText(f"缩放 {round(value * 100)}%")
        if hasattr(self, "_settings"):
            self._settings.setValue("view/zoom", value)

    def _restore_zoom(self) -> None:
        try:
            value = float(self._settings.value("view/zoom", 1.0))
        except (TypeError, ValueError):
            value = 1.0
        self._zoom = 1.0
        self.set_zoom(value)

    def toggle_devtools(self) -> None:
        if self._devtools_window is None:
            window = QMainWindow(self)
            window.setWindowTitle("MSP 容器 · 开发者工具")
            window.resize(1100, 760)
            view = QWebEngineView(window)
            page = QWebEnginePage(self._profile, view)
            view.setPage(page)
            window.setCentralWidget(view)
            self._page.setDevToolsPage(page)
            self._devtools_window = window
            self._devtools_page = page
            self._devtools_view = view
        if self._devtools_window.isVisible():
            self._devtools_window.hide()
            return
        self._devtools_window.show()
        self._devtools_window.raise_()
        self._devtools_window.activateWindow()
        QTimer.singleShot(
            400, lambda: self._page.triggerAction(QWebEnginePage.WebAction.InspectElement)
        )

    def show_about(self) -> None:
        info = self._bridge.appInfo()
        backend = "外部地址" if self._backend is None else f"{self._mode}（进程内）"
        text = (
            f"<b>MSP 节点网 · PyQt6 桌面容器</b> v{__version__}<br><br>"
            f"Python {info['python']} · PyQt {info['pyqt']} · Qt {info['qt']}<br>"
            f"后端：{backend}<br>"
            f"地址：{self._base_url}<br>"
            f"HTML：{self._html_dir}<br><br>"
            "页面来自仓库的 HTML/ 实现，桌面层只负责容器与系统集成。"
        )
        QMessageBox.about(self, "关于 MSP 容器", text)

    # ------------------------------------------------------------------
    # 窗口状态与自检
    # ------------------------------------------------------------------
    def _restore_window(self) -> None:
        geometry = self._settings.value("window/geometry")
        state = self._settings.value("window/state")
        if geometry:
            self.restoreGeometry(geometry)
        else:
            self._default_geometry()
        if state and not self._kiosk:
            self.restoreState(state)
        if not self._geometry_visible():
            self._default_geometry()

    def _default_geometry(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            self.resize(1280, 820)
            return
        available = screen.availableGeometry()
        width = min(1280, max(960, available.width() - 100))
        height = min(820, max(620, available.height() - 100))
        self.resize(width, height)
        self.move(available.center() - self.rect().center())

    def _geometry_visible(self) -> bool:
        if not self.size().isValid() or self.size().width() < 400:
            return False
        center = self.frameGeometry().center()
        return any(
            screen.availableGeometry().contains(center)
            for screen in QGuiApplication.screens()
        )

    def _save_window(self) -> None:
        if self._fullscreen and self._pre_fullscreen_geometry is not None:
            self._settings.setValue("window/geometry", self._pre_fullscreen_geometry)
            if self._pre_fullscreen_state is not None:
                self._settings.setValue("window/state", self._pre_fullscreen_state)
        else:
            self._settings.setValue("window/geometry", self.saveGeometry())
            self._settings.setValue("window/state", self.saveState())
        self._settings.setValue("view/zoom", getattr(self, "_zoom", 1.0))

    def show_shell(self) -> None:
        self.show()
        if self._kiosk:
            QTimer.singleShot(0, lambda: self.set_fullscreen(True))

    def _run_selftest(self) -> None:
        if self._selftest_done:
            return
        self._selftest_attempts += 1
        script = r"""
        (() => {
          const root = document.documentElement;
          const canvas = document.getElementById('graph');
          const state = window.__msp && window.__msp.state;
          const info = window.mspShellInfo || null;
          return {
            title: document.title,
            readyState: document.readyState,
            qtShell: root.classList.contains('msp-qt-shell'),
            bridge: !!window.mspShell,
            bridgeInfo: info,
            canvas: !!canvas,
            canvasWidth: canvas ? canvas.width : 0,
            canvasHeight: canvas ? canvas.height : 0,
            nodes: state ? state.nodes.length : -1,
            edges: state ? state.edges.length : -1,
            view: state ? state.viewMode : '',
            status: (document.getElementById('statusText') || {}).textContent || '',
          };
        })()
        """
        self._page.runJavaScript(script, 0, self._on_selftest_result)

    def _on_selftest_result(self, result) -> None:
        if self._selftest_done:
            return
        data = dict(result) if isinstance(result, dict) else {}
        problems: list[str] = []
        if not data.get("qtShell"):
            problems.append("msp-qt-shell 标记缺失")
        if not data.get("bridge"):
            problems.append("QWebChannel 桥未连接")
        if not data.get("canvas") or int(data.get("canvasWidth") or 0) <= 1:
            problems.append("canvas 未初始化")
        nodes = int(data.get("nodes") or -1)
        if nodes <= 0:
            problems.append(f"节点数量异常：{nodes}")
        if "连接失败" in str(data.get("status") or ""):
            problems.append("页面显示接口连接失败")

        # agent 模式一次探活要好几秒，页面可能还没拿到第一份图；再等等。
        if nodes <= 0 and self._selftest_attempts < 24:
            QTimer.singleShot(500, self._run_selftest)
            return

        screenshot_ok = None
        if self._screenshot is not None:
            try:
                self._screenshot.parent.mkdir(parents=True, exist_ok=True)
                screenshot_ok = bool(self.grab().save(str(self._screenshot)))
            except OSError as exc:
                screenshot_ok = False
                data["screenshotError"] = str(exc)
        if self._screenshot is not None:
            data["screenshot"] = str(self._screenshot)
            data["screenshotOk"] = screenshot_ok
            if not screenshot_ok:
                problems.append("截图保存失败")

        data["problems"] = problems
        self._finish_selftest(not problems, data)

    def _finish_selftest(self, ok: bool, data: dict) -> None:
        if self._selftest_done:
            return
        self._selftest_done = True
        payload = {"ok": bool(ok), **data, "backend": self._base_url}
        prefix = "SELFTEST_OK" if ok else "SELFTEST_FAIL"
        print(prefix + " " + json.dumps(payload, ensure_ascii=False), flush=True)
        code = 0 if ok else 1
        QTimer.singleShot(120, lambda: QApplication.instance().exit(code))

    def abort_selftest(self, reason: str) -> None:
        """外部超时 / 启动失败时收尾，保证自动化能拿到退出码。"""
        self._finish_selftest(
            False,
            {
                "error": reason,
                "lastGraphNodes": len(self._last_graph.get("nodes") or []),
            },
        )

    def closeEvent(self, event) -> None:
        with contextlib.suppress(Exception):
            self._save_window()
        if hasattr(self, "_poll_timer"):
            self._poll_timer.stop()
        if self._devtools_window is not None:
            self._devtools_window.close()
        if self._backend is not None:
            self._backend.stop()
        super().closeEvent(event)
