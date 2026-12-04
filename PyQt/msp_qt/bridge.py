"""Python ↔ JavaScript 的 QWebChannel 桥。

网页侧通过 ``window.mspShell`` 使用这些槽函数；即使网页完全不调用，桥本身
也不会影响原有 HTML。它主要提供三件事：

- 让页面知道自己运行在桌面容器里（``msp-shell-ready`` 事件）；
- 把外部链接交给系统浏览器，而不是在容器里“跳出”界面；
- 给页面一个可控的全屏 / 刷新 / 应用信息入口。
"""
from __future__ import annotations

import platform
import sys
from typing import Any

from PyQt6.QtCore import (
    PYQT_VERSION_STR,
    QT_VERSION_STR,
    QObject,
    QUrl,
    pyqtSignal,
    pyqtSlot,
)

from . import __version__


class ShellBridge(QObject):
    """注册名为 ``shell`` 的 QWebChannel 对象。"""

    ready = pyqtSignal()
    externalRequested = pyqtSignal(str)
    fullscreenRequested = pyqtSignal(bool)
    reloadRequested = pyqtSignal()
    logMessage = pyqtSignal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._backend_mode = ""
        self._backend_url = ""
        self._verbose = False

    def configure(self, *, backend_mode: str, backend_url: str, verbose: bool = False) -> None:
        self._backend_mode = backend_mode
        self._backend_url = backend_url
        self._verbose = verbose

    # -- 供页面调用 ----------------------------------------------------
    @pyqtSlot(result="QVariantMap")
    def appInfo(self) -> dict[str, Any]:
        return {
            "name": "MSP Graph Desktop",
            "version": __version__,
            "qt": QT_VERSION_STR,
            "pyqt": PYQT_VERSION_STR,
            "python": platform.python_version(),
            "platform": sys.platform,
            "backendMode": self._backend_mode,
            "backendUrl": self._backend_url,
        }

    @pyqtSlot(str)
    def openExternal(self, url: str) -> None:
        target = QUrl(url.strip())
        if target.isValid() and target.scheme().lower() in {"http", "https", "mailto"}:
            self.externalRequested.emit(target.toString())

    @pyqtSlot(bool)
    def setFullscreen(self, enabled: bool) -> None:
        self.fullscreenRequested.emit(bool(enabled))

    @pyqtSlot()
    def reload(self) -> None:
        self.reloadRequested.emit()

    @pyqtSlot()
    def shellReady(self) -> None:
        self.ready.emit()

    @pyqtSlot(str)
    def log(self, message: str) -> None:
        text = str(message)[:2000]
        if text:
            self.logMessage.emit(text)
