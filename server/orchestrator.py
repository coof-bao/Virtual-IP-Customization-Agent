import json
import threading
import time
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import (
    agents,
    asset_bus,
    cases,
    catalog_service,
    config as C,
    copy_bank,
    image_worker,
    llm_gpt55,
    manifest,
    plate_service,
    style_library_service,
    upload_service,
    video_service,
    vision_service,
    voice_service,
)

SESSIONS: Dict[str, Dict[str, Any]] = {}
LOCK = threading.Lock()

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _save(session: dict) -> None:
    sid = session["session_id"]
    path = C.SESSIONS_DIR / f"{sid}.json"
    path.write_text(json.dumps(session, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest.sync_from_session(session)


def _msg(session: dict, role: str, payload: dict) -> None:
    session["messages"].append({"role": role, "at": _now(), **payload})


def _agent_struct(session: dict, data: dict) -> None:
    _msg(session, "agent", {"kind": "structured", **data})


def _coach_prompt(stage: str, ctx: dict) -> str:
    return f"""阶段：{stage}
上下文 JSON：
{json.dumps(ctx, ensure_ascii=False, indent=2)}

请输出 JSON：
{{
  "title": "阶段标题",
  "bullets": ["{C.USER_ADDRESS}，…", "…"],
  "footer": "可选"
}}
要求：对用户只出现「{C.AGENT_DISPLAY_NAME}」「角色设计团队」「{C.PAINTER_DISPLAY_NAME}」，不出现 GPT5.5、gpt-image-2。
禁止对外出现：双IP、双 IP、吉福特熊、Joyprotyn、内部案例名。
重要：请严格依据上下文 JSON 描述当前动作，不要臆造。商家只选【1 个】视觉风格，绝不能说成「选 2 个 / 融合 / 二选一 / 角色选项 A/B」；只有上下文明确给出两个不同角色（如从商品构思阶段）时，才可用「两个角色选项，供您选择」。"""


def _enrich_coach(sid: str, mid: str, stage: str, ctx: dict, extra_system: str) -> None:
    """后台把兜底 coaching 文案替换为 gpt-5.5 润色版（按 mid 定位消息）。失败则保留兜底。"""
    try:
        sys = llm_gpt55.SYSTEM + (f"\n{extra_system}" if extra_system else "")
        raw = llm_gpt55.chat(
            [{"role": "system", "content": sys}, {"role": "user", "content": _coach_prompt(stage, ctx)}],
            json_mode=True,
            max_tokens=1200,
        )
        data = json.loads(raw)
        if not isinstance(data, dict) or not data.get("bullets"):
            return
    except Exception:  # noqa: BLE001
        return
    s = get_session(sid)
    if not s:
        return
    for m in s.get("messages", []):
        if m.get("mid") == mid and m.get("kind") == "structured":
            m["title"] = data.get("title", m.get("title"))
            m["bullets"] = data.get("bullets", m.get("bullets"))
            if data.get("footer") is not None:
                m["footer"] = data["footer"]
            break
    _update(s)


def _agent_from_gpt(session: dict, stage: str, ctx: dict, extra_system: str = "") -> None:
    # 异步 coaching（默认）：先秒出兜底文案渲染画布，gpt-5.5 润色在后台完成后按 mid 替换，
    # 去掉「点击到出图前空等 ~55s」的串行 LLM 等待。COACH_ASYNC=False 时回退同步。
    if getattr(C, "COACH_ASYNC", False):
        fallback = _fallback_stage_copy(stage, ctx)
        mid = uuid.uuid4().hex
        _msg(session, "agent", {"kind": "structured", "mid": mid, **fallback})
        sid = session.get("session_id")
        if sid:
            threading.Thread(
                target=_enrich_coach, args=(sid, mid, stage, ctx, extra_system), daemon=True
            ).start()
        return
    try:
        sys = llm_gpt55.SYSTEM + (f"\n{extra_system}" if extra_system else "")
        raw = llm_gpt55.chat(
            [{"role": "system", "content": sys}, {"role": "user", "content": _coach_prompt(stage, ctx)}],
            json_mode=True,
            max_tokens=1200,
        )
        data = json.loads(raw)
    except Exception:
        data = _fallback_stage_copy(stage, ctx)
    _agent_struct(session, data)


# GPT5.5 不可用时的分阶段兜底话术（亲切、可爱、不含内部术语 brief/双IP 等）
def _fallback_stage_copy(stage: str, ctx: dict) -> dict:
    host = ctx.get("host") or ctx.get("saved") or ""
    styles = ctx.get("styles") or []
    style_txt = " + ".join(styles) if styles else ""
    table = {
        "商品卖点已梳理": {
            "title": "商品卖点已梳理",
            "bullets": [
                f"{C.USER_ADDRESS}，我已经把您选的商品卖点梳理清楚啦，接下来会围绕它们构思贴合直播带货的角色。",
                "右侧画布会呈现两个角色方案，您挑更喜欢的那个就好。",
            ],
        },
        "角色选项确认": {
            "title": "角色方向已锁定",
            "bullets": [
                f"{C.USER_ADDRESS}，收到您的选择{('：' + host) if host else ''}～接下来我们就以它为主角继续定制。",
                "下一步为它挑 1 个视觉风格。",
            ],
        },
        "角色版定制": {
            "title": "来做角色版定制",
            "bullets": [
                f"{C.USER_ADDRESS}，五视图和细节图是标配、会一起产出；您再从『动作 / 表情 / 场景 / 道具 / 服装』挑 {ctx.get('max_dims', 2)} 个维度、每个点 1 个值就好。",
                "我已给了带货友好的智能默认，觉得合适可直接确认，也可以随时改。",
            ],
        },
        "规划完成": {
            "title": "都齐了，准备开画",
            "bullets": [
                f"{C.USER_ADDRESS}，风格与定制都锁好啦，点下方「确认」绘画师就开工。",
                "昂贵的成图前先请您在画布确认一下，稳稳的。",
            ],
        },
        "人设确认": {
            "title": "人设已就位",
            "bullets": (
                [
                    f"{C.USER_ADDRESS}，形象我已按参考图 1:1 记牢，并智能默认了【{ctx.get('default_style', '')}】这个呈现风格。",
                    "只需选 1 个风格，觉得合适就直接确认，想换可在风格库一键更换。",
                ]
                if ctx.get("case") == "gifford"
                else [
                    f"{C.USER_ADDRESS}，角色的外形与气质要点我已经记好啦，接着帮您选视觉风格。",
                    "成图前会先请您在画布点「确认」。",
                ]
            ),
        },
        "返修确认": {
            "title": "返修点已收到",
            "bullets": [
                f"{C.USER_ADDRESS}，这轮想调整的地方我记下了，绘画师马上按您的方向重新出稿。",
                f"当前还剩 {ctx.get('left', '')} 次修改机会，我们尽量一次调到位。",
            ],
        },
        "第一个角色已 Save": {
            "title": "第一个角色已保存",
            "bullets": [
                f"{C.USER_ADDRESS}，{host or '这个角色'} 已经存进资产库啦～",
                f"接着来做下一个角色{('：' + ctx.get('next', '')) if ctx.get('next') else ''}。",
            ],
        },
    }
    if stage in table:
        return {**table[stage], "footer": ""}
    return {
        "title": stage,
        "bullets": [
            f"{C.USER_ADDRESS}，{stage}已经在推进啦，稍等一下下～",
            f"{C.AGENT_DISPLAY_NAME}会一路陪您到出稿。",
        ],
        "footer": "",
    }


def create_session() -> dict:
    sid = uuid.uuid4().hex[:12]
    session = {
        "session_id": sid,
        "created_at": _now(),
        "case": None,
        "stage": "case_select",
        "messages": [],
        "canvas": {
            "mode": "welcome",
            "images": [],
            "brief": None,
            "current_image": None,
            "progress": 0,
            "painter_status": "",
        },
        "quick_replies": [
            {"id": "case_gifford", "label": "模式1 · 有参考图 · 上传生成", "primary": True},
            {"id": "case_joy", "label": "模式2 · 无参考图 · 从商品构思", "primary": False},
        ],
        "chips": [],
        "meta": {
            "step": "1/8",
            "step_name": "选择模式",
            "revise_left": C.MAX_REVISE,
            "revise_used": 0,
            "selected_style_ids": [],
            "selected_styles": [],
            "selected_ips": [],
            "selected_product_ids": [],
            "current_ip_index": 0,
            "saved_avatars": [],
            "generating": False,
            "analyzing": False,
            "prompt": "",
            "upload_manifest": [],
            "generations": [],
        },
        "pack": None,
    }
    # anya 召唤层：先出一句总起白（介绍能做什么），再落到角色设计。
    # AGENTS_ENABLED=False 时不出现，行为与旧版一致。
    if getattr(C, "AGENTS_ENABLED", False):
        session["meta"]["assets"] = {}
        _msg(
            session,
            "agent",
            {
                "kind": "structured",
                "speaker": C.HOST_DISPLAY_NAME,
                "title": f"我是 {C.HOST_DISPLAY_NAME} · 你的创作召唤员",
                "bullets": [
                    f"{C.USER_ADDRESS_WARM}好呀～我是【{C.HOST_DISPLAY_NAME}】，帮你一站式打造美国跨平台直播电商数字人。",
                    "这里能做：⚡ 角色设计、🎙️ 声音设计、🖼️ 直播贴片、🎬 15s 竖屏样例视频。",
                    "先从【角色设计】开始最顺，其余随时在下方点药丸召唤，我来接力。",
                ],
                "footer": "下面交给角色设计师，先把形象立起来～",
            },
        )
    # 欢迎话术真源：GPT-5.5（2026-07-14 执行版）· 对外用户视角
    _msg(
        session,
        "agent",
        {
            "kind": "structured",
            "title": "欢迎来到 Avatars Studio",
            "bullets": [
                f"{C.USER_ADDRESS_WARM}好呀～我是【{C.AGENT_DISPLAY_NAME}】，专门帮跨平台直播电商打造数字人形象。先帮您选模式，再请【{C.PAINTER_DISPLAY_NAME}】在右侧画布出稿。",
                "有参考图 · 上传生成：上传 3 张参考图，快速生成贴近原图气质的角色方案。",
                "无参考图 · 从商品构思：从商品特点出发构思角色。",
                "帮您设计两个角色选项，供您选择。",
                "可继续调整风格、表情、服装、配色与道具；画布确认后才启动绘稿，返修最多 3 次。",
            ],
            "footer": "请选择一种创作方式，或直接点右侧模式卡。",
        },
    )
    with LOCK:
        SESSIONS[sid] = session
        _save(session)
    return deepcopy(session)


def get_session(sid: str) -> Optional[dict]:
    with LOCK:
        if sid in SESSIONS:
            return deepcopy(SESSIONS[sid])
    path = C.SESSIONS_DIR / f"{sid}.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        with LOCK:
            SESSIONS[sid] = data
        return deepcopy(data)
    return None


def _update(session: dict) -> None:
    with LOCK:
        SESSIONS[session["session_id"]] = session
        _save(session)


def _get_selected_style_ids(session: dict) -> list[str]:
    ids = session["meta"].get("selected_style_ids")
    if ids is None:
        ids = session["meta"].get("selected_styles") or []
    return list(ids)


def _set_selected_style_ids(session: dict, ids: list[str]) -> None:
    session["meta"]["selected_style_ids"] = ids
    session["meta"]["selected_styles"] = ids  # legacy alias


def _style_max(session: dict) -> int:
    """两种模式都只选【1 个】视觉风格（2026-07-14 核心逻辑）。
    保留按场景取值，便于日后差异化配置。"""
    if session.get("case") == "gifford":
        return getattr(C, "GIFFORD_STYLE_MAX_SELECT", 1)
    return C.FLOW_STYLE_MAX_SELECT


def _style_labels(ids: list[str]) -> list[str]:
    return style_library_service.style_labels(ids)


def _sync_style_chips(session: dict) -> None:
    selected = _get_selected_style_ids(session)
    session["chips"] = [
        {**s, "on": s["id"] in selected}
        for s in style_library_service.style_options_for_flow()
    ]


def _style_pick_payload(session: dict) -> dict:
    """风格阶段的「收敛卡」数据：
    主卡 = 已选/推荐的那 1 个风格（封面 + 多张模板预览），入口 = 打开风格库弹框。
    不再把 12 个风格平铺成 chips。"""
    is_gifford = session.get("case") == "gifford"
    all_styles = style_library_service.style_options_for_flow()
    by_id = {s["id"]: s for s in all_styles}
    selected = _get_selected_style_ids(session)
    sel_id = selected[0] if selected else None
    # 推荐默认：场景1 用参考图智能默认；场景2 也给一个合理默认（毛绒→商业绒毛 IP 摄影）
    recommend_id = sel_id or style_library_service.default_style_for_gifford(
        session["canvas"].get("brief")
    )
    feature = by_id.get(sel_id) or by_id.get(recommend_id) or (all_styles[0] if all_styles else None)
    ref_thumb = None
    if is_gifford:
        imgs = session["canvas"].get("images") or []
        ref_thumb = imgs[0] if imgs else None
    return {
        "is_gifford": is_gifford,
        "total": len([s for s in all_styles if s.get("status") == "ready"]) or len(all_styles),
        "selected_id": sel_id,
        "reference_thumb": ref_thumb,
        "feature": (
            {
                "id": feature["id"],
                "label": feature["label"],
                "preview_url": feature.get("preview_url"),
                "gallery": feature.get("gallery") or [],
                "hint": feature.get("hint", ""),
            }
            if feature
            else None
        ),
    }


def _refresh_style_pick(session: dict) -> None:
    """风格阶段选择变化后刷新收敛卡；同时清空平铺 chips（收敛，不平铺）。"""
    session["canvas"]["style_pick"] = _style_pick_payload(session)
    session["chips"] = []


def _sync_upload_canvas(session: dict) -> None:
    sid = session["session_id"]
    slots = upload_service.list_slots(sid)
    count = upload_service.count_filled(sid)
    urls = [s["url"] if s else None for s in slots]
    session["canvas"]["upload_slots"] = slots
    session["canvas"]["upload_count"] = count
    session["canvas"]["images"] = [u for u in urls if u]
    session["meta"]["upload_manifest"] = upload_service.manifest_entries(sid)


def _begin_gifford(session: dict) -> None:
    pack = cases.gifford_pack_template()
    session["case"] = "gifford"
    session["pack"] = pack
    session["stage"] = "gifford_upload"
    session["meta"]["step"] = "2/8"
    session["meta"]["step_name"] = "上传参考图"
    session["canvas"] = {
        "mode": "upload",
        "upload_slots": [None, None, None],
        "upload_count": 0,
        "upload_required": upload_service.REQUIRED,
        "images": [],
        "brief": None,
        "current_image": None,
        "progress": 0,
        "canvas_actions": [],
    }
    _agent_from_gpt(
        session,
        "请上传 3 张参考图",
        {"case": pack["case_name"], "required": 3, "hint": "正面 / 侧面 / 细节各一张"},
        llm_gpt55.GIFFORD_UPLOAD_COACH,
    )
    session["quick_replies"] = []


def _begin_joy(session: dict, merchant: str = "joyprotyn") -> None:
    catalog_service.set_active(merchant)
    pack = cases.merchant_pack(merchant)
    products = catalog_service.list_products()
    # 下游主链路统一按 joyprotyn（T2I 双 IP）逻辑跑；merchant 记在 meta 供目录/资产用。
    session["case"] = "joyprotyn"
    session["meta"]["merchant"] = merchant
    session["pack"] = pack
    session["stage"] = "joy_product_pick"
    session["meta"]["step"] = "2/8"
    session["meta"]["step_name"] = "选择商品"
    session["meta"]["selected_product_ids"] = []
    session["canvas"] = {
        "mode": "product_pick",
        "products": products,
        "selected_product_ids": [],
        "images": [],
        "brief": None,
        "current_image": None,
        "progress": 0,
        "canvas_actions": [{"id": "confirm_products", "label": "就这些，继续", "primary": True, "disabled": True}],
    }
    _agent_from_gpt(
        session,
        "请选择主推商品",
        {"brand": pack["brand"], "sku_count": len(products), "multi_select": "1-3"},
        llm_gpt55.JOY_PRODUCT_COACH,
    )
    session["quick_replies"] = []


def handle_upload(sid: str, slot: int, filename: str, data: bytes) -> dict:
    session = get_session(sid)
    if not session:
        raise ValueError("session not found")
    if session["case"] != "gifford" or session["stage"] not in (
        "gifford_upload",
        "gifford_upload_ready",
        "gifford_analyzing",
        "gifford_persona",
    ):
        raise ValueError("当前案例不支持上传")

    entry = upload_service.save_upload(sid, slot, filename, data)
    _sync_upload_canvas(session)

    if upload_service.is_complete(sid):
        session["stage"] = "gifford_analyzing"
        session["meta"]["analyzing"] = True
        session["canvas"]["mode"] = "reference_grid"
        session["canvas"]["canvas_actions"] = []
        _agent_struct(
            session,
            {
                "title": "参考图已齐",
                "bullets": [
                    f"{C.USER_ADDRESS}，3 张参考图已在右侧画布排好。",
                    f"{C.AGENT_DISPLAY_NAME}正在识图提取人设…",
                ],
                "footer": "⏳ 识图中",
            },
        )
        _update(session)
        threading.Thread(target=_run_vision_analysis, args=(sid,), daemon=True).start()
    else:
        left = upload_service.REQUIRED - upload_service.count_filled(sid)
        session["stage"] = "gifford_upload"
        session["canvas"]["mode"] = "upload"
        _agent_struct(
            session,
            {
                "title": f"已收到第 {entry['slot'] + 1} 张",
                "bullets": [f"{C.USER_ADDRESS}，还差 {left} 张就齐啦。建议：正面、侧面、细节各一张。"],
                "footer": "",
            },
        )
        _update(session)

    return deepcopy(session)


def handle_delete_upload(sid: str, slot: int) -> dict:
    session = get_session(sid)
    if not session:
        raise ValueError("session not found")
    upload_service.delete_slot(sid, slot)
    _sync_upload_canvas(session)
    session["stage"] = "gifford_upload"
    session["meta"]["analyzing"] = False
    session["canvas"]["mode"] = "upload"
    session["canvas"]["canvas_actions"] = []
    session["pack"]["brief"] = {}
    _update(session)
    return deepcopy(session)


def _run_vision_analysis(sid: str) -> None:
    try:
        brief = vision_service.analyze_gifford_uploads(sid)
        session = get_session(sid)
        if not session:
            return
        session["pack"]["brief"] = brief
        # 方案B 智能默认：有参考图（1:1 复刻）场景形象已锁定，
        # 识图后自动预选最贴合的「呈现风格」（毛绒→商业绒毛IP摄影），商家可在风格库更换。
        if not _get_selected_style_ids(session):
            default_id = style_library_service.default_style_for_gifford(brief)
            if default_id:
                _set_selected_style_ids(session, [default_id])
        session["stage"] = "gifford_persona"
        session["meta"]["analyzing"] = False
        session["meta"]["step"] = "3/8"
        session["meta"]["step_name"] = "人设确认"
        session["canvas"]["mode"] = "persona_card"
        session["canvas"]["brief"] = brief
        session["canvas"]["images"] = upload_service.ref_urls(sid)
        session["canvas"]["canvas_actions"] = [
            {"id": "confirm_persona", "label": "确认人设，继续选风格", "primary": True},
            {"id": "cancel_persona", "label": "重新上传", "primary": False},
        ]
        _agent_from_gpt(
            session,
            "识图完成",
            {"brief": brief.get("character_brief_zh", "")[:400], "host": brief.get("host_name")},
        )
        session["quick_replies"] = []
        _update(session)
    except Exception as e:
        session = get_session(sid)
        if not session:
            return
        session["meta"]["analyzing"] = False
        session["stage"] = "gifford_upload"
        _agent_struct(
            session,
            {
                "title": "识图遇到问题",
                "bullets": [f"{C.USER_ADDRESS}，识图暂未完成：{str(e)[:120]}", "请检查网络或重新上传。"],
                "footer": "",
            },
        )
        _update(session)


def _confirm_products(session: dict, product_ids: List[str]) -> None:
    if not product_ids:
        _agent_struct(session, {"title": "请至少选 1 个商品", "bullets": [f"{C.USER_ADDRESS}，请在右侧画布勾选 SKU。"], "footer": ""})
        return
    if len(product_ids) > 3:
        product_ids = product_ids[:3]
    products = catalog_service.get_products_by_ids(product_ids)
    brand_brief = vision_service.brand_brief_from_products(products)
    pack = session["pack"]
    session["meta"]["selected_product_ids"] = product_ids
    # AI LIVE 资产总线：把选定商品写进 assets.product，供【直播贴片】等下游读取。
    if getattr(C, "AGENTS_ENABLED", False):
        asset_bus.put(session, "product", {
            "ids": product_ids,
            "items": [
                {
                    "product_id": p["product_id"],
                    "name_en": p.get("name_en", ""),
                    "image_url": p.get("image_url"),
                    "image_path": p.get("image_path"),
                    "selling_points": p.get("selling_points", [])[:3],
                }
                for p in products
            ],
        })
    session["meta"]["brand_brief"] = brand_brief
    session["stage"] = "joy_dual_ip"
    session["meta"]["step"] = "3/8"
    session["meta"]["step_name"] = "两个角色选项"

    def _ip_card(idx: int, key: str, scheme: str) -> dict:
        zh = C.JOY_IP_ZH.get(scheme, {})
        concept = pack["ips"][idx].get("concept", {})
        return {
            "key": key,
            "name": pack["ips"][idx]["host_name"],
            "scheme": scheme,
            "summary": zh.get("summary", concept.get("tts_live_strategy_en", "")[:120]),
            "use": zh.get("use", concept.get("recommended_live_use", "")),
            # 详细设计方向：让商家看懂 A/B 差异再确认（不止标题）
            "direction": zh.get("direction", ""),
            "personality": zh.get("personality", ""),
            "appearance": zh.get("appearance", ""),
            "selling": zh.get("selling", ""),
            "scene": zh.get("scene", ""),
        }

    session["canvas"] = {
        "mode": "dual_ip",
        "products_selected": products,
        "brand_brief": brand_brief,
        "ips": [
            _ip_card(0, "A", "CoopCompanion"),
            _ip_card(1, "B", "BSF_NutritionBuddy"),
        ],
        "ip_diff": C.JOY_IP_ZH.get("_diff", ""),
        "images": [],
        "brief": brand_brief,
        "canvas_actions": [],
    }
    _agent_from_gpt(
        session,
        "商品卖点已梳理",
        {
            "products": [p["name_en"] for p in products],
            "ip_a": pack["ips"][0]["host_name"],
            "ip_b": pack["ips"][1]["host_name"],
            "hooks": brand_brief.get("product_hooks", [])[:3],
            "note": "右侧两张卡已给出各自设计方向与差异，请商家看方向再确认。",
        },
    )
    session["quick_replies"] = [
        {"id": "ip_A", "label": f"选择方案 A · {pack['ips'][0]['host_name']}"},
        {"id": "ip_B", "label": f"选择方案 B · {pack['ips'][1]['host_name']}"},
        {"id": "ip_AB", "label": "两个都保留 · 顺序生成", "primary": True},
    ]


def _current_ip(session: dict) -> Optional[dict]:
    pack = session.get("pack") or {}
    ips = session["meta"].get("selected_ips") or []
    idx = session["meta"].get("current_ip_index", 0)
    if not ips or idx >= len(ips):
        return None
    key = ips[idx]
    for ip in pack.get("ips", []):
        if ip["scheme_key"] == key:
            return ip
    return None


def _joy_brief_for_ip(session: dict, ip: dict) -> dict:
    products = catalog_service.get_products_by_ids(session["meta"].get("selected_product_ids") or [])
    brand = session["meta"].get("brand_brief") or {}
    return cases.inject_product_context(ip["brief"], products, brand)


def _enter_style_stage(session: dict) -> None:
    session["stage"] = session["case"] + "_style"
    session["meta"]["step"] = "4/8"
    is_gifford = session["case"] == "gifford"
    session["meta"]["step_name"] = "选视觉风格"
    # Preserve composer / prior selections
    if not _get_selected_style_ids(session):
        _set_selected_style_ids(session, [])
    ip = _current_ip(session)
    if ip:
        brief = _joy_brief_for_ip(session, ip)
        ip = {**ip, "brief": brief}
        session["canvas"]["brief"] = brief
    else:
        session["canvas"]["brief"] = session["pack"]["brief"]
    session["canvas"]["mode"] = "style_pick"
    session["canvas"]["canvas_actions"] = []
    sel_labels = _style_labels(_get_selected_style_ids(session))
    ctx = {"case": session["case"], "styles_selected": sel_labels}
    if ip:
        ctx["host"] = ip["host_name"]
    # 两种模式都只选 1 个风格。场景1 有智能默认；场景2 让商家自己点 1 个。
    if is_gifford:
        ctx["default_style"] = sel_labels[0] if sel_labels else ""
        ctx["mode_note"] = "有参考图·1:1 复刻：形象已锁定，只需 1 个『呈现风格』，且已智能默认。"
        extra = (
            "本场景为『有参考图 1:1 复刻』，形象已由参考图锁定。"
            f"已按参考图智能默认 1 个呈现风格：{ctx['default_style']}。"
            "请自然告知：已智能匹配该风格、可在风格库一键更换，且【只需选 1 个】；"
            "严禁说『选 2 个 / 融合 / 二选一 / 角色选项 A/B』。"
        )
    else:
        ctx["mode_note"] = "无参考图：请从风格库为这个角色挑【1 个】视觉风格。"
        extra = (
            "本阶段请商家从风格库挑【1 个】视觉风格（只选 1 个，不是 2 个）。"
            "严禁说『选 2 个 / 融合 / 二选一 / 角色选项 A/B』。"
        )
    _agent_from_gpt(session, "人设确认", ctx, extra_system=extra)
    _refresh_style_pick(session)
    label = "确认风格 · 用这个（可换）" if is_gifford else "确认风格 · 用这个"
    session["quick_replies"] = [
        {"id": "confirm_styles", "label": label, "primary": True},
    ]


def _norm_persona_sel(s: dict) -> dict:
    """归一化一条 persona 选择：兼容旧结构 {dim,value} → 新结构 {dim,values,custom}。"""
    dim = s.get("dim")
    values = list(s.get("values") or [])
    if not values and s.get("value"):
        values = [s["value"]]  # 旧单值迁移
    custom = [c for c in (s.get("custom") or []) if isinstance(c, str) and c.strip()]
    return {"dim": dim, "values": values, "custom": custom}


def _persona_selections(session: dict) -> List[dict]:
    return [_norm_persona_sel(s) for s in (session["meta"].get("persona_selections") or [])]


def _set_persona_selections(session: dict, sels: List[dict]) -> None:
    session["meta"]["persona_selections"] = [_norm_persona_sel(s) for s in sels]


def _persona_active_count(sels: List[dict]) -> int:
    """有值或有自定义的维度才算真正激活。"""
    return len([s for s in sels if s.get("values") or s.get("custom")])


def _persona_canvas_payload(session: dict) -> dict:
    return {
        "dimensions": C.PERSONA_DIMENSIONS,
        "common": {
            "views": C.PERSONA_COMMON_MODULES["views"],
            "details": C.PERSONA_COMMON_MODULES["details"],
        },
        "selections": _persona_selections(session),
        "max_dims": C.PERSONA_MAX_DIMS,
        "min_dims": C.PERSONA_MIN_DIMS,
    }


def _persona_selection_labels(sels: List[dict]) -> List[str]:
    """每个维度一条标签，多值用 / 连接，自定义值加「·自定义」后缀。"""
    dim_map = {d["id"]: d for d in C.PERSONA_DIMENSIONS}
    out: List[str] = []
    for s in sels:
        dim = dim_map.get(s.get("dim"))
        if not dim:
            continue
        parts: List[str] = []
        for vid in s.get("values") or []:
            opt = next((o for o in dim["options"] if o["id"] == vid), None)
            if opt:
                parts.append(opt["label"])
        for c in s.get("custom") or []:
            parts.append(f"{c}(自定义)")
        if parts:
            out.append(f"{dim['label']}·{' / '.join(parts)}")
    return out


def _enter_persona_customize(session: dict) -> None:
    """风格确认后、生图前：结构化 5 选 2（动作/表情/场景/道具/服装）。
    五视图 + 细节图为共用模块（始终产出）；商家再挑 2 个维度各 1 个值作核心呈现。
    两种模式（有/无参考图）都走这一步。"""
    session["stage"] = session["case"] + "_persona_customize"
    session["meta"]["step"] = "5/8"
    session["meta"]["step_name"] = "角色版定制"
    # 回到定制会改变生图内容 → 清掉之前手改的提示词覆盖，避免过期
    session["meta"].pop("prompt_override", None)
    # 智能默认：为空时给带货友好的 2 维默认，商家可直接确认或改
    if not _persona_selections(session):
        _set_persona_selections(session, [dict(x) for x in C.PERSONA_DEFAULTS])
    session["canvas"]["mode"] = "persona_customize"
    session["canvas"]["persona"] = _persona_canvas_payload(session)
    session["canvas"]["persona_limit_hit"] = False
    session["canvas"]["canvas_actions"] = [
        {"id": "confirm_customize", "label": "确认定制 · 交给绘画师", "primary": True},
        {"id": "back_style", "label": "返回改风格", "primary": False},
    ]
    styles = _style_labels(_get_selected_style_ids(session))
    _agent_from_gpt(
        session,
        "角色版定制",
        {
            "styles": styles,
            "picked": _persona_selection_labels(_persona_selections(session)),
            "max_dims": C.PERSONA_MAX_DIMS,
            "common": "五视图 + 细节图为标配，始终产出",
        },
        extra_system=(
            "本阶段是【角色版定制】：五视图 + 细节图为共用标配（始终产出，不用选）。"
            "请告知商家从『动作 / 表情 / 场景 / 道具 / 服装』里挑【1–2 个维度】（建议 2 个），"
            "每个维度可点【多个值】、也能填自定义值，作为这张角色设定板的核心呈现；"
            "已给了智能默认，可直接确认，也可加值 / 换维度 / 自定义。语气亲切。"
            "严禁出现 gpt-image-2 / GPT5.5 等工程词。"
        ),
    )
    # 生图前预热出图网关鉴权，缩短点「确认」后的冷启动等待
    threading.Thread(target=_prewarm_image_gateway, daemon=True).start()
    session["quick_replies"] = []


def _prewarm_image_gateway() -> None:
    try:
        from . import image_gen

        image_gen.prewarm()
    except Exception:
        pass


def _build_board_prompt_for_session(session: dict) -> str:
    """按当前风格 + 角色版定制拼出完整生图提示词（不含手改覆盖）。
    plan_confirm 用于展示/编辑，generate 用于真正生成。"""
    ip = _current_ip(session)
    style_ids = _get_selected_style_ids(session)
    style_block = style_library_service.compose_style_prompt(style_ids)
    persona_block = cases.compose_persona_block(_persona_selections(session))
    if session["case"] == "gifford":
        # 有参考图 I2I：中性版式 + 识图 brief 身份注入（参数化，不锁定具体 IP）。
        brief = session["pack"]["brief"]
        return cases.build_i2i_board_prompt(
            brief,
            style_ids,
            session["meta"].get("revise_delta", ""),
            style_block,
            persona_block=persona_block,
        )
    brief = _joy_brief_for_ip(session, ip) if ip else {}
    template = ip["board_prompt_template"] if ip else ""
    # 通用商家兜底：方案未手写 board_prompt.txt（如 Proil）→ 中性 T2I 版式 + brief 身份注入。
    if not (template or "").strip():
        return cases.build_t2i_board_prompt(
            brief,
            style_ids,
            session["meta"].get("revise_delta", ""),
            style_block,
            persona_block=persona_block,
        )
    return cases.build_board_prompt(
        template,
        brief,
        style_ids,
        session["meta"].get("revise_delta", ""),
        style_block,
        persona_block=persona_block,
    )


def _enter_plan_confirm(session: dict) -> None:
    """画布确认门禁：定制选完后画布确认再绘稿。"""
    session["stage"] = session["case"] + "_plan_confirm"
    session["meta"]["step"] = "6/8"
    session["meta"]["step_name"] = "绘稿确认"
    styles = _style_labels(_get_selected_style_ids(session))
    persona_labels = _persona_selection_labels(_persona_selections(session))
    ip = _current_ip(session)
    if session["case"] == "gifford":
        brief = session["pack"]["brief"]
    else:
        brief = _joy_brief_for_ip(session, ip) if ip else {}
    # 生成基准提示词，供「高级 · 完整提示词（可编辑）」展示/复制/编辑
    base_prompt = _build_board_prompt_for_session(session)
    session["meta"]["prompt_base"] = base_prompt
    override = session["meta"].get("prompt_override")
    session["meta"]["prompt"] = override or base_prompt
    session["canvas"]["mode"] = "plan_confirm"
    session["canvas"]["brief"] = brief
    session["canvas"]["selected_styles"] = styles
    session["canvas"]["persona_labels"] = persona_labels
    session["canvas"]["prompt_full"] = override or base_prompt
    session["canvas"]["prompt_editable"] = True
    session["canvas"]["prompt_overridden"] = bool(override)
    session["canvas"]["canvas_actions"] = [
        {"id": "confirm_generate", "label": "确认 · 请绘画师开工", "primary": True},
        {"id": "back_customize", "label": "返回改定制", "primary": False},
        {"id": "back_style", "label": "返回改风格", "primary": False},
    ]
    style_txt = styles[0] if styles else "所选风格"
    if session["case"] == "gifford":
        extra_system = (
            "本阶段为『有参考图 1:1 复刻』：形象已由参考图锁定，只有 1 个呈现风格。"
            f"请表述为『以【{style_txt}】风格，1:1 还原您的形象、出角色设定板』，并顺带提一句已选的定制重点；"
            "严禁说『融合 / 二选一 / 角色选项 A/B / 选 2 个』。"
        )
    else:
        extra_system = (
            f"本阶段已锁定 1 个视觉风格【{style_txt}】。"
            "请表述为『以该风格出这个角色的设定板』，并顺带提一句已选的定制重点；"
            "严禁说『融合 / 二选一 / 角色选项 A/B / 选 2 个』。"
        )
    _agent_from_gpt(
        session,
        "规划完成",
        {
            "style": style_txt,
            "customize": persona_labels,
            "host": brief.get("host_name"),
            "gate": "canvas_confirm",
        },
        extra_system=extra_system,
    )
    session["quick_replies"] = []


def _plan_and_generate(session: dict) -> None:
    # 幂等保护：绘稿进行中忽略重复触发，防止双击 / 重复请求起多个生成线程。
    if session["meta"].get("generating"):
        return
    session["stage"] = session["case"] + "_generating"
    session["meta"]["step"] = "7/8"
    session["meta"]["step_name"] = "绘稿中"
    session["meta"]["generating"] = True
    session["canvas"]["mode"] = "generating"
    session["canvas"]["progress"] = 5
    session["canvas"]["canvas_actions"] = []
    session["quick_replies"] = []

    styles = _style_labels(_get_selected_style_ids(session))
    ip = _current_ip(session)
    if session["case"] == "gifford":
        brief = session["pack"]["brief"]
        ref_from_uploads = True
    else:
        brief = _joy_brief_for_ip(session, ip) if ip else {}
        ref_from_uploads = False

    # 优先用商家在「绘稿确认」手改后的完整提示词；否则按当前风格+定制现拼
    override = session["meta"].get("prompt_override")
    prompt = override or _build_board_prompt_for_session(session)
    session["meta"]["prompt"] = prompt
    session["canvas"]["prompt_preview"] = prompt
    session["canvas"]["prompt_full"] = prompt

    sid = session["session_id"]
    # 关键：起绘稿线程「前」先落盘 generating 状态。
    # 否则后台 _run 线程的 get_session 会读到旧快照（plan_confirm/gen=False），
    # 其 _update 反过来覆盖 handle_action 刚写入的 generating 状态 →
    # 画布卡在「绘稿确认」无进度、且幂等保护被击穿（gen 丢失后再点会重复起线程）。
    _update(session)

    out_name = f"{sid}_{session['case']}_{session['meta'].get('current_ip_index',0)}_{int(time.time())}.png"
    out_path = C.SESSIONS_DIR / sid / out_name

    def _painter_ticker(messages: List[dict], start_index: int = 1) -> None:
        # 生图约 120-140s：进度向 95% 平滑「渐近」（前快后慢），文案持续轮播直到成图。
        # 先播脚本消息，用尽后用 copy_bank 分阶段趣味文案兜住，避免早停在某档长时间干等（此前卡 74%）。
        idx = start_index
        while True:
            time.sleep(13)
            sess = get_session(sid)
            if not sess or not sess["meta"].get("generating"):
                return
            cur = sess["canvas"].get("progress") or 12
            # 每次补齐与 95 差距的约 26%，至少 +3，封顶 95（100 留给真正完成时）。
            progress = min(95, max(cur + 3, cur + int((95 - cur) * 0.26)))
            if idx < len(messages):
                msg = messages[idx]
                idx += 1
            else:
                msg = copy_bank.structured_message(progress, C.PAINTER_DISPLAY_NAME)
            sess["canvas"]["progress"] = progress
            sess["canvas"]["painter_status"] = msg.get("title", C.PAINTER_DISPLAY_NAME)
            bullets = msg.get("bullets") or []
            sess["canvas"]["painter_line"] = bullets[0] if bullets else msg.get("title", "")
            _agent_struct(sess, msg)
            _update(sess)

    def _run() -> None:
        sess = get_session(sid)
        if not sess:
            return
        host = brief.get("host_name", "角色")
        mode = "I2I" if ref_from_uploads else "T2I"
        try:
            painter_msgs = llm_gpt55.painter_progress_messages(host, mode)
        except Exception:
            painter_msgs = [copy_bank.structured_message(12, C.PAINTER_DISPLAY_NAME)]

        try:
            first = painter_msgs[0]
            sess["canvas"]["progress"] = 12
            sess["canvas"]["painter_status"] = first.get("title", "")
            bullets = first.get("bullets") or []
            sess["canvas"]["painter_line"] = bullets[0] if bullets else first.get("title", "")
            _agent_struct(sess, first)
            _update(sess)
            if len(painter_msgs) > 1:
                threading.Thread(target=_painter_ticker, args=(painter_msgs, 1), daemon=True).start()

            result = image_worker.generate_board(
                sid,
                prompt,
                out_path,
                case=session["case"],
                ref_from_uploads=ref_from_uploads,
                revise_count=sess["meta"].get("revise_used", 0),
            )
            sess = get_session(sid)
            if not sess:
                return
            url = f"/api/sessions/{sid}/files/{out_name}"
            sess["meta"]["generating"] = False
            sess["meta"]["last_gen"] = result
            sess["meta"]["current_file"] = out_name
            sess["meta"].setdefault("generations", []).append(result)
            sess["stage"] = sess["case"] + "_compare"
            sess["meta"]["step"] = "8/8"
            sess["meta"]["step_name"] = "对照检查"
            sess["canvas"]["mode"] = "compare"
            sess["canvas"]["progress"] = 100
            sess["canvas"]["painter_status"] = "绘制完成"
            sess["canvas"]["current_image"] = url
            if sess["case"] == "gifford":
                sess["canvas"]["ref_images"] = upload_service.ref_urls(sid)
                sess["canvas"]["images"] = upload_service.ref_urls(sid) + [url]
            else:
                sess["canvas"]["images"] = [url]

            _agent_from_gpt(
                sess,
                "绘制完成",
                {
                    "host": brief.get("host_name"),
                    "live": True,
                    "bytes": result.get("bytes"),
                    "revise_left": sess["meta"]["revise_left"],
                },
            )
            left = sess["meta"]["revise_left"]
            sess["quick_replies"] = [
                {"id": "save", "label": "满意，Save Ready", "primary": True},
                {"id": "revise", "label": f"我要修改（剩 {left}/{C.MAX_REVISE}）", "primary": False},
            ]
            sess["canvas"]["canvas_actions"] = [
                {"id": "save", "label": "同步资产库 · Save", "primary": True},
                {"id": "revise", "label": f"返修（剩 {left}）", "primary": False},
            ]
            _update(sess)
        except Exception as e:
            # 不再静默吞异常：打印堆栈到服务日志，便于定位生图失败（限流 / 超时 / 网络）
            import traceback
            print(f"[generate_board FAILED] sid={sid} case={session.get('case')}", flush=True)
            traceback.print_exc()
            sess = get_session(sid)
            if not sess:
                return
            sess["meta"]["generating"] = False
            sess["stage"] = sess["case"] + "_plan_confirm"
            sess["canvas"]["mode"] = "plan_confirm"
            sess["canvas"]["progress"] = 0
            # 区分失败原因给出针对性提示（image_gen 已自动重试若干次）
            category = getattr(e, "category", "")
            reason_hint = {
                "timeout": "绘画师这次画得久了点，网关响应超时；已自动重试仍未完稿，请稍后再点重新绘稿。",
                "connection": "连接在线出图服务失败，请检查网络后重试。",
                "http": "出图网关返回错误，请稍后重试；若持续失败请联系管理员。",
                "parse": "出图网关返回内容异常，请稍后重试。",
                "gateway": "出图服务异常，请检查 RightAPI 配置后重试。",
                "auth": "RightAPI API Key 未配置或已失效，请重新配置。",
            }.get(category, "绘画师这次没能顺利完稿，请稍后重试。若持续失败，请检查网络与 RightAPI 配置。")
            _msg(
                sess,
                "agent",
                {
                    "kind": "structured",
                    "title": "绘制遇到问题",
                    "bullets": [
                        f"{C.USER_ADDRESS}，{reason_hint}",
                    ],
                    "footer": "",
                },
            )
            sess["quick_replies"] = [{"id": "retry_generate", "label": "重新生成", "primary": True}]
            sess["canvas"]["canvas_actions"] = [{"id": "confirm_generate", "label": "重新绘稿", "primary": True}]
            _update(sess)

    threading.Thread(target=_run, daemon=True).start()


# ── AI LIVE 召唤层：下游 Agent 分发 + 声音设计异步 worker ────────────────────
# ── 性能：Save 后静默预生成（只填资产总线，不改画布/消息，不打扰当前流程）──────
def _prefetch_after_save(sid: str) -> None:
    s = get_session(sid)
    if not s or not asset_bus.has(s, "character"):
        return
    ch = asset_bus.get(s, "character") or {}
    if not asset_bus.has(s, "voice") and not s["meta"].get("voice_generating"):
        s["meta"]["voice_generating"] = True
        threading.Thread(target=_prefetch_voice, args=(sid, ch), daemon=True).start()
    if not asset_bus.has(s, "plate") and not s["meta"].get("plate_generating"):
        prod = asset_bus.get(s, "product") or {}
        items = prod.get("items") or []
        s["meta"]["plate_generating"] = True
        threading.Thread(target=_prefetch_plate, args=(sid, ch, items), daemon=True).start()
    # #1 hero 立绘并入 prefetch：样例视频阶段直接复用，省 ~130s 同步抠图。
    if not s["meta"].get("hero_ready") and not s["meta"].get("hero_generating"):
        s["meta"]["hero_generating"] = True
        threading.Thread(target=_prefetch_hero, args=(sid, ch), daemon=True).start()


def _prefetch_hero(sid: str, character: dict) -> None:
    try:
        session_dir = C.SESSIONS_DIR / sid
        board = None
        cfile = character.get("file")
        if cfile and (session_dir / cfile).is_file():
            board = session_dir / cfile
        if not board:
            return
        try:
            image_gen.prewarm()
        except Exception:  # noqa: BLE001
            pass
        hero = video_service.ensure_hero(session_dir, board, character)
        s = get_session(sid)
        if s and hero:
            s["meta"]["hero_ready"] = True
            _update(s)
    except Exception:  # noqa: BLE001
        pass
    finally:
        s = get_session(sid)
        if s:
            s["meta"]["hero_generating"] = False


def _prefetch_voice(sid: str, character: dict) -> None:
    try:
        result = voice_service.run_voice(C.SESSIONS_DIR / sid, character, progress_cb=None)
        s = get_session(sid)
        if not s:
            return
        for t in result.get("tracks", []):
            t["url"] = f"/api/sessions/{sid}/audio/{t['file']}"
        result["saved_at"] = _now()
        result["prefetched"] = True
        asset_bus.put(s, "voice", result)
        _update(s)
    except Exception:  # noqa: BLE001
        pass
    finally:
        s = get_session(sid)
        if s:
            s["meta"]["voice_generating"] = False


def _prefetch_plate(sid: str, character: dict, products: list) -> None:
    try:
        image_gen.prewarm()
    except Exception:  # noqa: BLE001
        pass
    try:
        result = plate_service.run_plate(C.SESSIONS_DIR / sid, character, products, progress_cb=None)
        s = get_session(sid)
        if not s:
            return
        result["background"]["url"] = f"/api/sessions/{sid}/files/{result['background']['file']}"
        if result.get("foreground"):
            result["foreground"]["url"] = f"/api/sessions/{sid}/files/{result['foreground']['file']}"
        result["saved_at"] = _now()
        result["prefetched"] = True
        asset_bus.put(s, "plate", result)
        _update(s)
    except Exception:  # noqa: BLE001
        pass
    finally:
        s = get_session(sid)
        if s:
            s["meta"]["plate_generating"] = False


def _next_step_quick_replies(session: dict, *, include_new: bool = False) -> list:
    """按创作依赖链动态推荐下一步：角色 → 声音 → 背景 → 直播预告片。
    主推恰好是"当前该做的下一步"；已交付的步给"重做"，前置未满足的下游给灰提示。
    注意：用 meta.*_delivered（商家实际看过/召唤过）判断，而非资产总线是否存在——
    因为 Save 后会静默预取声音/背景（prefetched:True），不代表商家已完成该步。"""
    m = session.get("meta", {})
    vdone = bool(m.get("voice_delivered"))
    pdone = bool(m.get("plate_delivered"))
    qr: list = []
    # 1) 声音
    if vdone:
        qr.append({"id": "agent:voice_redo", "label": "🎙️ 重做配音"})
    else:
        qr.append({"id": "agent:voice", "label": "🎙️ 下一步 · 给它配音（美式 / 西语）", "primary": True})
    # 2) 背景 / 直播贴片
    if pdone:
        qr.append({"id": "agent:plate_redo", "label": "🖼️ 重做直播贴片"})
    elif vdone:
        qr.append({"id": "agent:plate", "label": "🖼️ 下一步 · 生成直播贴片", "primary": True})
    else:
        qr.append({"id": "agent:plate", "label": "🖼️ 生成直播贴片（建议先配音）"})
    # 3) 直播预告片（样例视频）：声音 + 背景都就绪才主推
    if vdone and pdone:
        qr.append({"id": "agent:video", "label": "🎬 用这个角色做直播预告片", "primary": True})
    else:
        qr.append({"id": "agent:video", "label": "🎬 直播预告片（需先配音 + 贴片）"})
    if include_new:
        qr.append({"id": "new_session", "label": "➕ 继续设计更多角色"})
    return qr


def _render_voice_result(session: dict) -> None:
    """把（预生成或已完成的）声音资产直接铺到画布，无需重跑。"""
    result = asset_bus.get(session, "voice") or {}
    session["meta"]["voice_delivered"] = True
    session["stage"] = "voice_done"
    session["canvas"] = {
        "mode": "voice_result", "progress": 100, "voice": result,
        "character_name": (asset_bus.get(session, "character") or {}).get("host_name", ""),
        "canvas_actions": [],
    }
    _langs = "、".join(t.get("label", "") for t in result.get("tracks", [])) or "美式英语"
    _agent_struct(session, {
        "speaker": C.HOST_DISPLAY_NAME,
        "title": "🎙️ 配音已就绪",
        "bullets": [
            f"{C.USER_ADDRESS}，{_langs} 15s 口播已备好，右侧可试听、口播文案也可查看修改。",
            "接着可以叫 🖼️ 直播贴片 或 🎬 样例视频（会用上这段声音）。",
        ],
        "footer": "",
    })
    session["quick_replies"] = _next_step_quick_replies(session)


def _render_plate_result(session: dict) -> None:
    result = asset_bus.get(session, "plate") or {}
    session["meta"]["plate_delivered"] = True
    session["stage"] = "plate_done"
    session["canvas"] = {
        "mode": "plate_result", "progress": 100, "plate": result,
        "character_name": (asset_bus.get(session, "character") or {}).get("host_name", ""),
        "canvas_actions": [],
    }
    if result.get("foreground"):
        _bullets = [f"{C.USER_ADDRESS}，整屏背景 + 透明商品前景已就绪，右侧是叠好的直播间预览。",
                    "满意的话，接着叫 🎬 样例视频（会用上这套背景 + 前景 + 声音）。"]
    else:
        _bullets = [f"{C.USER_ADDRESS}，直播间整屏背景已就绪，右侧可预览。",
                    "接了商品可再补透明前景；也可直接叫 🎬 样例视频。"]
    _agent_struct(session, {"speaker": C.HOST_DISPLAY_NAME, "title": "🖼️ 直播贴片已就绪", "bullets": _bullets, "footer": ""})
    session["quick_replies"] = _next_step_quick_replies(session)


def _dispatch_agent(session: dict, key: str) -> None:
    """分发召唤：voice / plate / video 走真实链路，其余为建设中占位。"""
    if key == "voice":
        _summon_voice(session)
    elif key == "voice_redo":  # 重做：清掉已有资产，强制重生成
        if asset_bus.has(session, "character") and not session["meta"].get("voice_generating"):
            asset_bus.ensure(session).pop("voice", None)
            _start_voice_generation(session)
        else:
            _summon_voice(session)
    elif key == "plate":
        _summon_plate(session)
    elif key == "plate_redo":
        if asset_bus.has(session, "character") and not session["meta"].get("plate_generating"):
            asset_bus.ensure(session).pop("plate", None)
            _start_plate_generation(session)
        else:
            _summon_plate(session)
    elif key == "video":
        _summon_video(session)
    elif key in C.AGENT_REGISTRY:
        agents.summon_stub(session, key)
    # 未知 key → 忽略（用户气泡已记录）


def _summon_voice(session: dict) -> None:
    if not asset_bus.has(session, "character"):
        agents.summon_stub(session, "voice")  # 缺角色 → 软依赖提示，不启动生成
        return
    if session["meta"].get("voice_generating"):
        _agent_struct(session, {
            "speaker": C.HOST_DISPLAY_NAME,
            "title": "🎙️ 声音设计 · 进行中",
            "bullets": [f"{C.USER_ADDRESS}，配音还在进行中（可能已在后台预生成），稍等一下下就好～"],
            "footer": "",
        })
        return
    if asset_bus.has(session, "voice"):  # 已预生成/已完成 → 直接铺结果，不重跑
        _render_voice_result(session)
        return
    _start_voice_generation(session)


def _start_voice_generation(session: dict) -> None:
    sid = session["session_id"]
    ch = asset_bus.get(session, "character") or {}
    session["meta"]["voice_generating"] = True
    session["stage"] = "voice_generating"
    session["canvas"] = {
        "mode": "voice_generating",
        "progress": 8,
        "voice_status": "AI LIVE 正在为角色配音…",
        "character_name": ch.get("host_name", ""),
        "canvas_actions": [],
    }
    session["quick_replies"] = []
    _langs = "、".join(t["label"] for t in C.enabled_voice_tracks()) or "美式英语"
    _agent_struct(session, {
        "speaker": C.HOST_DISPLAY_NAME,
        "title": "🎙️ 声音设计 · 开工",
        "bullets": [
            f"{C.USER_ADDRESS}，我按【{ch.get('host_name', '这个角色')}】的气质定制音色，出 {_langs} 15s 直播口播。",
            "大概 1 分钟，右侧画布会实时显示进度～",
        ],
        "footer": "内网合成 · 不外发公网",
    })
    _update(session)
    threading.Thread(target=_run_voice, args=(sid, ch), daemon=True).start()


def _run_voice(sid: str, character: dict) -> None:
    def progress_cb(pct: int, msg: str) -> None:
        s = get_session(sid)
        if not s or not s.get("meta", {}).get("voice_generating"):
            return
        s["canvas"]["progress"] = max(int(s["canvas"].get("progress", 0)), int(pct))
        s["canvas"]["voice_status"] = msg
        _update(s)

    try:
        session_dir = C.SESSIONS_DIR / sid
        result = voice_service.run_voice(session_dir, character, progress_cb=progress_cb)
        s = get_session(sid)
        if not s:
            return
        for t in result.get("tracks", []):
            t["url"] = f"/api/sessions/{sid}/audio/{t['file']}"
        result["saved_at"] = _now()
        asset_bus.put(s, "voice", result)
        s["meta"]["voice_generating"] = False
        s["meta"]["voice_delivered"] = True
        s["stage"] = "voice_done"
        s["canvas"] = {
            "mode": "voice_result",
            "progress": 100,
            "voice": result,
            "character_name": character.get("host_name", ""),
            "canvas_actions": [],
        }
        _langs = "、".join(t.get("label", "") for t in result.get("tracks", [])) or "美式英语"
        _agent_struct(s, {
            "speaker": C.HOST_DISPLAY_NAME,
            "title": "🎙️ 配音完成",
            "bullets": [
                f"{C.USER_ADDRESS}，{_langs} 15s 口播好啦，右侧可试听、口播文案也可直接查看修改。",
                "满意的话，接着可以叫 🖼️ 直播贴片 或 🎬 样例视频（会用上这段声音）。",
            ],
            "footer": "",
        })
        s["quick_replies"] = _next_step_quick_replies(s)
        _update(s)
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        s = get_session(sid)
        if not s:
            return
        s["meta"]["voice_generating"] = False
        s["stage"] = "voice_error"
        cat = getattr(e, "category", "")
        hint = {
            "timeout": "配音网关超时了，稍后再点一次就好。",
            "gateway": "配音服务/鉴权有点波动，确认办公网/VPN 后重试。",
            "parse": "配音返回有点异常，稍后重试一下。",
            "llm": "口播文案没写出来，稍后重试。",
        }.get(cat, "这次配音没成功，稍后再试一次～")
        s["canvas"] = {"mode": "voice_error", "voice_status": hint, "canvas_actions": []}
        _agent_struct(s, {
            "speaker": C.HOST_DISPLAY_NAME,
            "title": "🎙️ 配音遇到点小状况",
            "bullets": [f"{C.USER_ADDRESS}，{hint}"],
            "footer": "",
        })
        s["quick_replies"] = [{"id": "agent:voice", "label": "重试配音", "primary": True}]
        _update(s)


# ── 直播贴片（🖼️ P2）：角色 + 商品 → 背景 T2I + 前景商品抠像 ──────────────────
def _summon_plate(session: dict) -> None:
    # P0-2：只硬依赖角色；无商品 → 降级「仅背景」，不再永久阻断（I2I 流程无商品接入也能出）。
    if not asset_bus.has(session, "character"):
        agents.summon_stub(session, "plate")  # 缺角色 → 软依赖提示，不启动生成
        return
    if session["meta"].get("plate_generating"):
        _agent_struct(session, {
            "speaker": C.HOST_DISPLAY_NAME,
            "title": "🖼️ 直播贴片 · 进行中",
            "bullets": [f"{C.USER_ADDRESS}，贴片还在生成中（可能已在后台预生成），稍等一下下就好～"],
            "footer": "",
        })
        return
    if asset_bus.has(session, "plate"):  # 已预生成/已完成 → 直接铺结果，不重跑
        _render_plate_result(session)
        return
    _start_plate_generation(session)


def _start_plate_generation(session: dict) -> None:
    sid = session["session_id"]
    ch = asset_bus.get(session, "character") or {}
    prod = asset_bus.get(session, "product") or {}
    items = prod.get("items") or []
    primary_name = items[0].get("name_en", "") if items else ""
    session["meta"]["plate_generating"] = True
    session["stage"] = "plate_generating"
    session["canvas"] = {
        "mode": "plate_generating",
        "progress": 8,
        "plate_status": "AI LIVE 正在设计直播贴片…",
        "character_name": ch.get("host_name", ""),
        "product_name": primary_name,
        "canvas_actions": [],
    }
    session["quick_replies"] = []
    if items:
        _bullets = [
            f"{C.USER_ADDRESS}，我按【{ch.get('host_name', '这个角色')}】的气质做整屏直播背景，"
            f"再把【{primary_name or '主推商品'}】抠成透明前景贴片。",
            "背景 + 前景并行出图，约 2 分钟，右侧画布会实时显示进度～",
        ]
    else:
        _bullets = [
            f"{C.USER_ADDRESS}，我按【{ch.get('host_name', '这个角色')}】的气质做整屏直播背景。",
            "这次没接商品，先出直播背景；有商品时可再补透明前景贴片。约 1-2 分钟～",
        ]
    _agent_struct(session, {
        "speaker": C.HOST_DISPLAY_NAME,
        "title": "🖼️ 直播贴片 · 开工",
        "bullets": _bullets,
        "footer": "RightAPI 在线生成",
    })
    _update(session)
    try:
        image_gen.prewarm()
    except Exception:  # noqa: BLE001
        pass
    threading.Thread(target=_run_plate, args=(sid, ch, items), daemon=True).start()


def _run_plate(sid: str, character: dict, products: list) -> None:
    def progress_cb(pct: int, msg: str) -> None:
        s = get_session(sid)
        if not s or not s.get("meta", {}).get("plate_generating"):
            return
        s["canvas"]["progress"] = max(int(s["canvas"].get("progress", 0)), int(pct))
        s["canvas"]["plate_status"] = msg
        _update(s)

    try:
        session_dir = C.SESSIONS_DIR / sid
        result = plate_service.run_plate(session_dir, character, products, progress_cb=progress_cb)
        s = get_session(sid)
        if not s:
            return
        bg_file = result["background"]["file"]
        result["background"]["url"] = f"/api/sessions/{sid}/files/{bg_file}"
        if result.get("foreground"):
            fg_file = result["foreground"]["file"]
            result["foreground"]["url"] = f"/api/sessions/{sid}/files/{fg_file}"
        result["saved_at"] = _now()
        asset_bus.put(s, "plate", result)
        s["meta"]["plate_generating"] = False
        s["meta"]["plate_delivered"] = True
        s["stage"] = "plate_done"
        s["canvas"] = {
            "mode": "plate_result",
            "progress": 100,
            "plate": result,
            "character_name": character.get("host_name", ""),
            "canvas_actions": [],
        }
        if result.get("foreground"):
            _plate_bullets = [
                f"{C.USER_ADDRESS}，整屏背景 + 透明商品前景都好啦——右侧是叠好的直播间预览效果。",
                "满意的话，接着叫 🎬 样例视频（会用上这套背景 + 前景 + 声音）。",
            ]
        else:
            _plate_bullets = [
                f"{C.USER_ADDRESS}，直播间整屏背景好啦——右侧可预览。",
                "接了商品后可再补透明前景贴片；也可直接叫 🎬 样例视频（会用上这套背景 + 声音）。",
            ]
        _agent_struct(s, {
            "speaker": C.HOST_DISPLAY_NAME,
            "title": "🖼️ 直播贴片完成",
            "bullets": _plate_bullets,
            "footer": "",
        })
        s["quick_replies"] = _next_step_quick_replies(s)
        _update(s)
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        s = get_session(sid)
        if not s:
            return
        s["meta"]["plate_generating"] = False
        s["stage"] = "plate_error"
        cat = getattr(e, "category", "")
        hint = {
            "llm": "贴片文案没写出来，稍后重试。",
            "image": "在线出图服务有点波动，检查网络与 RightAPI 配置后重试。",
            "chromakey": "前景抠像没成功，稍后重试一下。",
            "input": "缺商品信息，先在「从商品构思」选好 SKU。",
        }.get(cat, "这次贴片没成功，稍后再试一次～")
        s["canvas"] = {"mode": "plate_error", "plate_status": hint, "canvas_actions": []}
        _agent_struct(s, {
            "speaker": C.HOST_DISPLAY_NAME,
            "title": "🖼️ 直播贴片遇到点小状况",
            "bullets": [f"{C.USER_ADDRESS}，{hint}"],
            "footer": "",
        })
        s["quick_replies"] = [{"id": "agent:plate", "label": "重试贴片", "primary": True}]
        _update(s)


# ── 样例视频（🎬 P3）：角色 + 声音 + 贴片 → seedance 静音片 + ffmpeg 混音 ──────
def _summon_video(session: dict) -> None:
    if asset_bus.missing_deps(session, "video"):
        agents.summon_stub(session, "video")  # 缺角色/声音/贴片 → 软依赖提示，不启动
        return
    if session["meta"].get("video_generating"):
        _agent_struct(session, {
            "speaker": C.HOST_DISPLAY_NAME,
            "title": "🎬 样例视频 · 进行中",
            "bullets": [f"{C.USER_ADDRESS}，样片还在生成中，出片要点时间，稍等～"],
            "footer": "",
        })
        return
    _start_video_generation(session)


def _start_video_generation(session: dict) -> None:
    sid = session["session_id"]
    ch = asset_bus.get(session, "character") or {}
    session["meta"]["video_generating"] = True
    session["stage"] = "video_generating"
    session["canvas"] = {
        "mode": "video_generating",
        "progress": 6,
        "video_status": "AI LIVE 正在生成样例视频…",
        "character_name": ch.get("host_name", ""),
        "canvas_actions": [],
    }
    session["quick_replies"] = []
    _agent_struct(session, {
        "speaker": C.HOST_DISPLAY_NAME,
        "title": "🎬 样例视频 · 开工",
        "bullets": [
            f"{C.USER_ADDRESS}，我把【{ch.get('host_name', '这个角色')}】抠成单张出镜形象，配上直播背景合成竖屏预告，再混入配音。",
            "出片约 2-4 分钟（抠图 + 合成 + 混音），右侧画布会实时显示进度～",
        ],
        "footer": "在线出片",
    })
    _update(session)
    threading.Thread(target=_run_video, args=(sid, ch), daemon=True).start()


def _run_video(sid: str, character: dict) -> None:
    def progress_cb(pct: int, msg: str) -> None:
        s = get_session(sid)
        if not s or not s.get("meta", {}).get("video_generating"):
            return
        s["canvas"]["progress"] = max(int(s["canvas"].get("progress", 0)), int(pct))
        s["canvas"]["video_status"] = msg
        _update(s)

    try:
        # 复用 Save 后预抠的 hero：若正在预抠，稍等其完成，避免重复出图 / 并发写同一文件。
        s0 = get_session(sid)
        waited = 0
        while (
            s0
            and s0["meta"].get("hero_generating")
            and not s0["meta"].get("hero_ready")
            and waited < 150
        ):
            progress_cb(6, "复用后台预抠的出镜形象…")
            time.sleep(3)
            waited += 3
            s0 = get_session(sid)
        voice = asset_bus.get(s0, "voice") if s0 else None
        plate = asset_bus.get(s0, "plate") if s0 else None
        session_dir = C.SESSIONS_DIR / sid
        result = video_service.run_video(session_dir, character, voice, plate=plate, progress_cb=progress_cb)
        s = get_session(sid)
        if not s:
            return
        final_file = result["final"]["file"]
        result["final"]["url"] = f"/api/sessions/{sid}/video/{final_file}"
        result["silent"]["url"] = f"/api/sessions/{sid}/video/{result['silent']['file']}"
        result["saved_at"] = _now()
        asset_bus.put(s, "video", result)
        s["meta"]["video_generating"] = False
        s["stage"] = "video_done"
        s["canvas"] = {
            "mode": "video_result",
            "progress": 100,
            "video": result,
            "character_name": character.get("host_name", ""),
            "canvas_actions": [],
        }
        audio_note = f"，已混入{result.get('audio_lang') or ''}配音" if result.get("has_audio") else ""
        _agent_struct(s, {
            "speaker": C.HOST_DISPLAY_NAME,
            "title": "🎬 样例视频完成",
            "bullets": [
                f"{C.USER_ADDRESS}，{result.get('duration') or 15}s 竖屏直播预告好啦{audio_note}——右侧可直接播放。",
                "满意可直接下载 MP4，交给任意直播或内容平台使用。",
            ],
            "footer": "",
        })
        s["quick_replies"] = [{"id": "agent:video", "label": "重做样片"}]
        _update(s)
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        s = get_session(sid)
        if not s:
            return
        s["meta"]["video_generating"] = False
        s["stage"] = "video_error"
        cat = getattr(e, "category", "")
        hint = {
            "llm": "运镜提示词没写出来，稍后重试。",
            "submit": "视频服务/鉴权有点波动，确认办公网/VPN 后重试。",
            "timeout": "出片排队超时了，稍后再点一次。",
            "download": "视频没取回来，稍后重试。",
            "mux": "混音这一步出错了，稍后重试。",
            "input": "缺角色首帧，先把角色设计做扎实。",
        }.get(cat, "这次出片没成功，稍后再试一次～")
        s["canvas"] = {"mode": "video_error", "video_status": hint, "canvas_actions": []}
        _agent_struct(s, {
            "speaker": C.HOST_DISPLAY_NAME,
            "title": "🎬 样例视频遇到点小状况",
            "bullets": [f"{C.USER_ADDRESS}，{hint}"],
            "footer": "",
        })
        s["quick_replies"] = [{"id": "agent:video", "label": "重试出片", "primary": True}]
        _update(s)
def _overlay_update(session: dict, overlay: dict) -> None:
    """二.2 叠层秒级重混：改 CTA/倒计时/品牌 → 仅 ffmpeg 重混已有静音片 + 配音。"""
    video = asset_bus.get(session, "video")
    if not video:
        agents.summon_stub(session, "video")
        return
    sid = session["session_id"]
    ch = asset_bus.get(session, "character") or {}
    voice = asset_bus.get(session, "voice")
    base = dict(video.get("overlay") or video_service.default_overlay(ch))
    for k, v in (overlay or {}).items():
        base[k] = v
    try:
        updated = video_service.remux_overlay(C.SESSIONS_DIR / sid, video, voice, base)
    except Exception as e:  # noqa: BLE001
        _agent_struct(session, {
            "speaker": C.HOST_DISPLAY_NAME,
            "title": "✏️ 叠层更新遇到点小状况",
            "bullets": [f"{C.USER_ADDRESS}，{getattr(e, 'args', ['重混失败'])[0] if getattr(e, 'args', None) else '重混失败'}；样片本身还在，可重做样片。"],
            "footer": "",
        })
        return
    ver = int(time.time())
    updated["final"]["url"] = f"/api/sessions/{sid}/video/{updated['final']['file']}?v={ver}"
    if updated.get("silent"):
        updated["silent"]["url"] = f"/api/sessions/{sid}/video/{updated['silent']['file']}"
    updated["saved_at"] = _now()
    asset_bus.put(session, "video", updated)
    session["stage"] = "video_done"
    session["canvas"] = {
        "mode": "video_result",
        "progress": 100,
        "video": updated,
        "character_name": ch.get("host_name", ""),
        "canvas_actions": [],
    }
    _agent_struct(session, {
        "speaker": C.HOST_DISPLAY_NAME,
        "title": "✏️ 叠层已更新",
        "bullets": [
            f"{C.USER_ADDRESS}，CTA / 倒计时 / 品牌已按你改的重新合成——只重混叠层、没重跑出片，几秒就好。",
            "满意可直接下载 MP4，交给任意平台使用。",
        ],
        "footer": "",
    })
    session["quick_replies"] = [{"id": "agent:video", "label": "重做样片"}]


def _voice_edit(session: dict, script: str, key: str = "en") -> None:
    """配音脚本可编辑再合成：改脚本 → 仅重跑 TTS（复用 voice_id，不重设计音色）。"""
    if not asset_bus.has(session, "character"):
        agents.summon_stub(session, "voice")
        return
    if not asset_bus.has(session, "voice"):
        _summon_voice(session)
        return
    if session["meta"].get("voice_generating"):
        _agent_struct(session, {
            "speaker": C.HOST_DISPLAY_NAME,
            "title": "🎙️ 配音 · 进行中",
            "bullets": [f"{C.USER_ADDRESS}，上一段配音还在合成，稍等一下下～"],
            "footer": "",
        })
        return
    sid = session["session_id"]
    ch = asset_bus.get(session, "character") or {}
    session["meta"]["voice_generating"] = True
    session["stage"] = "voice_generating"
    session["canvas"] = {
        "mode": "voice_generating",
        "progress": 20,
        "voice_status": "按你改的口播脚本重新合成配音…",
        "character_name": ch.get("host_name", ""),
        "canvas_actions": [],
    }
    session["quick_replies"] = []
    _agent_struct(session, {
        "speaker": C.HOST_DISPLAY_NAME,
        "title": "🎙️ 按新脚本重新合成",
        "bullets": [f"{C.USER_ADDRESS}，用同一音色、按你改后的脚本重合成，约半分钟～"],
        "footer": "内网合成 · 不外发公网",
    })
    _update(session)
    threading.Thread(target=_run_voice_edit, args=(sid, script, key), daemon=True).start()


def _run_voice_edit(sid: str, script: str, key: str) -> None:
    def progress_cb(pct: int, msg: str) -> None:
        s = get_session(sid)
        if not s or not s.get("meta", {}).get("voice_generating"):
            return
        s["canvas"]["progress"] = max(int(s["canvas"].get("progress", 0)), int(pct))
        s["canvas"]["voice_status"] = msg
        _update(s)

    try:
        s0 = get_session(sid)
        voice = asset_bus.get(s0, "voice") if s0 else None
        if not voice:
            raise voice_service.VoiceGenError("parse", "缺配音资产")
        progress_cb(55, "合成配音…")
        result = voice_service.resynth_track(C.SESSIONS_DIR / sid, voice, script, key)
        s = get_session(sid)
        if not s:
            return
        ver = int(time.time())
        for t in result.get("tracks", []):
            t["url"] = f"/api/sessions/{sid}/audio/{t['file']}?v={ver}"
        result["saved_at"] = _now()
        asset_bus.put(s, "voice", result)
        s["meta"]["voice_generating"] = False
        _render_voice_result(s)
        # 覆盖默认文案：提醒改脚本后需重做样片同步声音
        for m in reversed(s.get("messages", [])):
            if m.get("role") == "agent" and m.get("title", "").startswith("🎙️"):
                m["bullets"] = [
                    f"{C.USER_ADDRESS}，新版口播已按你改的脚本合成，右侧可试听。",
                    "若已出过样例视频，改了脚本记得「重做样片」让声音同步。",
                ]
                break
        _update(s)
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        s = get_session(sid)
        if not s:
            return
        s["meta"]["voice_generating"] = False
        s["stage"] = "voice_error"
        cat = getattr(e, "category", "")
        hint = {
            "llm": "脚本内容为空或异常，改点内容再合成。",
            "gateway": "配音服务/鉴权有点波动，确认办公网/VPN 后重试。",
            "timeout": "配音网关超时了，稍后再点一次。",
            "parse": "这版配音无法只改脚本重合成，点「重做配音」重来一版。",
        }.get(cat, "重新合成没成功，稍后再试或重做配音。")
        s["canvas"] = {"mode": "voice_error", "voice_status": hint, "canvas_actions": []}
        _agent_struct(s, {
            "speaker": C.HOST_DISPLAY_NAME,
            "title": "🎙️ 重新合成遇到点小状况",
            "bullets": [f"{C.USER_ADDRESS}，{hint}"],
            "footer": "",
        })
        s["quick_replies"] = [{"id": "agent:voice_redo", "label": "重做配音", "primary": True}]
        _update(s)


def handle_action(sid: str, action: dict) -> dict:
    session = get_session(sid)
    if not session:
        raise ValueError("session not found")

    # AI LIVE 召唤层：优先拦截 `agent:*` 召唤动作（声音/贴片/视频）。
    # 命中 → 记录用户气泡后分发；voice 走真实异步 worker，其余为建设中占位。
    # 绝不改动角色设计主链路状态；未命中 → 照旧走主链路。
    if getattr(C, "AGENTS_ENABLED", False):
        _av = action.get("value") or action.get("action_id") or ""
        if isinstance(_av, str) and _av.startswith("agent:"):
            _msg(session, "user", {"kind": "quick_reply", "id": _av, "label": action.get("label", _av)})
            _dispatch_agent(session, _av.split(":", 1)[1].strip())
            _update(session)
            return deepcopy(session)

    # 叠层秒级重混：改 CTA/倒计时/品牌 → 仅 ffmpeg 重混，不重跑 seedance。
    if action.get("type") == "overlay_update":
        _msg(session, "user", {"kind": "text", "text": "✏️ 更新样片叠层（CTA / 倒计时 / 品牌）"})
        _overlay_update(session, action.get("overlay") or {})
        _update(session)
        return deepcopy(session)

    # 口播脚本编辑再合成：改脚本 → 仅重跑 TTS（复用音色）。
    if action.get("type") == "voice_edit":
        _msg(session, "user", {"kind": "text", "text": "✏️ 修改口播脚本并重新合成"})
        _voice_edit(session, action.get("script") or "", action.get("key") or "en")
        _update(session)
        return deepcopy(session)

    atype = action.get("type", "quick_reply")
    value = action.get("value", "")

    if atype == "product_select":
        ids = action.get("product_ids") or []
        session["meta"]["selected_product_ids"] = ids
        session["canvas"]["selected_product_ids"] = ids
        n = len(ids)
        session["canvas"]["canvas_actions"] = [
            {
                "id": "confirm_products",
                "label": f"就这些，继续（已选 {n}）",
                "primary": True,
                "disabled": n < 1,
            }
        ]
        _update(session)
        return deepcopy(session)

    if atype == "canvas_action":
        value = action.get("value") or action.get("action_id", "")
        if value == "confirm_products":
            _confirm_products(session, session["meta"].get("selected_product_ids") or [])
        elif value == "confirm_persona":
            _enter_style_stage(session)
        elif value == "cancel_persona":
            for i in range(3):
                upload_service.delete_slot(sid, i)
            session["stage"] = "gifford_upload"
            session["pack"]["brief"] = {}
            _sync_upload_canvas(session)
            session["canvas"]["mode"] = "upload"
            session["canvas"]["canvas_actions"] = []
            _agent_struct(session, {"title": "已清空上传", "bullets": [f"{C.USER_ADDRESS}，请重新上传 3 张参考图。"], "footer": ""})
        elif value == "confirm_generate" or value == "retry_generate":
            _plan_and_generate(session)
        elif value == "confirm_customize":
            # 丢弃没有任何值/自定义的空维度，再校验 1–2 个
            sels = [s for s in _persona_selections(session) if s.get("values") or s.get("custom")]
            _set_persona_selections(session, sels)
            n_dims = len(sels)
            if n_dims < C.PERSONA_MIN_DIMS:
                _msg(
                    session,
                    "agent",
                    {
                        "kind": "structured",
                        "title": "再挑一下定制维度",
                        "bullets": [
                            f"{C.USER_ADDRESS}，从『动作 / 表情 / 场景 / 道具 / 服装』里至少挑 1 个维度（建议 2 个），每个维度可点多个值、也能自定义～",
                            "五视图和细节图是标配，会一起产出，您只需挑重点维度。",
                        ],
                        "footer": "",
                    },
                )
                session["canvas"]["persona"] = _persona_canvas_payload(session)
            else:
                _enter_plan_confirm(session)
        elif value == "back_style":
            _enter_style_stage(session)
        elif value == "back_customize":
            _enter_persona_customize(session)
        elif value in ("save", "revise"):
            return handle_action(sid, {"type": "quick_reply", "value": value, "label": value})
        _update(session)
        return deepcopy(session)

    if atype == "text" and value.strip():
        _msg(session, "user", {"kind": "text", "text": value.strip()})
        if session["stage"].endswith("_revise_input"):
            session["meta"]["revise_delta"] = value.strip()
            session["meta"]["revise_used"] = session["meta"].get("revise_used", 0) + 1
            session["meta"]["revise_left"] = max(0, C.MAX_REVISE - session["meta"]["revise_used"])
            brief = (_current_ip(session) or {}).get("brief") or session["pack"].get("brief") or {}
            try:
                parsed = llm_gpt55.parse_revision(value, brief)
                session["meta"]["revise_delta"] = parsed.get("prompt_delta_en", value)
                summary = parsed.get("summary_zh", value)
            except Exception:
                summary = value
            _agent_from_gpt(session, "返修确认", {"summary": summary, "left": session["meta"]["revise_left"]})
            _plan_and_generate(session)
            _update(session)
            return deepcopy(session)

    if atype == "style_select":
        ids = action.get("style_ids") or []
        if not isinstance(ids, list):
            raise ValueError("style_ids must be a list")
        ids = ids[: _style_max(session)]
        _set_selected_style_ids(session, ids)
        if session["stage"].endswith("_style"):
            _refresh_style_pick(session)
        _update(session)
        return deepcopy(session)

    if atype in ("persona_pick", "persona_dim_toggle", "persona_custom_add", "persona_custom_remove"):
        dim = action.get("dim")
        valid_dims = {d["id"]: d for d in C.PERSONA_DIMENSIONS}
        if dim not in valid_dims:
            raise ValueError("invalid persona dim")
        sels = [dict(s) for s in _persona_selections(session)]
        existing = next((s for s in sels if s.get("dim") == dim), None)
        # 限制以「已展开维度数」为准（含刚点开还没选值的空维度）
        active_count = len(sels)

        def _limit_hit() -> dict:
            session["canvas"]["persona"] = _persona_canvas_payload(session)
            session["canvas"]["persona_limit_hit"] = True
            _update(session)
            return deepcopy(session)

        if atype == "persona_dim_toggle":
            # 点维度标题：激活（追加空维度）/ 取消（移除该维度所有值）
            if existing and (existing.get("values") or existing.get("custom")):
                sels = [s for s in sels if s.get("dim") != dim]
            elif existing:
                sels = [s for s in sels if s.get("dim") != dim]  # 空维度再点 → 收起
            else:
                if active_count >= C.PERSONA_MAX_DIMS:
                    return _limit_hit()
                sels.append({"dim": dim, "values": [], "custom": []})

        elif atype == "persona_pick":
            val = action.get("value")
            if not any(o["id"] == val for o in valid_dims[dim]["options"]):
                raise ValueError("invalid persona value")
            if existing:
                vals = list(existing.get("values") or [])
                if val in vals:
                    vals.remove(val)  # 再点取消该值（多选）
                else:
                    vals.append(val)
                existing["values"] = vals
                # 该维度已无任何值/自定义 → 收起维度
                if not vals and not existing.get("custom"):
                    sels = [s for s in sels if s.get("dim") != dim]
            else:
                if active_count >= C.PERSONA_MAX_DIMS:
                    return _limit_hit()
                sels.append({"dim": dim, "values": [val], "custom": []})

        elif atype == "persona_custom_add":
            text = (action.get("text") or "").strip()[:40]
            if not text:
                session["canvas"]["persona"] = _persona_canvas_payload(session)
                _update(session)
                return deepcopy(session)
            if existing:
                cus = list(existing.get("custom") or [])
                if text not in cus:
                    cus.append(text)
                existing["custom"] = cus
            else:
                if active_count >= C.PERSONA_MAX_DIMS:
                    return _limit_hit()
                sels.append({"dim": dim, "values": [], "custom": [text]})

        elif atype == "persona_custom_remove":
            text = (action.get("text") or "").strip()
            if existing:
                existing["custom"] = [c for c in (existing.get("custom") or []) if c != text]
                if not existing.get("values") and not existing.get("custom"):
                    sels = [s for s in sels if s.get("dim") != dim]

        _set_persona_selections(session, sels)
        session["canvas"]["persona"] = _persona_canvas_payload(session)
        session["canvas"]["persona_limit_hit"] = False
        _update(session)
        return deepcopy(session)

    if atype == "prompt_edit":
        text = (action.get("text") or "").strip()
        base = session["meta"].get("prompt_base", "")
        if not text or text == base:
            session["meta"].pop("prompt_override", None)
        else:
            session["meta"]["prompt_override"] = text
        session["meta"]["prompt"] = session["meta"].get("prompt_override") or base
        session["canvas"]["prompt_full"] = session["meta"]["prompt"]
        session["canvas"]["prompt_overridden"] = bool(session["meta"].get("prompt_override"))
        _update(session)
        return deepcopy(session)

    if atype == "prompt_reset":
        session["meta"].pop("prompt_override", None)
        base = session["meta"].get("prompt_base", "")
        session["meta"]["prompt"] = base
        session["canvas"]["prompt_full"] = base
        session["canvas"]["prompt_overridden"] = False
        _update(session)
        return deepcopy(session)

    if atype == "chip_toggle":
        cid = action.get("chip_id")
        selected = _get_selected_style_ids(session)
        mx = _style_max(session)
        if cid in selected:
            selected.remove(cid)
        elif mx == 1:
            selected = [cid]  # 单选（场景1）：再点其它风格 → 直接替换
        elif len(selected) < mx:
            selected.append(cid)
        _set_selected_style_ids(session, selected)
        _sync_style_chips(session)
        _update(session)
        return deepcopy(session)

    if atype == "quick_reply":
        _msg(session, "user", {"kind": "quick_reply", "id": value, "label": action.get("label", value)})

        if value == "case_gifford":
            _begin_gifford(session)
        elif value == "case_joy":
            _begin_joy(session, "joyprotyn")
        elif value == "case_proil":
            _begin_joy(session, "proil")
        elif value == "to_style":
            _enter_style_stage(session)
        elif value in ("ip_A", "ip_B", "ip_AB"):
            keys = {"ip_A": ["A"], "ip_B": ["B"], "ip_AB": ["A", "B"]}[value]
            session["meta"]["selected_ips"] = keys
            session["meta"]["current_ip_index"] = 0
            ip = _current_ip(session)
            if ip:
                session["canvas"]["brief"] = _joy_brief_for_ip(session, ip)
            session["canvas"]["mode"] = "brief"
            _agent_from_gpt(session, "角色选项确认", {"selected": keys, "sequential": len(keys) > 1})
            session["quick_replies"] = [
                {"id": "to_style", "label": f"开始定制 · {ip['host_name'] if ip else ''}", "primary": True}
            ]
        elif value == "confirm_styles":
            mx = _style_max(session)
            n = len(_get_selected_style_ids(session))
            if n != mx:
                if session["case"] == "gifford":
                    tip = f"{C.USER_ADDRESS}，本场景只需选 1 个呈现风格，我已智能默认一个，点选想要的再确认即可。"
                else:
                    tip = f"{C.USER_ADDRESS}，请从风格库点选 1 个视觉风格，再点确认哦。"
                _msg(
                    session,
                    "agent",
                    {
                        "kind": "structured",
                        "title": "请再确认风格",
                        "bullets": [tip],
                        "footer": "",
                    },
                )
            else:
                _enter_persona_customize(session)
        elif value == "retry_generate":
            _plan_and_generate(session)
        elif value == "revise":
            if session["meta"]["revise_left"] <= 0:
                _msg(
                    session,
                    "agent",
                    {
                        "kind": "structured",
                        "title": "返修次数已用尽",
                        "bullets": [f"{C.USER_ADDRESS}，本角色版返修已达 3 次上限，请 Save 当前版或放弃。"],
                        "footer": "",
                    },
                )
                session["quick_replies"] = [{"id": "save", "label": "Save 当前版", "primary": True}]
            else:
                session["stage"] = session["case"] + "_revise_input"
                session["meta"]["step_name"] = "返修"
                session["canvas"]["mode"] = "annotate"
                _agent_from_gpt(
                    session,
                    "返修",
                    {"left": session["meta"]["revise_left"], "chips": ["帽顶/颜色", "毛绒质感", "表情", "斗篷细节"]},
                )
                session["quick_replies"] = [
                    {"id": "chip_rev_fur", "label": "毛绒不够蓬松"},
                    {"id": "chip_rev_color", "label": "颜色与参考不一致"},
                    {"id": "chip_rev_expr", "label": "表情太严肃"},
                ]
        elif value.startswith("chip_rev_"):
            labels = {
                "chip_rev_fur": "毛绒质感需要更蓬松",
                "chip_rev_color": "颜色需更贴近参考商品",
                "chip_rev_expr": "表情需更友好活泼",
            }
            return handle_action(sid, {"type": "text", "value": labels.get(value, value)})
        elif value == "save":
            fname = session["meta"].get("current_file")
            ip = _current_ip(session)
            host = (ip or {}).get("host_name") or session["pack"].get("brief", {}).get("host_name", "Avatar")
            entry = {
                "host_name": host,
                "case": session["case"],
                "file": fname,
                "url": f"/api/sessions/{sid}/files/{fname}" if fname else None,
                "saved_at": _now(),
                "live": session["meta"].get("last_gen", {}).get("live", True),
                "revise_used": session["meta"].get("revise_used", 0),
            }
            session["meta"].setdefault("saved_avatars", []).append(entry)

            # anya 资产总线：把刚 Save 的角色写进 meta.assets.character，供声音/贴片/视频等下游 Agent 读取。
            if getattr(C, "AGENTS_ENABLED", False):
                brief = (ip or {}).get("brief") or session["pack"].get("brief") or {}
                asset_bus.write_character_from_save(session, host, fname, entry["url"], brief)
                # 性能：Save 后并行「静默预生成」声音 + 贴片，商家点召唤时多半已就绪。
                if getattr(C, "PREFETCH_AFTER_SAVE", False):
                    _prefetch_after_save(sid)

            idx = session["meta"]["current_ip_index"]
            ips = session["meta"]["selected_ips"]
            if session["case"] == "joyprotyn" and idx + 1 < len(ips):
                session["meta"]["current_ip_index"] = idx + 1
                session["meta"]["revise_used"] = 0
                session["meta"]["revise_left"] = C.MAX_REVISE
                session["meta"]["revise_delta"] = ""
                # 下一个角色重新选风格 + 重新做角色版定制
                _set_selected_style_ids(session, [])
                _set_persona_selections(session, [])
                nxt = _current_ip(session)
                _agent_from_gpt(session, "第一个角色已 Save", {"saved": host, "next": nxt["host_name"] if nxt else ""})
                session["stage"] = "joy_ip_next"
                session["canvas"]["mode"] = "brief"
                session["canvas"]["brief"] = _joy_brief_for_ip(session, nxt) if nxt else None
                session["canvas"]["current_image"] = None
                session["quick_replies"] = [{"id": "to_style", "label": f"开始 · {nxt['host_name']}", "primary": True}]
            else:
                session["stage"] = "complete"
                session["meta"]["step"] = "8/8"
                session["meta"]["step_name"] = "完成"
                session["canvas"]["mode"] = "result"
                session["canvas"]["images"] = [a["url"] for a in session["meta"]["saved_avatars"] if a.get("url")]
                session["canvas"]["canvas_actions"] = []
                _agent_from_gpt(
                    session,
                    "全部完成",
                    {"saved_count": len(session["meta"]["saved_avatars"]), "avatars": session["meta"]["saved_avatars"]},
                )
                # 结尾引导：完成后引导商家用其它 Agent 接力创作。
                # 均映射到既有可用动作；video 依赖不足时后端会软提示，不会报错。
                _last = (session["meta"]["saved_avatars"] or [{}])[-1].get("host_name", "这个角色")
                if getattr(C, "AGENTS_ENABLED", False):
                    session["canvas"]["complete_hint"] = f"角色「{_last}」已创建完成！建议先给它配音，再做背景，最后出直播预告片～"
                    # 依赖链引导：角色→声音→背景→预告片；主推恰好是当前该做的下一步。
                    session["quick_replies"] = _next_step_quick_replies(session, include_new=True)
                else:
                    session["quick_replies"] = [{"id": "new_session", "label": "新建会话", "primary": True}]
        elif value == "new_session":
            return create_session()

    _update(session)
    return deepcopy(session)
