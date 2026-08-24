"""共享资产总线（meta.assets）· 多 Agent 外壳 P0。

各 Agent 只读 assets 里自己需要的上游产物、只写自己的键，天然解耦：
    assets = {
        "character": {host_name, file, url, brief, saved_at},
        "voice":     {en, es, voice_id, script},
        "plate":     {foreground, background, product_ids},
        "video":     {silent, final, duration},
    }
本模块只做「读/写 + 依赖检查」，不触碰角色设计主链路的任何既有键。
"""
from typing import Any, Dict, List

from . import config as C


def ensure(session: dict) -> Dict[str, Any]:
    """保证 meta.assets 存在并返回之。"""
    meta = session.setdefault("meta", {})
    return meta.setdefault("assets", {})


def get(session: dict, key: str) -> Any:
    return (session.get("meta", {}).get("assets") or {}).get(key)


def put(session: dict, key: str, value: Any) -> None:
    ensure(session)[key] = value


def has(session: dict, key: str) -> bool:
    return bool(get(session, key))


def missing_deps(session: dict, agent_key: str) -> List[str]:
    """返回某 Agent 尚缺的软依赖资产键（按注册表 depends）。"""
    spec = C.AGENT_REGISTRY.get(agent_key, {})
    return [dep for dep in spec.get("depends", []) if not has(session, dep)]


def write_character_from_save(session: dict, host: str, fname: str, url: str, brief: dict) -> None:
    """角色设计 Save 时顺带把角色写进总线（供声音/贴片/视频等下游读取）。"""
    put(
        session,
        "character",
        {
            "host_name": host,
            "file": fname,
            "url": url,
            "brief": brief or {},
            "saved_at": session.get("meta", {}).get("saved_avatars", [{}])[-1].get("saved_at", ""),
        },
    )
