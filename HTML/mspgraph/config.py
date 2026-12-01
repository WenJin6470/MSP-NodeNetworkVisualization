"""配置加载与校验：agent.json / hub.json。

设计要点：
- 路径（sources.path、overlay、token_file）相对于配置文件所在目录解析；
- 一切都有默认值，只有 site / device / sources 是必填；
- 不认识的字段不报错（前向兼容），但类型不对会报 ConfigError。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

DEFAULT_AGENT_LISTEN = ("127.0.0.1", 8091)
DEFAULT_HUB_LISTEN = ("0.0.0.0", 8090)
DEFAULT_STALE_AFTER = 60.0
DEFAULT_REMOVE_AFTER = 600.0
DEFAULT_OFFLINE_AFTER = 30.0
DEFAULT_INTERVAL = 10.0


class ConfigError(ValueError):
    """配置缺失或不合法。"""


@dataclass(frozen=True)
class SourceConfig:
    name: str
    type: str  # dir | peers | cmd
    path: str | None = None
    argv: tuple[str, ...] = ()


@dataclass(frozen=True)
class AgentConfig:
    site: str
    device: str
    sources: tuple[SourceConfig, ...]
    hub_url: str | None = None
    token: str | None = None
    interval: float = DEFAULT_INTERVAL
    listen_host: str = DEFAULT_AGENT_LISTEN[0]
    listen_port: int = DEFAULT_AGENT_LISTEN[1]
    probe_enabled: bool = True
    probe_timeout: float = 0.8
    stale_after: float = DEFAULT_STALE_AFTER
    remove_after: float = DEFAULT_REMOVE_AFTER
    overlay: str | None = None
    edge_clique_max: int = 8
    base_path: str = ""


@dataclass(frozen=True)
class HubConfig:
    site: str
    accept_sites: tuple[str, ...] = ()
    token: str | None = None
    listen_host: str = DEFAULT_HUB_LISTEN[0]
    listen_port: int = DEFAULT_HUB_LISTEN[1]
    offline_after: float = DEFAULT_OFFLINE_AFTER
    forget_after: float = DEFAULT_REMOVE_AFTER
    overlay: str | None = None
    base_path: str = ""


def read_json(path: str | Path) -> dict:
    try:
        raw = Path(path).read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ConfigError(f"读取配置文件失败：{path}：{exc}") from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ConfigError(f"配置文件不是合法 JSON：{path}：{exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"配置文件顶层必须是对象：{path}")
    return data


def _base_dir(path: Path) -> Path:
    return path.resolve().parent


def _resolve(value: str | None, base: Path) -> str | None:
    if not value:
        return None
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = base / candidate
    return str(candidate)


def _listen(raw, default: tuple[str, int]) -> tuple[str, int]:
    if raw is None:
        return default
    if isinstance(raw, str):
        host, _, port = raw.rpartition(":")
        return (host or default[0], int(port))
    if isinstance(raw, dict):
        return (str(raw.get("host") or default[0]), int(raw.get("port") or default[1]))
    raise ConfigError(f"listen 必须是字符串或对象，收到：{type(raw).__name__}")


def _token(raw, base: Path) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        return raw.strip() or None
    if isinstance(raw, dict):
        if raw.get("inline"):
            return str(raw["inline"]).strip() or None
        if raw.get("file"):
            path = Path(_resolve(str(raw["file"]), base) or "")
            try:
                return path.read_text(encoding="utf-8").strip() or None
            except OSError as exc:
                raise ConfigError(f"读取 token 文件失败：{path}：{exc}") from exc
    raise ConfigError("token 必须是字符串，或 {inline} / {file} 对象")


def _sources(raw, base: Path) -> tuple[SourceConfig, ...]:
    if not isinstance(raw, list) or not raw:
        raise ConfigError("sources 必须是非空数组")
    out: list[SourceConfig] = []
    names: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ConfigError(f"sources[{index}] 必须是对象")
        name = str(item.get("name") or "").strip()
        kind = str(item.get("type") or "").strip()
        if not name:
            raise ConfigError(f"sources[{index}].name 不能为空")
        if name in names:
            raise ConfigError(f"sources 名称重复：{name}")
        names.add(name)
        if kind not in {"dir", "peers", "cmd"}:
            raise ConfigError(f"sources[{index}].type 不支持：{kind}")
        if kind == "cmd":
            argv = item.get("argv")
            if not isinstance(argv, list) or not argv:
                raise ConfigError(f"sources[{index}].argv 必须是非空数组")
            out.append(SourceConfig(name=name, type=kind, argv=tuple(str(a) for a in argv)))
            continue
        path = _resolve(str(item.get("path") or ""), base)
        if not path:
            raise ConfigError(f"sources[{index}].path 不能为空")
        out.append(SourceConfig(name=name, type=kind, path=path))
    return tuple(out)


def load_agent_config(path: str | Path) -> AgentConfig:
    cfg_path = Path(path)
    raw = read_json(cfg_path)
    base = _base_dir(cfg_path)
    site = str(raw.get("site") or "").strip()
    device = str(raw.get("device") or "").strip()
    if not site:
        raise ConfigError("agent 配置缺少 site")
    if not device:
        raise ConfigError("agent 配置缺少 device")
    if any(ch in device for ch in ": /\\"):
        raise ConfigError(f"device 不能包含冒号或路径分隔符：{device}")
    host, port = _listen(raw.get("listen"), DEFAULT_AGENT_LISTEN)
    probe = raw.get("probe") or {}
    return AgentConfig(
        site=site,
        device=device,
        sources=_sources(raw.get("sources"), base),
        hub_url=(str(raw.get("hub_url")).strip() or None) if raw.get("hub_url") else None,
        token=_token(raw.get("token"), base),
        interval=float(raw.get("interval") or DEFAULT_INTERVAL),
        listen_host=host,
        listen_port=port,
        probe_enabled=bool(probe.get("enabled", True)),
        probe_timeout=float(probe.get("timeout", 0.8)),
        stale_after=float(raw.get("stale_after") or DEFAULT_STALE_AFTER),
        remove_after=float(raw.get("remove_after") or DEFAULT_REMOVE_AFTER),
        overlay=_resolve(raw.get("overlay"), base),
        edge_clique_max=int(raw.get("edge_clique_max") or 8),
        base_path=str(raw.get("base_path") or "").strip("/"),
    )


def load_hub_config(path: str | Path) -> HubConfig:
    cfg_path = Path(path)
    raw = read_json(cfg_path)
    base = _base_dir(cfg_path)
    site = str(raw.get("site") or "").strip()
    if not site:
        raise ConfigError("hub 配置缺少 site")
    host, port = _listen(raw.get("listen"), DEFAULT_HUB_LISTEN)
    accept = raw.get("accept") or {}
    sites = accept.get("sites") if isinstance(accept, dict) else None
    return HubConfig(
        site=site,
        accept_sites=tuple(str(s) for s in (sites or [site])),
        token=_token(raw.get("token"), base),
        listen_host=host,
        listen_port=port,
        offline_after=float(raw.get("offline_after") or DEFAULT_OFFLINE_AFTER),
        forget_after=float(raw.get("forget_after") or DEFAULT_REMOVE_AFTER),
        overlay=_resolve(raw.get("overlay"), base),
        base_path=str(raw.get("base_path") or "").strip("/"),
    )
