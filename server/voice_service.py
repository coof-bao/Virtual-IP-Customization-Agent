"""声音设计 Agent · P1。

链路（全部走公司内网 MaaS Runner，不直连公网 ElevenLabs）：
  1. gpt-5.5 依据已 Save 的角色气质，写「美式英语 + 西语」两版 15s 直播口播 + 音色描述；
  2. elevenlabs-v3-voice_design → 拿到专属 voice_id；
  3. tts(eleven_v3) 用同一 voice_id 合成 en / es 两条 wav。

只读 asset_bus 的 character，只产出 voice 资产；失败抛带类别的 VoiceGenError 供上层透传。
"""
import json
import os
import re
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Callable, Dict, Optional

from . import config as C
from . import llm_gpt55

class VoiceGenError(RuntimeError):
    """配音失败，category ∈ {timeout, gateway, parse, llm}."""

    def __init__(self, category: str, message: str):
        self.category = category
        super().__init__(f"[{category}] {message}")


def _env() -> dict:
    return dict(os.environ)


def _runner(args, timeout: int) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            ["lumen-ai-infra-maas-runner", *args],
            capture_output=True,
            text=True,
            env=_env(),
            timeout=timeout,
        )
    except FileNotFoundError as e:
        raise VoiceGenError("gateway", "MaaS Runner 未安装或不在 PATH") from e
    except subprocess.TimeoutExpired as e:
        raise VoiceGenError("timeout", f"MaaS Runner {timeout}s 超时") from e


def auth_ok() -> bool:
    try:
        r = _runner(["auth", "status"], 40)
        return r.returncode == 0 and '"status": "success"' in (r.stdout or "")
    except VoiceGenError:
        return False


def _find_key(obj, keys) -> Optional[str]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in keys and isinstance(v, str) and v:
                return v
            r = _find_key(v, keys)
            if r:
                return r
    elif isinstance(obj, list):
        for i in obj:
            r = _find_key(i, keys)
            if r:
                return r
    return None


def _parse_stdout(stdout: str) -> dict:
    try:
        return json.loads(stdout)
    except json.JSONDecodeError:
        m = re.search(r"\{", stdout or "")
        if not m:
            return {}
        try:
            return json.loads(stdout[m.start():])
        except json.JSONDecodeError:
            return {}


def _as_text(v) -> str:
    """把 LLM 可能返回的 list/dict/None 归一成纯字符串（voice_design/tts 的 text 必须是 str）。"""
    if v is None:
        return ""
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, (list, tuple)):
        return " ".join(_as_text(x) for x in v if x).strip()
    if isinstance(v, dict):
        return " ".join(_as_text(x) for x in v.values() if x).strip()
    return str(v).strip()


def _newest(dir_: Path, exts) -> Optional[Path]:
    hits = []
    for ext in exts:
        hits.extend(dir_.rglob(f"*{ext}"))
    hits = [p for p in hits if p.is_file()]
    if not hits:
        return None
    return sorted(hits, key=lambda p: p.stat().st_mtime, reverse=True)[0]


def _voice_product_context(brief: dict) -> dict:
    """从角色 brief 里收集可用于带货脚本的商业上下文（series / 品类 / 卖点 / 价格等）。

    I2I 流通常只有角色外观 + series/product_type；joy 流会注入商品简介/卖点/价格。
    有什么用什么，缺价格就不编价格。"""
    def pick(*keys):
        for k in keys:
            v = brief.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
            if isinstance(v, (list, tuple)) and v:
                return [str(x) for x in v if x][:5]
        return None

    ctx = {
        "series": pick("series", "ip_series", "collection"),
        "product_type": pick("product_type", "category", "species"),
        "product_intro": pick("product_intro", "product_summary", "ip_narrative_zh"),
        "selling_points": pick("selling_points", "product_hooks", "livestream_hooks", "hooks"),
        "price": pick("price_usd", "price", "live_price"),
        "brand": pick("brand", "brand_name"),
    }
    return {k: v for k, v in ctx.items() if v}


def build_brief(character: dict) -> Dict:
    """gpt-5.5 写双语口播 + 音色描述。返回 dict（含容错默认值）。"""
    brief = character.get("brief") or {}
    host = character.get("host_name") or brief.get("host_name") or "our host"
    persona = (
        brief.get("character_brief_zh")
        or brief.get("character_brief_en")
        or brief.get("personality")
        or ""
    )
    product_ctx = _voice_product_context(brief)
    want_es = any(t["key"] == "es" for t in C.enabled_voice_tracks())
    fields = {
        "voice_description_en": "1-2 sentence ElevenLabs voice_design description: age, gender, timbre, energy, American-English accent",
        "voice_name": "short ascii id like HostVoice_Name",
        "gender": "female or male",
        "script_en": (
            "~15s (35-45 words) American-English social-commerce LIVE teaser script, "
            "first-person AS the host. MUST follow this selling structure: "
            "(1) a punchy 1-line hook, (2) what makes this plush/collectible IP special "
            "(series/theme, blind-box surprise or collectible appeal if relevant), "
            "(3) a warm call-to-action to tap the cart / join the live. "
            "Do NOT just describe your own looks. Do NOT invent specific prices, "
            "discounts, countdowns or fake platform UI unless a real price is given in context."
        ),
    }
    if want_es:
        fields["script_es"] = "the SAME message localized to natural Latin-American Spanish (~15s)"
    system = (
        "You are a senior US social-commerce live-selling voice director. "
        "Design ONE brand voice for a plush/character livestream host and write a genuine "
        "LIVE-SELLING teaser script (hook + product appeal + CTA) — never a plain appearance "
        "self-introduction. Return STRICT JSON only, no prose."
    )
    user = json.dumps(
        {
            "host_name": host,
            "character_persona": str(persona)[:900],
            "product_context": product_ctx or "no explicit product/price context — sell the collectible/plush appeal generically, do NOT invent prices",
            "platform": "US social-commerce",
            "return_json_fields": fields,
        },
        ensure_ascii=False,
    )
    try:
        raw = llm_gpt55.chat(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            json_mode=True,
            max_tokens=1200,
        )
        data = json.loads(raw)
    except Exception as e:  # noqa: BLE001
        raise VoiceGenError("llm", f"口播文案生成失败：{str(e)[:400]}") from e

    if not isinstance(data, dict):
        raise VoiceGenError("llm", "口播文案返回非 JSON 对象")

    # 归一：LLM 偶尔把脚本/描述返回成 list，voice_design/tts 的 text 必须是 str
    for k in ("voice_description_en", "script_en", "script_es", "voice_name"):
        if k in data:
            data[k] = _as_text(data[k])

    gender = _as_text(data.get("gender") or "female").lower()
    data["gender"] = "male" if gender.startswith("m") else "female"
    safe = re.sub(r"[^A-Za-z0-9]", "", host)[:12] or "AILive"
    if not data.get("voice_name"):
        data["voice_name"] = f"HostVoice_{safe}"
    if not data.get("voice_description_en"):
        data["voice_description_en"] = (
            f"A warm, friendly {data['gender']} American-English livestream host voice for {host}, "
            "upbeat, trustworthy and clear."
        )
    if not data.get("script_en"):
        data["script_en"] = (
            f"Hey friends, it's {host} live with you today! You are going to love today's picks — "
            "limited stock, tap the cart now and let's make it yours!"
        )
    # 西语默认不生成：仅当启用西语轨时才需要 script_es；缺失才回退用英文占位。
    if any(t["key"] == "es" for t in C.enabled_voice_tracks()) and not data.get("script_es"):
        data["script_es"] = data["script_en"]
    return data


def _voice_design(work: Path, brief: dict) -> str:
    work.mkdir(parents=True, exist_ok=True)
    req = {
        "algo_key": C.VOICE_DESIGN_ALGO,
        "req_json": {
            "voice_description": brief["voice_description_en"],
            "text": (brief.get("script_en") or brief["voice_description_en"])[:900],
            "model_name": C.VOICE_DESIGN_MODEL,
            "voice_name": brief["voice_name"],
            "save_voice": True,
            "timeout": 300,
        },
    }
    req_path = work / "voice_design_req.json"
    req_path.write_text(json.dumps(req, ensure_ascii=False, indent=2))
    r = _runner(
        [
            "run", C.VOICE_DESIGN_ALGO, "--mode", "sync",
            "-f", str(req_path), "--download-assets", str(work),
            "--json", "--timeout", str(C.VOICE_RUNNER_TIMEOUT),
        ],
        C.VOICE_RUNNER_TIMEOUT + 60,
    )
    if r.returncode != 0:
        raise VoiceGenError("gateway", (r.stderr or r.stdout or "voice_design failed")[-1200:])
    resp = _parse_stdout(r.stdout)
    vid = _find_key(resp, ("generated_voice_id", "voice_id"))
    if not vid:
        mf = work / "manifest.json"
        if mf.is_file():
            try:
                vid = _find_key(json.loads(mf.read_text()), ("generated_voice_id", "voice_id"))
            except json.JSONDecodeError:
                pass
    if not vid:
        raise VoiceGenError("parse", "voice_design 未返回 voice_id")
    return vid


def _tts(work: Path, voice_id: str, text: str, gender: str, tts_lang: str, out_path: Path) -> float:
    dur_ms = C.VOICE_SAMPLE_SECONDS * 1000
    req = {
        "algo_key": C.VOICE_TTS_ALGO,
        "req_json": {
            "model_name": C.VOICE_TTS_MODEL,
            "lang": tts_lang,
            "gender": gender,
            "voice_id": voice_id,
            "duration": dur_ms,
            "text_list": [{"text": text, "start_time": 0, "end_time": dur_ms}],
        },
    }
    d = work / f"tts_{tts_lang}"
    d.mkdir(parents=True, exist_ok=True)
    req_path = d / "tts_req.json"
    req_path.write_text(json.dumps(req, ensure_ascii=False, indent=2))
    r = _runner(
        [
            "run", C.VOICE_TTS_ALGO, "--mode", "sync",
            "-f", str(req_path), "--download-assets", str(d),
            "--json", "--timeout", str(C.VOICE_RUNNER_TIMEOUT),
        ],
        C.VOICE_RUNNER_TIMEOUT + 60,
    )
    if r.returncode != 0:
        raise VoiceGenError("gateway", (r.stderr or r.stdout or "tts failed")[-1200:])
    audio = _newest(d, (".wav", ".mp3"))
    if not audio:
        raise VoiceGenError("parse", f"TTS({tts_lang}) 未产出音频")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(audio, out_path)
    return _wav_duration(out_path)


def _wav_duration(p: Path) -> Optional[float]:
    if p.suffix.lower() != ".wav":
        return None
    try:
        with wave.open(str(p), "rb") as w:
            fr = w.getframerate() or 1
            return round(w.getnframes() / float(fr), 2)
    except Exception:  # noqa: BLE001
        return None


def run_voice(
    session_dir: Path,
    character: dict,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> Dict:
    """执行完整配音链路。返回 voice 资产 dict（tracks 里的 file 为会话目录下的相对文件名）。"""

    def prog(pct: int, msg: str) -> None:
        if progress_cb:
            progress_cb(pct, msg)

    prog(12, "梳理角色气质，写双语口播文案…")
    brief = build_brief(character)

    work = session_dir / "voice_work"
    prog(38, "为角色设计专属音色…")
    voice_id = _voice_design(work, brief)

    active_tracks = C.enabled_voice_tracks()  # 西语默认关 → 通常只有美式英语一轨
    scripts: Dict[str, str] = {}
    tracks = []
    n = max(len(active_tracks), 1)
    for i, tr in enumerate(active_tracks):
        prog(50 + int(i * (44 / n)), f"合成 {tr['label']} 配音…")
        text = brief.get(f"script_{tr['key']}") or brief.get("script_en", "")
        scripts[tr["key"]] = text
        fname = f"voice_{tr['key']}.wav"
        out = session_dir / fname
        dur = _tts(work, voice_id, text, brief["gender"], tr["tts_lang"], out)
        tracks.append(
            {
                "key": tr["key"],
                "label": tr["label"],
                "lang": tr["tts_lang"],
                "file": fname,
                "script": text,      # 口播脚本回存到轨（商家可见/可改）
                "duration": dur,
            }
        )

    prog(96, "收尾中…")
    return {
        "voice_id": voice_id,
        "voice_name": brief.get("voice_name", ""),
        "gender": brief.get("gender", "female"),
        "tracks": tracks,
        "scripts": scripts,          # 顶层口播脚本字典（回存，供前端展示/编辑）
    }


def resynth_track(session_dir: Path, voice: dict, script: str, key: str = "en") -> Dict:
    """商家改口播脚本后，仅用同一 voice_id 重跑 TTS 合成该语轨（不重设计音色、不重写文案）。

    返回更新后的 voice 资产 dict（复用原文件名，覆盖旧 wav；脚本回存到轨 + 顶层 scripts）。
    """
    text = (script or "").strip()
    if not text:
        raise VoiceGenError("llm", "口播脚本为空，改点内容再合成～")
    voice_id = voice.get("voice_id")
    if not voice_id:
        raise VoiceGenError("parse", "缺 voice_id（这版配音无法只改脚本重合成），请「重做配音」。")
    gender = (voice.get("gender") or "female").lower()
    gender = "male" if gender.startswith("m") else "female"

    tracks = [dict(t) for t in (voice.get("tracks") or [])]
    target = next((t for t in tracks if t.get("key") == key), None)
    if target is None and tracks:
        target = tracks[0]
        key = target.get("key", key)
    tts_lang = (target or {}).get("lang") or "en"
    fname = (target or {}).get("file") or f"voice_{key}.wav"

    work = session_dir / "voice_work"
    out = session_dir / fname
    dur = _tts(work, voice_id, text, gender, tts_lang, out)

    if target is None:
        target = {"key": key, "label": key, "lang": tts_lang}
        tracks.append(target)
    target["file"] = fname
    target["script"] = text
    target["duration"] = dur

    result = dict(voice)
    result["tracks"] = tracks
    sc = dict(result.get("scripts") or {})
    sc[key] = text
    result["scripts"] = sc
    return result
