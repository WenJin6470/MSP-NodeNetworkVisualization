#!/usr/bin/env python3
"""MSP 节点网 · PyQt6 桌面容器入口。

常用：

    python main.py
    python main.py --mode agent --config ..\\HTML\\config\\agent.local.json
    python main.py --mode hub   --config ..\\HTML\\config\\hub.local.json
    python main.py --url http://127.0.0.1:8090/
    python main.py --self-test --screenshot ..\\tmp\\pyqt-shell.png

完整参数见 ``python main.py --help`` 或 README.md。

如果 IDE / 命令行用了别的 Python（例如 ``D:\\p\\python.exe``），只要本目录
存在 ``.venv``，入口会自动切到 ``.venv`` 重新执行，避免
``ModuleNotFoundError: No module named 'PyQt6'``。
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path


def _venv_python() -> Path | None:
    here = Path(__file__).resolve().parent
    candidates = (
        here / ".venv" / "Scripts" / "python.exe",  # Windows
        here / ".venv" / "bin" / "python",           # macOS / Linux
    )
    return next((path for path in candidates if path.is_file()), None)


def _bootstrap_venv() -> None:
    """当前解释器没有 PyQt6 时，优先用本目录的 .venv 重新执行。"""
    if importlib.util.find_spec("PyQt6") is not None:
        return
    if os.environ.get("MSP_QT_VENV_REEXEC") == "1":
        return

    venv_python = _venv_python()
    if venv_python is None:
        print(
            f"[msp-qt] 当前解释器没有 PyQt6：{sys.executable}\n"
            "         本目录也没有 .venv。请先执行：\n"
            f"           {sys.executable} -m pip install -r requirements.txt\n"
            "         或双击 setup-venv.bat 创建虚拟环境。",
            flush=True,
        )
        raise SystemExit(2)

    if Path(sys.executable).resolve() == venv_python.resolve():
        return

    print(f"[msp-qt] 当前解释器缺少 PyQt6，切换到虚拟环境：{venv_python}", flush=True)
    env = dict(os.environ)
    env["MSP_QT_VENV_REEXEC"] = "1"
    raise SystemExit(
        subprocess.call(
            [str(venv_python), str(Path(__file__).resolve()), *sys.argv[1:]],
            env=env,
        )
    )


_bootstrap_venv()

from msp_qt.app import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
