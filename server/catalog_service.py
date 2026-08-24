"""商品目录（merchant-aware）：默认 Joyprotyn；可切到 Proil 等通用商家接入适配器。

注：demo 为单会话顺序使用，active merchant 用模块级全局；非并发多租户安全（已在报告标注）。
"""
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config as C

PRODUCTS_JSON = C.JOY_ROOT / "_feishu_export" / "parsed-products.json"

_ACTIVE = {"merchant": "joyprotyn"}


def set_active(merchant: str) -> None:
    _ACTIVE["merchant"] = merchant if merchant in ("joyprotyn", "proil") else "joyprotyn"


def active() -> str:
    return _ACTIVE["merchant"]


def _listing_image(pid: str, folder: str) -> Optional[Path]:
    base = C.JOY_ROOT / folder
    candidates = [
        base / "images" / "product_listing.jpeg",
        base / "product_listing.jpeg",
        base / "product_listing.jpg",
    ]
    for p in candidates:
        if p.is_file():
            return p
    return None


def _proil_products() -> List[Dict[str, Any]]:
    """Proil 商品接入适配器：consolidated_product.json → 统一 product 结构。

    验证「通用商家 onboarding」：只有商品元数据、无本地商品图（前景走文本生成兜底）。
    """
    try:
        d = json.loads(C.PROIL_CONSOLIDATED.read_text(encoding="utf-8"))
    except Exception:
        return []
    pm = d.get("productmeta", {}) or {}
    pid = str(d.get("product_id") or pm.get("product_id") or "")
    title = (pm.get("title") or "").strip()
    name_en = " ".join(title.split())[:80] if title else "ProilGrubs Dried BSF Larvae"
    tags = [t for t in (pm.get("tag_list") or []) if isinstance(t, str)][:5]
    points = tags or [
        "Non-GMO dried black soldier fly larvae",
        "High protein & high calcium poultry treat",
        "Backyard chicken best seller (5/10/11 lb)",
    ]
    return [
        {
            "product_id": pid or "1732119378224845346",
            "name_en": name_en,
            "name_zh": "ProilGrubs 天然黑水虻幼虫鸡零食",
            "sku": "PROILGRUBS",
            "folder": "",
            "selling_points": points,
            "audience": "US backyard chicken keepers",
            "image_url": None,
            "image_path": None,
        }
    ]


def list_products() -> List[Dict[str, Any]]:
    if _ACTIVE["merchant"] == "proil":
        return _proil_products()
    data = json.loads(PRODUCTS_JSON.read_text(encoding="utf-8"))
    out: List[Dict[str, Any]] = []
    for p in data.get("products", []):
        pid = p.get("pid") or str(p.get("id", ""))
        folder = p.get("folder", "")
        img = _listing_image(pid, folder)
        points = [sp.get("point", "") for sp in p.get("selling_points", []) if sp.get("point")]
        out.append(
            {
                "product_id": pid,
                "name_en": p.get("name_en", ""),
                "name_zh": p.get("name_zh", ""),
                "sku": p.get("sku", ""),
                "folder": folder,
                "selling_points": points,
                "audience": p.get("audience", ""),
                "image_url": f"/api/assets/joy/products/{pid}.jpg" if img else None,
                "image_path": str(img) if img else None,
            }
        )
    return out


def get_products_by_ids(ids: List[str]) -> List[Dict[str, Any]]:
    m = {p["product_id"]: p for p in list_products()}
    return [m[i] for i in ids if i in m]


def brand_meta() -> Dict[str, Any]:
    data = json.loads(PRODUCTS_JSON.read_text(encoding="utf-8"))
    return data.get("brand", {})
