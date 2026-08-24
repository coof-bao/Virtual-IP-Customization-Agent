"""Style Registry — single source of truth from 风格库/manifest.json + style-manifest.json."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config as C

STYLE_LIBRARY_ROOT = C.STYLE_LIBRARY_DIR
GLOBAL_MANIFEST = STYLE_LIBRARY_ROOT / "manifest.json"

# Flow: pick 1 from style library (P0 styles shown first).
# 2026-07-14 核心逻辑：两种模式都只选 1 个风格。
FLOW_MAX_SELECT = 1


def _read_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _folder_for(entry: dict) -> Path:
    return STYLE_LIBRARY_ROOT / entry["folder"]


def _cover_image_entry(style: dict) -> Optional[dict]:
    for img in style.get("images") or []:
        if img.get("slot") == "cover_card":
            return img
    images = style.get("images") or []
    return images[0] if images else None


def _image_exists(folder: Path, img: dict) -> bool:
    rel = img.get("rel_path") or img.get("filename")
    if not rel:
        return False
    if "/" in rel:
        return (folder / rel).is_file()
    return (folder / "images" / rel).is_file()


def _preview_url(folder_name: str, img: dict) -> str:
    rel = img.get("rel_path") or f"images/{img.get('filename', '')}"
    return f"/api/style-library/{folder_name}/{rel}"


def _gallery(entry: dict, style: dict, folder: Path) -> List[dict]:
    """该风格全部就绪样例图（封面在前），供弹层「同风格更多样例」预览。"""
    folder_name = entry["folder"]
    cover_slot = None
    cover = _cover_image_entry(style)
    if cover:
        cover_slot = cover.get("slot")
    out: List[dict] = []
    for img in style.get("images") or []:
        if not _image_exists(folder, img):
            continue
        out.append(
            {
                "url": _preview_url(folder_name, img),
                "slot_cn": img.get("slot_cn") or img.get("slot") or "",
                "aspect": img.get("aspect") or "",
                "is_cover": img.get("slot") == cover_slot,
            }
        )
    # 封面排最前
    out.sort(key=lambda x: (0 if x["is_cover"] else 1))
    return out


def _style_status(folder: Path, style: dict) -> str:
    cover = _cover_image_entry(style)
    if cover and _image_exists(folder, cover):
        return "ready"
    return "generating"


def _public_style(entry: dict, style: dict, folder: Path) -> dict:
    folder_name = entry["folder"]
    cover = _cover_image_entry(style)
    status = _style_status(folder, style)
    preview_url = None
    if cover and status == "ready":
        preview_url = _preview_url(folder_name, cover)

    desc_parts = []
    tags = style.get("tags") or []
    if tags:
        desc_parts.append(" · ".join(tags))
    priority = style.get("priority") or entry.get("priority")
    if priority:
        desc_parts.append(priority)

    return {
        "style_id": style.get("id") or entry.get("id"),
        "slug": style.get("slug") or entry.get("slug"),
        "folder": folder_name,
        "name_cn": style.get("name_cn") or entry.get("name_cn"),
        "description": style.get("description") or " · ".join(desc_parts) or style.get("name_cn", ""),
        "tags": tags,
        "priority": priority or "P1",
        "status": status,
        "preview_url": preview_url,
        "gallery": _gallery(entry, style, folder) if status == "ready" else [],
        "image_count": style.get("image_count") or entry.get("image_count", 0),
    }


@lru_cache(maxsize=1)
def _load_all_raw() -> List[tuple]:
    if not GLOBAL_MANIFEST.is_file():
        return []
    root = _read_json(GLOBAL_MANIFEST)
    out: List[tuple] = []
    for entry in root.get("styles") or []:
        folder = _folder_for(entry)
        manifest_path = folder / "style-manifest.json"
        if not manifest_path.is_file():
            continue
        style = _read_json(manifest_path)
        out.append((entry, style, folder))
    return out


def reload_cache() -> None:
    _load_all_raw.cache_clear()


def list_styles(
    q: Optional[str] = None,
    tag: Optional[str] = None,
    style_ids: Optional[List[str]] = None,
) -> List[dict]:
    items = [_public_style(e, s, f) for e, s, f in _load_all_raw()]
    if style_ids:
        wanted = set(style_ids)
        items = [i for i in items if i["style_id"] in wanted]
    if tag:
        items = [i for i in items if tag in (i.get("tags") or [])]
    if q:
        needle = q.strip().lower()
        items = [
            i
            for i in items
            if needle in i["name_cn"].lower()
            or needle in i.get("slug", "").lower()
            or any(needle in t.lower() for t in i.get("tags") or [])
        ]
    # P0 first, then id order
    items.sort(key=lambda x: (0 if x.get("priority") == "P0" else 1, x.get("style_id", "")))
    return items


def get_style(style_id: str) -> Optional[dict]:
    for item in list_styles():
        if item["style_id"] == style_id:
            return item
    return None


def all_tags() -> List[str]:
    from collections import Counter

    counter: Counter = Counter()
    for item in list_styles():
        counter.update(item.get("tags") or [])
    # 高频（可分组）标签在前，其次按名称：让筛选栏优先呈现有意义的分组
    return [t for t, _ in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))]


def style_options_for_flow() -> List[dict]:
    """Chip options for orchestrator — same registry, flow UI."""
    return [
        {
            "id": s["style_id"],
            "label": s["name_cn"],
            "hint": " · ".join(s.get("tags") or []) or s.get("description", ""),
            "status": s["status"],
            "preview_url": s.get("preview_url"),
            "gallery": s.get("gallery") or [],
        }
        for s in list_styles()
    ]


def style_labels(style_ids: List[str]) -> List[str]:
    m = {s["style_id"]: s["name_cn"] for s in list_styles()}
    return [m.get(i, i) for i in style_ids]


def default_style_for_gifford(brief: Optional[dict] = None) -> Optional[str]:
    """方案B 智能默认：有参考图（1:1 复刻）场景形象已锁定，
    默认选最贴合的「呈现风格」——毛绒玩偶 → 商业绒毛 IP 摄影（GIFFORD_DEFAULT_STYLE_ID）。
    该 style 缺失时回退到第一个可用风格。brief 预留给后续更细的智能匹配。"""
    styles = list_styles()
    if not styles:
        return None
    want = getattr(C, "GIFFORD_DEFAULT_STYLE_ID", "01")
    ready = [s for s in styles if s.get("status") == "ready"]
    for s in ready:
        if s["style_id"] == want:
            return s["style_id"]
    for s in styles:
        if s["style_id"] == want:
            return s["style_id"]
    return (ready or styles)[0]["style_id"]


def _character_prompt_path(folder: Path, style: dict) -> Optional[Path]:
    for img in style.get("images") or []:
        if img.get("slot") == "character" and img.get("prompt_file"):
            return folder / img["prompt_file"]
    for img in style.get("images") or []:
        if img.get("prompt_file"):
            return folder / img["prompt_file"]
    return None


def compose_style_prompt(style_ids: List[str]) -> str:
    """Merge STYLE LOCK blocks from selected styles' character prompts."""
    blocks: List[str] = []
    for entry, style, folder in _load_all_raw():
        sid = style.get("id") or entry.get("id")
        if sid not in style_ids:
            continue
        path = _character_prompt_path(folder, style)
        if not path or not path.is_file():
            name = style.get("name_cn") or entry.get("name_cn", sid)
            blocks.append(f"Style direction: {name}")
            continue
        text = path.read_text(encoding="utf-8").strip()
        first_para = text.split("\n\n")[0] if text else ""
        if first_para.startswith("STYLE LOCK"):
            blocks.append(first_para)
        else:
            blocks.append(text[:600])
    return "\n\n".join(blocks)


def api_list_payload(
    q: Optional[str] = None,
    tag: Optional[str] = None,
    tab: str = "all",
    recent_ids: Optional[List[str]] = None,
    favorite_ids: Optional[List[str]] = None,
) -> dict:
    recent_ids = recent_ids or []
    favorite_ids = favorite_ids or []

    if tab == "mine":
        styles = list_styles(style_ids=favorite_ids) if favorite_ids else []
    elif tab == "recent":
        styles = list_styles(style_ids=recent_ids) if recent_ids else []
    else:
        styles = list_styles(q=q, tag=tag)

    return {
        "styles": styles,
        "tags": all_tags(),
        "total": len(styles),
        "tab": tab,
        "flow_max_select": FLOW_MAX_SELECT,
    }
