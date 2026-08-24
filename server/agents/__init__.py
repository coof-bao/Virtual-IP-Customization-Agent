"""下游 Agent 外壳 · P1。

设计原则（外壳编排 / 适配器模式，全部为「加法」）：
- 召唤动作 `agent:*` 由 orchestrator 统一拦截并记录用户气泡后分发；
- 已落地能力（voice）走 orchestrator 的真实异步 worker；
- 未落地能力（plate/video）与「缺角色时的 voice」→ summon_stub()：只追加一条
  「建设中 + 软依赖提示」消息，不改画布、不改主链路状态，绝不污染角色设计流程。
"""
from datetime import datetime, timezone

from .. import asset_bus
from .. import config as C


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def summon_stub(session: dict, key: str) -> None:
    """建设中占位 + 软依赖提示（不记录用户气泡，由上层记录）。"""
    spec = C.AGENT_REGISTRY.get(key)
    if not spec:
        return
    disp = spec["display"]
    icon = spec.get("icon", "")

    missing = asset_bus.missing_deps(session, key)
    bullets = [f"{icon} 我是 {C.HOST_DISPLAY_NAME}，正帮你把「{disp}」接上线～"]
    if missing:
        for dep in missing:
            hint = C.AGENT_DEP_HINTS.get(dep)
            if hint:
                bullets.append(hint)
        footer = "补齐上游后再点我即可开工"
    else:
        bullets.append("上游都齐了，等我把这道工序装好就能直接开做。")
        footer = "P1 逐步落地 · 敬请期待"
    bullets.append("先把 ⚡ 角色设计 做扎实，其余随时点下方药丸叫我接力。")

    session["messages"].append(
        {
            "role": "agent",
            "at": _now(),
            "kind": "structured",
            "speaker": C.HOST_DISPLAY_NAME,
            "title": f"{icon} {disp} · 建设中",
            "bullets": bullets,
            "footer": footer,
        }
    )
