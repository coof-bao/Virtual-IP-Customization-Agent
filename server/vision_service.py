"""Vision brief from 3 user uploads — GPT5.5 multimodal."""
import base64
import io
import json
from pathlib import Path
from typing import Any, Dict, List

from PIL import Image, ImageOps

from . import config as C, llm_gpt55, upload_service

FALLBACK_BRIEF = C.GIFFORD_BRIEF


def _b64_image(path: Path) -> str:
    """识图前降采样：最长边 ≤ VISION_MAX_DIM、JPEG q≈VISION_JPEG_QUALITY。
    识别外观特征精度足够，payload 降约 5-8 倍；解码失败时回退原图。"""
    try:
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((C.VISION_MAX_DIM, C.VISION_MAX_DIM), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            image.save(out, format="JPEG", quality=C.VISION_JPEG_QUALITY, optimize=True)
            data = out.getvalue()
            if data:
                return base64.b64encode(data).decode()
    except Exception:
        pass
    return base64.b64encode(path.read_bytes()).decode()


def analyze_gifford_uploads(sid: str) -> Dict[str, Any]:
    paths = upload_service.ref_paths(sid)
    content: List[Dict[str, Any]] = [
        {
            "type": "text",
            "text": """你是 IP 玩偶角色分析师。用户上传了 3 张商家参考图（正面/侧面/细节）。
请提取 1:1 外观特征，输出 JSON：
{
  "host_name": "简洁自然、顺口好记的中文角色名（2-5字，像亲切昵称或艺名；不要堆砌外观词、不要叠字、不要把颜色+材质+配饰生硬拼一起，例如「斗篷熊骑士」「可可熊」这类，而不是「墨斗篷棕棕熊」）",
  "host_name_en": "short natural English name (1-3 words)",
  "character_brief_zh": "200-400字中文人设与外观描述，强调毛色、配饰、比例、不可改动点",
  "character_description": "English character sheet summary for image prompt",
  "visual_anchors": ["帽顶", "斗篷", "..."],
  "fidelity_rules": ["保持1:1商品比例", "..."],
  "series": "如参考图/包装上可见系列或 IP 线名（英文，如 'Realm of Oblivion'），看不到则留空",
  "product_type": "品类英文短语（如 'Plush Pendant Blind Box' / 'Collectible Figure'），看不到则留空",
  "brand": "如包装上明确可见的品牌名，看不到则留空（不要臆造）",
  "age_rating": "如包装标注的年龄（如 '15+'），看不到则留空",
  "tagline": "一句可用于直播的卖点/主题短语（英文），可据可见信息合理概括"
}
只输出 JSON，不要 markdown。商业字段(series/product_type/brand/age_rating)只在参考图真实可见时填写，看不到就留空、绝不编造。""",
        }
    ]
    for i, p in enumerate(paths):
        content.append({"type": "text", "text": f"参考图 {i + 1}:"})
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{_b64_image(p)}"},
            }
        )

    try:
        raw = llm_gpt55.chat_vision(content, json_mode=True, max_tokens=1800)
        brief = json.loads(raw)
        brief.setdefault("source", "gpt5.5_vision_uploads")
        brief.setdefault("upload_session", sid)
        return brief
    except Exception:
        fb = json.loads(FALLBACK_BRIEF.read_text(encoding="utf-8"))
        fb["source"] = "fallback_character_brief_json"
        fb["note"] = "GPT5.5 识图暂不可用，使用案例 brief 兜底"
        return fb


def brand_brief_from_products(products: List[Dict[str, Any]]) -> Dict[str, Any]:
    ctx = {
        "brand": "选中商品品牌",
        "products": [
            {
                "id": p["product_id"],
                "name": f"{p.get('name_en')} / {p.get('name_zh')}",
                "selling_points": p.get("selling_points", []),
                "audience": p.get("audience", ""),
            }
            for p in products
        ],
    }
    prompt = f"""商家从商品列表选了 {len(products)} 个主推 SKU，需要从商品构思角色。
上下文：
{json.dumps(ctx, ensure_ascii=False, indent=2)}

输出 JSON（禁止出现双IP、吉福特、Joyprotyn 等内部专名）：
{{
  "brand_tone_zh": "品牌调性 2-3 句",
  "live_strategy_zh": "直播话术方向",
  "product_hooks": ["卖点钩子1", "..."],
  "ip_narrative_zh": "两个角色选项的叙事锚点（谁陪伴 / 谁科普）"
}}"""
    try:
        raw = llm_gpt55.chat(
            [
                {"role": "system", "content": llm_gpt55.SYSTEM},
                {"role": "user", "content": prompt},
            ],
            json_mode=True,
            max_tokens=1200,
        )
        return json.loads(raw)
    except Exception:
        points = []
        for p in products:
            points.extend(p.get("selling_points", [])[:2])
        return {
            "brand_tone_zh": "可信、活泼的家禽营养专家气质",
            "live_strategy_zh": "强调天然高蛋白与养宠成果可视化",
            "product_hooks": points[:5],
            "ip_narrative_zh": "一个陪伴型角色 + 一个营养科普角色，供您选择",
            "source": "fallback",
        }
