import json
from pathlib import Path
from typing import Any, Dict, List

from . import config as C


def _read_json(p: Path) -> Dict[str, Any]:
    # 容错：方案目录可能缺 concept-brief.json（通用商家如 Proil）→ 返回空 dict，
    # board_prompt.txt 缺失时上层走中性 T2I 版式兜底。
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def gifford_refs() -> List[str]:
    refs = sorted(C.GIFFORD_REFS_DIR.glob("*.jpg"))
    return [str(p) for p in refs]


def gifford_pack_template() -> Dict[str, Any]:
    """Template only — no prefilled refs (user must upload 3)."""
    board = (
        C.GIFFORD_BOARD_PROMPT.read_text(encoding="utf-8")
        if C.GIFFORD_BOARD_PROMPT.is_file()
        else NEUTRAL_I2I_BOARD_TEMPLATE
    )
    return {
        "case_id": "gifford",
        "case_name": "有参考图 · 上传生成",
        "path_type": "A · I2I",
        "brief": {},
        "board_prompt_template": board,
        "ref_paths": [],
        "ref_urls": [],
    }


def gifford_pack() -> Dict[str, Any]:
    brief = _read_json(C.GIFFORD_BRIEF)
    board = (
        C.GIFFORD_BOARD_PROMPT.read_text(encoding="utf-8")
        if C.GIFFORD_BOARD_PROMPT.is_file()
        else NEUTRAL_I2I_BOARD_TEMPLATE
    )
    refs = gifford_refs()
    return {
        "case_id": "gifford",
        "case_name": "有参考图 · 上传生成",
        "path_type": "A · I2I",
        "brief": brief,
        "board_prompt_template": board,
        "ref_paths": refs,
        "ref_urls": [f"/api/assets/gifford/{Path(p).name}" for p in refs],
    }


def joy_ip(scheme_dir: Path, scheme_key: str) -> Dict[str, Any]:
    char_brief = _read_json(scheme_dir / "character-brief.json")
    concept = _read_json(scheme_dir / "concept-brief.json")
    board_path = scheme_dir / "board_prompt.txt"
    board = board_path.read_text(encoding="utf-8") if board_path.exists() else ""
    hero_png = scheme_dir / "preview.png"
    return {
        "scheme_key": scheme_key,
        "host_name": char_brief.get("host_name", concept.get("host_name")),
        "concept": concept,
        "brief": char_brief,
        "board_prompt_template": board,
        "golden_preview": str(hero_png) if hero_png.exists() else None,
    }


def joyprotyn_pack() -> Dict[str, Any]:
    a = joy_ip(C.JOY_A, "A")
    b = joy_ip(C.JOY_B, "B")
    return {
        "case_id": "joyprotyn",
        "case_name": "无参考图 · 从商品构思",
        "path_type": "B · T2I",
        "brand": "商品品牌",
        "ips": [a, b],
    }


def sanitize_image_prompt(text: str) -> str:
    """成图脱敏：替换内部案例 / 真实品牌名，并追加禁止渲染品牌名的硬约束。

    覆盖 board 模板、brief 注入文本与商品上下文，确保交付图（含顶栏 info bar、
    商品包装）不出现 MINISO / Gifford / Joyprotyn 等内部名。
    """
    if not text:
        return text
    for bad, good in C.IMAGE_PROMPT_SANITIZE:
        text = text.replace(bad, good)
    if C.IMAGE_PROMPT_BRAND_GUARD.strip() not in text:
        text += C.IMAGE_PROMPT_BRAND_GUARD
    return text


def compose_persona_block(selections: List[Dict[str, Any]]) -> str:
    """把商家的「角色版定制」结果拼成生图英文指令。

    selections: [{"dim": "action", "values": ["wave","tilt"], "custom": ["托腮"]}, ...]
      （1–2 个维度；每维度可多值 + 自定义，不限数量）。
    共用模块（五视图+细节图）始终产出；被选中的维度作为个性化重点面板。
    """
    dim_map = {d["id"]: d for d in C.PERSONA_DIMENSIONS}
    picks: List[str] = []
    for sel in selections or []:
        dim = dim_map.get(sel.get("dim"))
        if not dim:
            continue
        parts: List[str] = []
        for vid in sel.get("values") or []:
            opt = next((o for o in dim["options"] if o["id"] == vid), None)
            if opt:
                parts.append(opt["en"])
        for c in sel.get("custom") or []:
            if isinstance(c, str) and c.strip():
                parts.append(c.strip())
        # 兼容旧单值结构
        if not parts and sel.get("value"):
            opt = next((o for o in dim["options"] if o["id"] == sel["value"]), None)
            if opt:
                parts.append(opt["en"])
        if parts:
            picks.append(f"{dim['label']} = {', '.join(parts)}")
    block = C.PERSONA_COMMON_MODULES["en"]
    if picks:
        block += (
            "PERSONALIZED FOCUS (merchant-selected, feature these prominently in the "
            "personalized panels while keeping identity consistent; when a dimension lists "
            "multiple values, show a variant panel for each): " + "; ".join(picks) + ". "
        )
    return block


# 中性 I2I 版式模板（不含任何具体角色身份；身份从「识图 brief」注入）。
# 解决旧问题：gifford board_prompt.txt 硬编码「棕熊/巫师斗篷/MINISO」→ 换商家会被污染。
NEUTRAL_I2I_BOARD_TEMPLATE = (
    "professional game-quality character reference sheet presentation, clean white or light gray "
    "background, concept art model sheet layout with labeled sections and thin divider lines, "
    "consistent neutral studio lighting across all panels, high detail, sharp focus, production-ready "
    "reference art, vertical portrait composition 9:16 aspect ratio, no watermark, no logo, no UI "
    "mockup, no extra characters, US social-commerce livestream digital host reference board. "
    "IMAGE-TO-IMAGE MODE: exact likeness replication from the attached reference image(s). Preserve the "
    "reference subject identity 1:1 — same silhouette, same colors, same material and texture, same "
    "costume, same accessories, same proportions. Do NOT redesign, beautify, restyle, age-shift, or "
    "invent details absent from the reference. Only change pose, camera angle, or layout as instructed; "
    "identity must remain identical to the input reference. "
    "{IDENTITY_BLOCK}"
    "Complete character reference sheet on one image, vertical 9:16 layout with labeled sections: "
    "TOP info bar with small section labels. "
    "SECTION 1 hero: large full-body main pose matching the reference hero exactly. "
    "SECTION 2 turnaround row: front, side, back, three-quarter — same subject, same proportions. "
    "SECTION 3 expression matrix: Friendly, Surprised, Explaining, Urgent-CTA, Warm-chat — bust portraits same subject. "
    "SECTION 4 gesture matrix: point-to-product, open-palm-present, OK-sign, wave-hi, heart-hands — hands and partial arms. "
    "SECTION 5 detail callouts with leader lines: signature material, costume fabric, accessory anchors. "
    "same subject identity throughout all panels, match reference appearance exactly for shape colors "
    "material costume accessories, US social-commerce livestream host reference sheet "
)


def _collect_anchors(brief: dict) -> List[str]:
    """尽量把 brief 里所有「独特外形特征」字段汇总成锚点清单，避免标志性细节丢失。

    P1-4：Proil Grubby 曾丢触角——根因是只读 visual_anchors，而触角写在
    distinctive_features / appearance 等别名字段里。这里广撒网收集，去重。
    """
    keys = (
        "visual_anchors", "distinctive_features", "signature_details", "signature_features",
        "key_features", "mascot_features", "must_keep", "must_have", "silhouette_anchors",
        "identity_anchors", "hard_constraints",
    )
    out: List[str] = []
    for k in keys:
        v = brief.get(k)
        if isinstance(v, list):
            out.extend(str(x).strip() for x in v if str(x).strip())
        elif isinstance(v, str) and v.strip():
            out.append(v.strip())
    # 去重保序
    seen = set()
    uniq = []
    for a in out:
        if a not in seen:
            seen.add(a)
            uniq.append(a)
    return uniq


def _brief_identity_block(brief: dict) -> str:
    """从「识图 brief」拼出身份锚点段（喂进中性 I2I / T2I 版式模板）。"""
    name = brief.get("host_name_en") or brief.get("host_name") or "the reference subject"
    parts = [f"Subject: {name}. "]
    anchors = _collect_anchors(brief)
    if anchors:
        parts.append(
            "Distinctive identity anchors — EVERY one of these must be preserved and clearly "
            "visible in all views (do NOT drop or simplify any): " + "; ".join(anchors) + ". "
        )
    desc = brief.get("character_description") or brief.get("character_brief_zh") or brief.get("appearance") or ""
    if desc:
        parts.append(str(desc)[:600] + ". ")
    fid = brief.get("fidelity_rules") or []
    if fid:
        parts.append("Fidelity rules: " + "; ".join(str(f) for f in fid) + ". ")
    forb = brief.get("forbidden_directions") or []
    if forb:
        parts.append("Forbidden: " + "; ".join(str(f) for f in forb) + ". ")
    pctx = brief.get("product_intro") or brief.get("product_context_en") or ""
    if pctx:
        parts.append("Product context (US social-commerce live): " + str(pctx)[:300] + ". ")
    return "".join(parts)


def build_i2i_board_prompt(
    brief: dict,
    style_ids: List[str],
    extra: str = "",
    style_prompt_block: str = "",
    persona_block: str = "",
) -> str:
    """有参考图 I2I：中性版式 + 识图 brief 身份注入（参数化，不锁定任何具体 IP）。"""
    template = NEUTRAL_I2I_BOARD_TEMPLATE.replace("{IDENTITY_BLOCK}", _brief_identity_block(brief))
    if style_prompt_block:
        style_note = style_prompt_block
    elif style_ids:
        from . import style_library_service

        style_note = style_library_service.compose_style_prompt(style_ids)
    else:
        style_note = "default studio style"
    delta = f"\n\nStyle direction:\n{style_note}"
    if persona_block:
        delta += f"\n\nCharacter board modules:\n{persona_block}"
    if extra:
        delta += f"\nRevision notes: {extra}"
    return sanitize_image_prompt(template + delta)


# 中性 T2I 版式模板（无参考图·从商品构思）：无具体角色身份，身份从 character-brief 注入。
# 让「从商品构思」流程支持任意提供 character-brief.json 的商家（如 Proil），
# 而不必为每个商家手写 board_prompt.txt。
NEUTRAL_T2I_BOARD_TEMPLATE = (
    "professional game-quality character reference sheet presentation, clean white or light gray "
    "background, concept art model sheet layout with labeled sections and thin divider lines, "
    "consistent neutral studio lighting across all panels, high detail, sharp focus, production-ready "
    "reference art, vertical portrait composition 9:16 aspect ratio, no watermark, no logo, no UI "
    "mockup, no extra characters, US social-commerce livestream digital host reference board. "
    "{IDENTITY_BLOCK}"
    "Complete character reference sheet on one image, vertical 9:16 layout with labeled sections: "
    "TOP info bar with small section labels. "
    "SECTION 1 hero: large full-body main pose. "
    "SECTION 2 turnaround row: front, left, right, back, three-quarter — same subject, same proportions. "
    "SECTION 3 expression matrix: Friendly, Surprised, Explaining, Urgent-CTA, Warm-chat — bust portraits same subject. "
    "SECTION 4 gesture matrix: point-to-product, open-palm-present, OK-sign, wave-hi, heart-hands — hands and partial arms. "
    "SECTION 5 detail callouts with leader lines: signature material, costume, accessory anchors. "
    "consistent character identity throughout all panels, US social-commerce livestream host reference sheet "
)


def build_t2i_board_prompt(
    brief: dict,
    style_ids: List[str],
    extra: str = "",
    style_prompt_block: str = "",
    persona_block: str = "",
) -> str:
    """无参考图 T2I：中性版式 + character-brief 身份注入（通用商家兜底，无需手写模板）。"""
    template = NEUTRAL_T2I_BOARD_TEMPLATE.replace("{IDENTITY_BLOCK}", _brief_identity_block(brief))
    if style_prompt_block:
        style_note = style_prompt_block
    elif style_ids:
        from . import style_library_service

        style_note = style_library_service.compose_style_prompt(style_ids)
    else:
        style_note = "default studio style"
    delta = f"\n\nStyle direction:\n{style_note}"
    if persona_block:
        delta += f"\n\nCharacter board modules:\n{persona_block}"
    if extra:
        delta += f"\nRevision notes: {extra}"
    return sanitize_image_prompt(template + delta)


def proil_pack() -> Dict[str, Any]:
    """Proil（通用商家接入示例）：复用 joy_ip 读方案 brief；无 board_prompt.txt → 走中性 T2I 兜底。"""
    a = joy_ip(C.PROIL_A, "A")
    b = joy_ip(C.PROIL_B, "B")
    return {
        "case_id": "proil",
        "case_name": "无参考图 · 从商品构思",
        "path_type": "B · T2I",
        "brand": "商品品牌",
        "ips": [a, b],
    }


def merchant_pack(merchant: str) -> Dict[str, Any]:
    return proil_pack() if merchant == "proil" else joyprotyn_pack()


def build_board_prompt(
    template: str,
    brief: dict,
    style_ids: List[str],
    extra: str = "",
    style_prompt_block: str = "",
    persona_block: str = "",
) -> str:
    if style_prompt_block:
        style_note = style_prompt_block
    elif style_ids:
        from . import style_library_service

        style_note = style_library_service.compose_style_prompt(style_ids)
    else:
        style_note = "default studio style"
    delta = f"\n\nStyle direction:\n{style_note}"
    if persona_block:
        delta += f"\n\nCharacter board modules:\n{persona_block}"
    if extra:
        delta += f"\nRevision notes: {extra}"
    name = brief.get("host_name") or brief.get("host_name_en", "Avatar")
    desc = brief.get("character_description") or brief.get("character_brief_zh", "")
    product_ctx = brief.get("product_context_en", "")
    if product_ctx:
        delta += f"\nProduct context: {product_ctx}"
    if desc and "character_description" not in template.lower():
        delta += f"\nCharacter notes: {desc[:800]}"
    prompt = template.replace("Character name: 棕绒巫师泰迪熊", f"Character name: {name}").replace(
        "Character name: Clucky Joy", f"Character name: {name}"
    ) + delta
    return sanitize_image_prompt(prompt)


def inject_product_context(ip_brief: dict, products: List[Dict[str, Any]], brand_brief: dict) -> dict:
    """Merge selected SKU hooks into IP brief for T2I."""
    out = dict(ip_brief)
    hooks = brand_brief.get("product_hooks") or []
    for p in products:
        hooks.extend(p.get("selling_points", [])[:2])
    hooks = list(dict.fromkeys(hooks))[:8]
    out["product_context_en"] = "; ".join(hooks)
    out["brand_tone_zh"] = brand_brief.get("brand_tone_zh", "")
    out["selected_products"] = [p.get("name_en") for p in products]
    return out
