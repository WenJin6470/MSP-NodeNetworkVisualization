"""路径解析。

桌面容器默认直接使用仓库里的 ``HTML/``，不复制前端资源；这样 HTML 目录
仍是唯一事实来源。也可以用 ``--html-dir`` 或 ``MSP_HTML_DIR`` 指向别处的
一份 HTML 部署（例如 D 盘上的运行目录）。
"""
from __future__ import annotations

import os
from pathlib import Path

#: ``PyQt/`` 目录
APP_DIR = Path(__file__).resolve().parent.parent

#: 仓库根目录（``PyQt/`` 的上一级）
REPO_ROOT = APP_DIR.parent


def resolve_html_dir(explicit: str | os.PathLike[str] | None = None) -> Path:
    """找到可直接提供前端页面的 HTML 根目录。

    判定标准是 ``web/index.html`` 与 ``server.py`` 同时存在，避免误把
    ``HTML/web`` 当成根目录。
    """
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    env_value = os.environ.get("MSP_HTML_DIR")
    if env_value:
        candidates.append(Path(env_value).expanduser())
    candidates.append(REPO_ROOT / "HTML")
    # 兼容把 HTML 资源放到桌面容器内部一起分发的场景
    candidates.append(APP_DIR / "HTML")
    candidates.append(APP_DIR / "web_bundle")

    seen: set[Path] = set()
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        if (resolved / "web" / "index.html").is_file() and (
            resolved / "server.py"
        ).is_file():
            return resolved

    searched = "\n".join(f"  - {path}" for path in seen) or "  （无）"
    raise FileNotFoundError(
        "找不到 HTML 目录（需要同时包含 web/index.html 与 server.py）。\n"
        f"已尝试：\n{searched}\n"
        "请用 --html-dir 指定，或设置环境变量 MSP_HTML_DIR。"
    )


def web_dir(html_dir: Path) -> Path:
    return html_dir / "web"
