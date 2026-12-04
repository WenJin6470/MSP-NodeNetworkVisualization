"""Qt 侧外观：与 HTML 前端同一套冷 Blue-gray 配色。"""
from __future__ import annotations

from PyQt6.QtGui import QColor, QFont, QPalette
from PyQt6.QtWidgets import QApplication

INK = "#1c2f45"
INK_DEEP = "#132438"
BLUE = "#8fb8e8"
BLUE_DARK = "#4a78b8"
BLUE_DEEP = "#2f5c92"
BG = "#f2f6fb"
SURFACE = "#ffffff"
MUTED = "#6b7f95"
LINE = "#dbe5f1"
GREEN = "#2f9e6b"
RED = "#d9534f"

APP_QSS = f"""
QWidget {{
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC",
                 "Noto Sans CJK SC", "Segoe UI", sans-serif;
    font-size: 12px;
    color: {INK};
}}
QMainWindow, QWidget#Root {{
    background: {BG};
}}
QFrame#ShellHeader {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                stop:0 {INK_DEEP}, stop:0.55 {INK}, stop:1 #274867);
    border-bottom: 1px solid #0d1b2a;
}}
QLabel#BrandMark {{
    background: {BLUE};
    color: {INK_DEEP};
    border-radius: 9px;
    font-size: 17px;
    font-weight: 800;
    qproperty-alignment: AlignCenter;
}}
QLabel#BrandTitle {{
    color: #f3f8fe;
    font-size: 15px;
    font-weight: 700;
}}
QLabel#BrandSubtitle {{
    color: #93aac2;
    font-size: 10px;
}}
QLabel#RolePill {{
    color: #d6e6f8;
    background: rgba(143, 184, 232, 0.16);
    border: 1px solid rgba(143, 184, 232, 0.38);
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 10px;
    font-weight: 600;
}}
QFrame#HeaderSep {{
    background: rgba(255, 255, 255, 0.14);
    min-width: 1px;
    max-width: 1px;
}}
QToolButton#HeaderButton {{
    color: #dbe8f7;
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px 9px;
    font-size: 12px;
}}
QToolButton#HeaderButton:hover {{
    background: rgba(255, 255, 255, 0.10);
    border-color: rgba(255, 255, 255, 0.13);
}}
QToolButton#HeaderButton:pressed {{
    background: rgba(255, 255, 255, 0.17);
}}
QToolButton#HeaderButton:disabled {{
    color: rgba(219, 232, 247, 0.35);
}}
QToolButton#NavButton {{
    color: #dbe8f7;
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 0;
    font-size: 16px;
    font-weight: 600;
}}
QToolButton#NavButton:hover {{
    background: rgba(255, 255, 255, 0.10);
}}
QToolButton#NavButton:disabled {{
    color: rgba(219, 232, 247, 0.30);
}}
QLabel#StatusPill {{
    color: #dce9f7;
    background: rgba(255, 255, 255, 0.07);
    border: 1px solid rgba(255, 255, 255, 0.13);
    border-radius: 10px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel#StatusPill[state="ok"] {{
    color: #d8f5e7;
    background: rgba(47, 158, 107, 0.20);
    border-color: rgba(113, 221, 176, 0.42);
}}
QLabel#StatusPill[state="warn"] {{
    color: #ffedc7;
    background: rgba(214, 158, 46, 0.20);
    border-color: rgba(240, 196, 110, 0.46);
}}
QLabel#StatusPill[state="error"] {{
    color: #ffd9d7;
    background: rgba(217, 83, 79, 0.22);
    border-color: rgba(240, 142, 138, 0.50);
}}
QProgressBar#LoadProgress {{
    background: #e4edf7;
    border: none;
    max-height: 3px;
    min-height: 3px;
}}
QProgressBar#LoadProgress::chunk {{
    background: {BLUE_DARK};
    border-radius: 1px;
}}
QStatusBar {{
    background: #e9f0f9;
    color: {MUTED};
    border-top: 1px solid {LINE};
    font-size: 11px;
    padding: 2px 10px;
}}
QStatusBar::item {{
    border: none;
}}
QStatusBar QLabel {{
    color: {MUTED};
    font-size: 11px;
    padding: 3px 8px;
}}
QLabel#BackendLabel {{
    color: {BLUE_DEEP};
}}
QWidget#ErrorOverlay {{
    background: {BG};
}}
QLabel#ErrorGlyph {{
    background: #fde9e8;
    color: {RED};
    border: 1px solid #f2c2c0;
    border-radius: 32px;
    font-size: 30px;
    font-weight: 800;
    qproperty-alignment: AlignCenter;
}}
QLabel#ErrorTitle {{
    color: {INK};
    font-size: 20px;
    font-weight: 700;
}}
QLabel#ErrorDetail {{
    color: {MUTED};
    font-size: 12px;
}}
QPushButton#PrimaryButton {{
    background: {BLUE_DEEP};
    color: #ffffff;
    border: 1px solid {BLUE_DEEP};
    border-radius: 8px;
    padding: 8px 22px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#PrimaryButton:hover {{
    background: #3a6ca8;
}}
QPushButton#PrimaryButton:pressed {{
    background: #244d7d;
}}
QPushButton#GhostButton {{
    background: transparent;
    color: {BLUE_DEEP};
    border: 1px solid #c7d8ea;
    border-radius: 8px;
    padding: 8px 18px;
    font-size: 12px;
}}
QPushButton#GhostButton:hover {{
    background: #eaf2fb;
}}
QMenu {{
    background: {SURFACE};
    border: 1px solid {LINE};
    border-radius: 8px;
    padding: 6px;
}}
QMenu::item {{
    padding: 7px 26px 7px 22px;
    border-radius: 5px;
    color: {INK};
}}
QMenu::item:selected {{
    background: #e8f1fb;
    color: {BLUE_DEEP};
}}
QMenu::item:disabled {{
    color: #a9b7c6;
}}
QMenu::separator {{
    height: 1px;
    background: {LINE};
    margin: 5px 8px;
}}
QToolTip {{
    background: {INK};
    color: #eef5fd;
    border: 1px solid #35506b;
    padding: 4px 7px;
    font-size: 11px;
}}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")

    font = QFont("Microsoft YaHei UI", 9)
    if not font.exactMatch():
        font = QFont("Microsoft YaHei", 9)
    app.setFont(font)

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(BG))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(INK))
    palette.setColor(QPalette.ColorRole.Base, QColor(SURFACE))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#f7fafd"))
    palette.setColor(QPalette.ColorRole.Text, QColor(INK))
    palette.setColor(QPalette.ColorRole.Button, QColor(SURFACE))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(INK))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(BLUE_DARK))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    app.setPalette(palette)
    app.setStyleSheet(APP_QSS)
