"""直播贴片 Agent · P2。

角色 + 商品 → gpt-image-2 出两张图：
  1. 背景整屏（T2I，9:16）：贴合角色气质的空场直播间背景，无人物/无商品/无文字；
  2. 前景商品贴片（I2I，以商品主图为参考）：商品置于纯品红底 → ffmpeg colorkey 抠像成透明 PNG。

只读 asset_bus 的 character / product，只产出 plate 资产；提示词由 gpt-5.5 统一撰写，
出图复用角色设计同一条 gpt-image-2 链路（image_gen）。失败抛 PlateGenError 供上层透传。
"""
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import config as C
from . import image_gen
from . import llm_gpt55


class PlateGenError(RuntimeError):
    """贴片失败，category ∈ {llm, image, chromakey, input}."""

    def __init__(self, category: str, message: str):
        self.category = category
        super().__init__(f"[{category}] {message}")


def _ffmpeg_bin() -> str:
    for cand in (
        os.environ.get("FFMPEG"),
        os.path.expanduser("~/.local/bin/ffmpeg"),
    ):
        if cand and Path(cand).is_file():
            return cand
    return "ffmpeg"


def _as_text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, (list, tuple)):
        return " ".join(_as_text(x) for x in v if x).strip()
    if isinstance(v, dict):
        return " ".join(_as_text(x) for x in v.values() if x).strip()
    return str(v).strip()


def build_brief(character: dict, products: List[dict]) -> Dict:
    """gpt-5.5 依据角色气质 + 主推商品，写背景/前景两条英文出图提示词。"""
    brief = character.get("brief") or {}
    host = character.get("host_name") or brief.get("host_name") or "the host"
    persona = (
        brief.get("character_brief_zh")
        or brief.get("character_brief_en")
        or brief.get("appearance")
        or ""
    )
    primary = products[0] if products else {}
    system = (
        "You are an art director for US social-commerce livestream stage design. "
        "Write TWO English image-generation prompts for a 9:16 vertical livestream. Return STRICT JSON only."
    )
    user = json.dumps(
        {
            "host_name": host,
            "host_persona": str(persona)[:900],
            "primary_product": {
                "name": primary.get("name_en", ""),
                "selling_points": primary.get("selling_points", [])[:3],
            },
            "return_json_fields": {
                "background_prompt": (
                    "Full-frame 9:16 vertical social-commerce livestream BACKGROUND set that matches the host's vibe. "
                    "Cozy branded shelf/studio depth, soft bokeh, warm inviting lighting. "
                    "ABSOLUTELY NO people, NO host character, NO product, NO text, NO logo, NO UI overlays."
                ),
                "foreground_prompt": (
                    "The product as a clean floating e-commerce hero cutout, centered, fully opaque, even studio lighting, "
                    "crisp edges, NO cast shadow on the background, NO text/logo/UI. "
                    "Background MUST be a SOLID PURE MAGENTA #FF00FF flat color filling the whole frame."
                ),
            },
        },
        ensure_ascii=False,
    )
    try:
        raw = llm_gpt55.chat(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            json_mode=True,
            max_tokens=900,
        )
        data = json.loads(raw)
    except Exception as e:  # noqa: BLE001
        raise PlateGenError("llm", f"贴片提示词生成失败：{str(e)[:400]}") from e

    if not isinstance(data, dict):
        raise PlateGenError("llm", "贴片提示词返回非 JSON 对象")

    bg = _as_text(data.get("background_prompt"))
    fg = _as_text(data.get("foreground_prompt"))
    if not bg:
        bg = (
            f"Full-frame 9:16 vertical social-commerce livestream background set matching {host}'s cozy playful vibe, "
            "branded shelf and soft bokeh depth, warm inviting lighting, no people, no product, no text, no logo, no UI."
        )
    # 强约束品红底（无论 LLM 怎么写，都补一句，确保可抠像）
    fg_lock = (
        " The background is a SOLID PURE MAGENTA (#FF00FF) flat chroma color filling the entire frame, "
        "product fully opaque, no shadow cast onto the magenta, no text, no logo, no UI."
    )
    if not fg:
        pname = primary.get("name_en", "the product")
        fg = f"A clean floating e-commerce hero cutout of {pname}, centered, even studio lighting, crisp edges."
    fg = fg + fg_lock
    return {"background_prompt": bg, "foreground_prompt": fg}


def _chromakey_to_png(src: Path, out: Path) -> None:
    """把品红底前景抠成透明 PNG（colorkey + rgba）。"""
    out.parent.mkdir(parents=True, exist_ok=True)
    vf = (
        f"colorkey={C.PLATE_CHROMA_HEX}:{C.PLATE_COLORKEY_SIMILARITY}:{C.PLATE_COLORKEY_BLEND},"
        "format=rgba"
    )
    cmd = [_ffmpeg_bin(), "-y", "-i", str(src), "-vf", vf, str(out)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except FileNotFoundError as e:
        raise PlateGenError("chromakey", "ffmpeg 未找到") from e
    except subprocess.TimeoutExpired as e:
        raise PlateGenError("chromakey", "ffmpeg 抠像超时") from e
    if r.returncode != 0 or not out.is_file():
        raise PlateGenError("chromakey", (r.stderr or "ffmpeg colorkey failed")[-800:])


def run_plate(
    session_dir: Path,
    character: dict,
    products: List[dict],
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> Dict:
    """执行贴片链路。返回 plate 资产 dict（file 为会话目录下相对文件名）。

    P0-2：无商品时降级为「仅背景」——始终可交付（I2I 流程无商品接入也能出直播背景）；
    有商品才追加透明前景贴片。背景与前景两张图并行出，省一半时间。
    """

    def prog(pct: int, msg: str) -> None:
        if progress_cb:
            progress_cb(pct, msg)

    has_product = bool(products)
    prog(10, "梳理角色气质与商品卖点，规划贴片…" if has_product else "梳理角色气质，规划直播背景…")
    brief = build_brief(character, products)

    work = session_dir / "plate_work"
    work.mkdir(parents=True, exist_ok=True)
    bg_out = session_dir / "plate_bg.png"
    fg_raw = work / "fg_chroma.png"

    def _gen_bg() -> None:
        try:
            image_gen.generate(
                brief["background_prompt"], bg_out,
                ref_paths=None, size=C.PLATE_IMAGE_SIZE, quality="high",
            )
        except image_gen.ImageGenError as e:
            raise PlateGenError("image", f"背景出图失败：{str(e)[:400]}") from e

    def _gen_fg() -> None:
        primary = products[0]
        ref = primary.get("image_path")
        ref_paths = [Path(ref)] if ref and Path(ref).is_file() else None
        try:
            image_gen.generate(
                brief["foreground_prompt"], fg_raw,
                ref_paths=ref_paths, size=C.PLATE_IMAGE_SIZE, quality="high",
            )
        except image_gen.ImageGenError as e:
            raise PlateGenError("image", f"前景出图失败：{str(e)[:400]}") from e

    # 背景 + 前景并行出图（前景仅在有商品时）
    prog(30, "并行绘制直播背景与商品前景…" if has_product else "绘制直播间背景…")
    from concurrent.futures import ThreadPoolExecutor

    jobs = {"bg": _gen_bg}
    if has_product:
        jobs["fg"] = _gen_fg
    errors: Dict[str, Exception] = {}
    with ThreadPoolExecutor(max_workers=len(jobs)) as ex:
        futs = {name: ex.submit(fn) for name, fn in jobs.items()}
        for name, fut in futs.items():
            try:
                fut.result()
            except Exception as e:  # noqa: BLE001
                errors[name] = e
    if "bg" in errors:  # 背景是硬产物，失败即失败
        raise errors["bg"] if isinstance(errors["bg"], PlateGenError) else PlateGenError("image", str(errors["bg"])[:400])

    result: Dict = {
        "background": {"file": bg_out.name},
        "foreground": None,
        "product_ids": [p.get("product_id", "") for p in products],
        "background_only": not has_product,
    }

    if has_product and "fg" not in errors:
        # ffmpeg 抠像 → 透明 PNG
        prog(82, "抠像去底，生成透明前景贴片…")
        fg_out = session_dir / "plate_fg.png"
        _chromakey_to_png(fg_raw, fg_out)
        primary = products[0]
        result["foreground"] = {
            "file": fg_out.name,
            "product_id": primary.get("product_id", ""),
            "product_name": primary.get("name_en", ""),
        }
    elif has_product and "fg" in errors:
        # 前景失败但背景成功 → 降级为仅背景，不整体失败（背景仍可交付）
        result["background_only"] = True
        result["foreground_error"] = str(errors["fg"])[:200]

    prog(96, "收尾中…")
    return result
