"""样例视频 Agent · P3。

角色 + 声音 + 贴片 → 15s 直播预告：
  1. gpt-5.5 依据角色/背景写 seedance 运镜提示词（9:16、自然微动、无字幕/UI/水印、静音）；
  2. seedance-2.0 I2V 异步出静音片（首帧 = 角色形象；背景贴片作参考）；
  3. ffmpeg 把「声音设计」的配音混入静音片（冻结末帧补齐到配音时长）。

视频模型走 MaaS Runner，角色单图走 RightAPI，本机使用 ffmpeg 完成混音与叠层。
"""
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import cases
from . import config as C
from . import image_gen
from . import llm_gpt55

class VideoGenError(RuntimeError):
    """样例视频失败，category ∈ {llm, submit, timeout, download, mux, input}."""

    def __init__(self, category: str, message: str):
        self.category = category
        super().__init__(f"[{category}] {message}")


def _env() -> dict:
    return dict(os.environ)


def _runner(args, timeout: int) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            ["lumen-ai-infra-maas-runner", *args],
            capture_output=True, text=True, env=_env(), timeout=timeout,
        )
    except FileNotFoundError as e:
        raise VideoGenError("submit", "MaaS Runner 未安装或不在 PATH") from e
    except subprocess.TimeoutExpired as e:
        raise VideoGenError("timeout", f"MaaS Runner {timeout}s 超时") from e


def _ffmpeg_bin() -> str:
    for cand in (os.environ.get("FFMPEG"), os.path.expanduser("~/.local/bin/ffmpeg")):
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


def _find_key(obj, keys) -> Optional[str]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in keys and isinstance(v, (str, int)) and str(v):
                return str(v)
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


def build_prompt(character: dict, has_scene: bool = False) -> str:
    """gpt-5.5 写 seedance R2V 直播预告提示词（英文，单段·单主体·留贴字位）。

    方案A（R2V）：参考图给身份/场景，prompt 明确「渲染单个出镜主播、不是设定板/多面板」，
    并预留顶部与下三分之一净空给后期贴「直播预告时间 / CTA」。
    """
    brief = character.get("brief") or {}
    host = character.get("host_name") or brief.get("host_name") or "the host"
    persona = brief.get("character_brief_zh") or brief.get("character_brief_en") or brief.get("appearance") or ""
    scene_note = (
        "Place the host inside the livestream set shown in the scene reference image. "
        if has_scene else
        "Place the host in a cozy, softly-lit social-commerce livestream set with shallow depth of field. "
    )
    base = (
        f"9:16 vertical US social-commerce livestream TEASER of a SINGLE host ({host}), identity taken from the "
        "reference image(s). Render ONE full-body host only — this is a finished livestream shot, NOT a "
        "character spec sheet, NOT a multi-panel model sheet, NO turnaround, NO expression grid, NO labels, "
        "NO divider lines. " + scene_note +
        "Medium shot, host presenting warmly to camera and ACTIVELY SPEAKING: mouth clearly opening and closing "
        "with natural talking motion and visible lip movement, as if narrating a livestream. Add subtle natural "
        "motion: gentle body sway, one small friendly hand gesture toward the product area, soft blink, light "
        "fabric/hair micro-motion. Fixed camera, no cuts, no fast zoom. Clean broadcast lighting, consistent "
        "identity throughout. "
        "ABSOLUTELY NO on-screen text, NO captions, NO countdown, NO price tag, NO platform UI, NO watermark, NO logo. "
        "Compose edge-to-edge to FILL the entire 9:16 frame with the set and the host — NO blank white or black "
        "bands, NO empty margins, NO borders, NO letterbox."
    )
    system = (
        "You are a short-video director for US social-commerce livestream teasers. "
        "Write ONE concise English motion prompt (<=90 words) for a reference-to-video model that composes a NEW "
        "single-host shot from reference images (do NOT describe a spec sheet). Return STRICT JSON only."
    )
    user = json.dumps(
        {
            "host_name": host,
            "host_persona": str(persona)[:800],
            "has_scene_reference": has_scene,
            "return_json_fields": {"video_prompt": base},
        },
        ensure_ascii=False,
    )
    try:
        raw = llm_gpt55.chat(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            json_mode=True, max_tokens=600,
        )
        data = json.loads(raw)
        prompt = _as_text(data.get("video_prompt")) if isinstance(data, dict) else ""
    except Exception:  # noqa: BLE001
        prompt = ""
    if not prompt:
        prompt = base
    # 无论 LLM 怎么改写，都追加硬约束：单主体 + 说话张嘴 + 画满全画幅（不留白）+ 无字幕/UI。
    # 防 LLM 漂成「会动的设定板」/嘴不动/顶部底部留白带。字幕 CTA/倒计时由后期叠层合成，故此处禁止画字。
    guard = (
        " HARD CONSTRAINTS: render ONE single full-body host only — NOT a character spec sheet, "
        "NO multi-panel model sheet, NO turnaround, NO expression grid, NO labels, NO divider lines. "
        "The host is ACTIVELY SPEAKING to camera: mouth clearly opening and closing, natural talking motion, "
        "visible lip movement throughout. "
        "Compose edge-to-edge to FILL the whole 9:16 frame — NO blank white or black bands, NO empty margins, "
        "NO borders, NO letterbox. "
        "NO on-screen text, NO captions, NO countdown, NO price tag, NO platform UI, NO watermark, NO logo. "
        "Do NOT render ANY letters, words, numbers, signage, banners, title cards, product packaging text or "
        "box art — ALL surfaces, walls and props must stay blank and textless (gibberish/fake text is forbidden). "
        "Do NOT include any retail box, blister pack or packaging in frame."
    )
    if "HARD CONSTRAINTS" not in prompt:
        prompt += guard
    return prompt


def make_hero_still(session_dir: Path, board: Optional[Path], character: dict) -> Optional[Path]:
    """从整张角色设定板抠出「单张出镜立绘」（gpt-image-2 I2I，设定板为参考）。

    根治 P0-1：过去把整张多面板设定板当首帧 → 视频成了「会动的设定板」。
    这里先合成一张干净的单主体全身立绘，作为 R2V 参考 / I2V 首帧。失败返回 None（上层兜底）。
    """
    if not board or not board.is_file():
        return None
    brief = character.get("brief") or {}
    host = character.get("host_name") or brief.get("host_name") or "the character"
    prompt = (
        f"Single full-body hero portrait of the EXACT same character ({host}) shown in the reference sheet — "
        "same identity, silhouette, colors, material, costume and accessories 1:1. Standing, facing camera, "
        "friendly livestream-presenter pose. Full body visible head to toe, centered, clean soft neutral studio "
        "background, 9:16 vertical, high detail, sharp focus. This is ONE single character portrait — NOT a "
        "model sheet, NO turnaround, NO multiple views, NO expression grid, NO labels, NO panels, NO divider "
        "lines, NO text, NO watermark, NO logo."
    )
    prompt = cases.sanitize_image_prompt(prompt)
    hero = session_dir / "video_hero.png"
    try:
        image_gen.generate(
            prompt, hero,
            ref_paths=[board], size=("1024x1536" if C.VIDEO_RATIO == "9:16" else C.IMAGE_SIZE),
            quality=C.VIDEO_HERO_QUALITY,
        )
    except Exception:  # noqa: BLE001
        return None
    return hero if hero.is_file() else None


def _hero_marker(session_dir: Path) -> Path:
    return session_dir / "video_hero.json"


def ensure_hero(
    session_dir: Path, board: Optional[Path], character: dict, force: bool = False
) -> Optional[Path]:
    """产出 / 复用单张 hero 立绘。

    性能优化 #1：hero 抠图是一次 gpt-image-2 重调用（~130s）。过去只在样例视频阶段
    同步跑，卡在关键路径。现在 Save 后随 voice/plate 一起后台预抠；这里用「设定板名 +
    mtime」做指纹缓存 —— 同一张设定板已抠过就直接复用，视频阶段几乎零等待。设定板变了
    （改稿/换角色）指纹不匹配 → 自动重抠。
    """
    hero = session_dir / "video_hero.png"
    marker = _hero_marker(session_dir)
    if (
        not force
        and hero.is_file()
        and hero.stat().st_size > 4096
        and board
        and board.is_file()
    ):
        try:
            m = json.loads(marker.read_text())
            if m.get("board") == board.name and abs(
                float(m.get("mtime", 0)) - board.stat().st_mtime
            ) < 1.0:
                return hero
        except Exception:  # noqa: BLE001
            pass
    made = make_hero_still(session_dir, board, character)
    if made and board and board.is_file():
        try:
            marker.write_text(
                json.dumps({"board": board.name, "mtime": board.stat().st_mtime})
            )
        except Exception:  # noqa: BLE001
            pass
    return made


def _submit_seedance(
    work: Path,
    prompt: str,
    refs: Optional[List[Path]] = None,
    first_frame: Optional[Path] = None,
    mode: str = "r2v",
) -> str:
    """提交 seedance。mode=r2v → reference_image 多图合成；mode=i2v → first_frame 单帧驱动。

    注意 schema：first_frame 与 reference_image 互斥，不能同传。
    """
    work.mkdir(parents=True, exist_ok=True)
    req = {
        "algo_key": C.VIDEO_ALGO,
        "req_json": {
            "prompt": prompt,
            "generate_audio": False,
            "ratio": C.VIDEO_RATIO,
            "duration": C.VIDEO_DURATION,
        },
    }
    req_path = work / "seedance_req.json"
    req_path.write_text(json.dumps(req, ensure_ascii=False, indent=2))
    args = [
        "run", C.VIDEO_ALGO, "--mode", "async", "--scenario", C.VIDEO_SCENARIO,
        "-f", str(req_path), "--json",
    ]
    usable = [p for p in (refs or []) if p and Path(p).is_file()][: C.VIDEO_MAX_REFS]
    if mode == "r2v" and usable:
        for p in usable:
            args += ["--asset", f"reference_image=@{p}"]
    elif first_frame and Path(first_frame).is_file():
        args += ["--asset", f"first_frame=@{first_frame}"]
    r = _runner(args, 180)
    if r.returncode != 0:
        raise VideoGenError("submit", (r.stderr or r.stdout or "seedance submit failed")[-1200:])
    resp = _parse_stdout(r.stdout)
    task_id = _find_key(resp, ("task_id", "taskId"))
    if not task_id:
        raise VideoGenError("submit", f"seedance 未返回 task_id：{json.dumps(resp)[:400]}")
    return task_id


def _poll_download(task_id: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    r = _runner(
        [
            "task", "get", task_id, "--wait",
            "--poll-interval", str(C.VIDEO_POLL_INTERVAL),
            "--timeout", str(C.VIDEO_RUNNER_TIMEOUT),
            "--download-assets", str(out_dir), "--json",
        ],
        C.VIDEO_RUNNER_TIMEOUT + 120,
    )
    if r.returncode != 0:
        raise VideoGenError("download", (r.stderr or r.stdout or "seedance task get failed")[-1200:])
    return _pick_video(out_dir)


def _poll_download_with_heartbeat(
    task_id: str, out_dir: Path, prog: Callable[[int, str], None]
) -> Path:
    """seedance 出片阶段最长（5-7min）。用后台线程执行阻塞式 task get，主线程按时间推进
    进度心跳（26→78%），让前端持续看到进展，避免长时间静默停在 26%。仅影响进度显示，
    不改变实际出片逻辑。"""
    result: Dict[str, object] = {}

    def worker():
        try:
            result["video"] = _poll_download(task_id, out_dir)
        except BaseException as e:  # noqa: BLE001
            result["error"] = e

    th = threading.Thread(target=worker, daemon=True)
    th.start()
    # 预估约 300s 出片；心跳每 ~8s 一跳，线性推进到 78% 封顶，出片完成前不到 80%。
    est = 300.0
    t0 = time.time()
    ticks = [
        "生成直播预告样片（约 2-4 分钟）…",
        "AI 正在编排镜头与光影…",
        "渲染角色微动与场景细节…",
        "样片即将出炉…",
    ]
    while th.is_alive():
        th.join(timeout=8)
        if not th.is_alive():
            break
        frac = min((time.time() - t0) / est, 1.0)
        pct = 26 + int(frac * (78 - 26))
        prog(min(pct, 78), ticks[min(int(frac * len(ticks)), len(ticks) - 1)])
    if "error" in result:
        raise result["error"]  # type: ignore[misc]
    return result["video"]  # type: ignore[return-value]


def _pick_video(out_dir: Path) -> Path:
    """seedance 下载物常为 output_0.image（实为 mp4）；按后缀优先 + 体积兜底挑视频。"""
    files = [p for p in out_dir.rglob("*") if p.is_file() and p.suffix.lower() not in (".json", ".txt")]
    if not files:
        raise VideoGenError("download", "seedance 未产出视频文件")
    mp4 = [p for p in files if p.suffix.lower() == ".mp4"]
    if mp4:
        return max(mp4, key=lambda p: p.stat().st_size)
    # 兜底：最大的非 json 文件（output_0.image 等）
    return max(files, key=lambda p: p.stat().st_size)


def _font() -> str:
    """返回可用于 drawtext 的字体路径（优先无空格 .ttf）。"""
    for cand in (getattr(C, "VIDEO_OVERLAY_FONT", ""), getattr(C, "VIDEO_OVERLAY_FONT_FALLBACK", "")):
        if cand and Path(cand).is_file():
            return cand
    return "/System/Library/Fonts/Helvetica.ttc"


def _esc_text(s: str) -> str:
    """转义 drawtext 字面文本（去掉会破坏 filtergraph 的字符）。"""
    s = str(s or "")
    s = s.replace("\\", "").replace("%", "").replace("'", "’")
    s = s.replace(":", "\\:").replace(",", "\\,")
    return s.strip()


def default_overlay(character: dict, plate: Optional[dict] = None) -> dict:
    """从角色/贴片派生一份可编辑叠层默认配置（品牌、CTA、倒计时）。"""
    cfg = dict(getattr(C, "VIDEO_OVERLAY_DEFAULT", {}) or {})
    brief = (character or {}).get("brief") or {}
    if not cfg.get("brand"):
        cfg["brand"] = (
            character.get("host_name") or brief.get("host_name")
            or brief.get("brand") or brief.get("series") or ""
        )
    return cfg


def _overlay_filters(cfg: dict, W: int, H: int) -> List[str]:
    """按叠层配置生成 drawbox/drawtext 滤镜片段列表（作用在已缩放到 W×H 的帧上）。"""
    if not cfg or not cfg.get("show", True):
        return []
    font = _font()
    accent = str(cfg.get("accent") or "0xFF2D55")
    parts: List[str] = []
    # 顶/底半透明压暗条：既承载文字，又顺带盖住 seedance 偶发的顶/底纯色带（白边兜底）。
    parts.append(f"drawbox=x=0:y=0:w={W}:h=150:color=black@0.35:t=fill")
    parts.append(f"drawbox=x=0:y={H-360}:w={W}:h=360:color=black@0.42:t=fill")

    brand = _esc_text(cfg.get("brand"))
    if brand:
        parts.append(
            f"drawtext=fontfile='{font}':text='{brand}':x=48:y=46:fontsize=46:"
            "fontcolor=white:borderw=2:bordercolor=black@0.6"
        )
    cta = _esc_text(cfg.get("cta"))
    if cta:
        parts.append(
            f"drawtext=fontfile='{font}':text='{cta}':x=(w-text_w)/2:y={H-270}:fontsize=62:"
            f"fontcolor=white:borderw=4:bordercolor={accent}@0.95"
        )
    cd = int(cfg.get("countdown_from") or 0)
    if cd > 0:
        label = _esc_text(cfg.get("countdown_label") or "LIVE IN")
        # 剩余秒 rem=max(0,cd-t)；mm=trunc(rem/60)，ss=trunc(mod(rem,60))，d\:2 定宽两位保持不抖。
        mm = "%{eif\\:trunc(max(0\\,CD-t)/60)\\:d\\:2}".replace("CD", str(cd))
        ss = "%{eif\\:trunc(mod(max(0\\,CD-t)\\,60))\\:d\\:2}".replace("CD", str(cd))
        timer = f"{label} {mm}\\:{ss}"
        parts.append(
            f"drawtext=fontfile='{font}':text='{timer}':x=(w-text_w)/2:y={H-165}:fontsize=78:"
            f"fontcolor={accent}:borderw=3:bordercolor=black@0.8"
        )
    return parts


def _build_vchain(overlay: Optional[dict]) -> str:
    """构建视频滤镜链：冻结末帧补齐 → 强制 1080×1920 9:16（increase+crop，不留黑白边）
    → 轻锐化 → 可编辑叠层。返回以 [0:v] 开头、[v] 结尾的 filtergraph 片段。"""
    W = int(getattr(C, "VIDEO_OUT_W", 1080))
    H = int(getattr(C, "VIDEO_OUT_H", 1920))
    chain = [
        "tpad=stop_mode=clone:stop_duration=30",
        f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos",
        f"crop={W}:{H}",
        "unsharp=5:5:0.4:5:5:0.0",
    ]
    if getattr(C, "VIDEO_OVERLAY_ENABLED", False):
        chain += _overlay_filters(overlay or {}, W, H)
    return "[0:v]" + ",".join(chain) + "[v]"


def _mux(silent: Path, voice_wav: Optional[Path], out: Path, overlay: Optional[dict] = None) -> None:
    """成片渲染：强制 1080×1920 9:16 + 叠层合成；有配音则混入（以配音时长为准，末帧冻结补齐）。"""
    out.parent.mkdir(parents=True, exist_ok=True)
    ff = _ffmpeg_bin()
    vchain = _build_vchain(overlay)
    if voice_wav and Path(voice_wav).is_file():
        target = _probe_duration(voice_wav) or C.VIDEO_DURATION
        cmd = [
            ff, "-y", "-i", str(silent), "-i", str(voice_wav),
            "-filter_complex", vchain,
            "-map", "[v]", "-map", "1:a",
            "-t", f"{target:.2f}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            str(out),
        ]
    else:
        target = _probe_duration(silent) or C.VIDEO_DURATION
        cmd = [
            ff, "-y", "-i", str(silent),
            "-filter_complex", vchain,
            "-map", "[v]",
            "-t", f"{target:.2f}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
            "-an", "-movflags", "+faststart",
            str(out),
        ]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        raise VideoGenError("mux", f"ffmpeg 混音失败：{e}") from e
    if r.returncode != 0 or not out.is_file():
        raise VideoGenError("mux", (r.stderr or "ffmpeg mux failed")[-800:])


def _probe_duration(p: Path) -> Optional[float]:
    ff = _ffmpeg_bin()
    try:
        r = subprocess.run([ff, "-i", str(p)], capture_output=True, text=True, timeout=30)
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", r.stderr or "")
        if m:
            h, mnt, s = m.groups()
            return round(int(h) * 3600 + int(mnt) * 60 + float(s), 2)
    except Exception:  # noqa: BLE001
        return None
    return None


def run_video(
    session_dir: Path,
    character: dict,
    voice: Optional[dict],
    plate: Optional[dict] = None,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> Dict:
    """执行样例视频链路（方案A · R2V）。返回 video 资产 dict（file 为会话目录下相对文件名）。

    输入：角色设定板 → 抠单张 hero 立绘；直播贴片背景版作场景参考；
    喂 seedance-2.0 R2V 合成单主体直播预告；ffmpeg 混入 15s 口播（默认美式英语）。
    """

    def prog(pct: int, msg: str) -> None:
        if progress_cb:
            progress_cb(pct, msg)

    work = session_dir / "video_work"

    # 角色设定板（Save 的整张板）
    board = None
    cfile = character.get("file")
    if cfile and (session_dir / cfile).is_file():
        board = session_dir / cfile

    # 背景版（直播贴片的整屏背景）作场景参考
    bg = None
    if plate and isinstance(plate.get("background"), dict):
        bgf = plate["background"].get("file")
        if bgf and (session_dir / bgf).is_file():
            bg = session_dir / bgf

    prog(8, "从设定板抠出单张出镜形象…")
    hero = ensure_hero(session_dir, board, character)  # 复用 Save 后预抠的 hero（命中则秒回）

    prog(18, "构思直播预告运镜…")
    prompt = build_prompt(character, has_scene=bool(bg))

    # R2V 参考栈：hero（身份）+ 背景版（场景）；hero 失败则退用整板做身份参考（R2V 可容忍）。
    ident = hero or board
    refs = [p for p in (ident, bg) if p and Path(p).is_file()]

    prog(26, "生成直播预告样片（约 2-4 分钟）…")
    mode = getattr(C, "VIDEO_MODE", "r2v")
    try:
        if mode == "r2v" and refs:
            task_id = _submit_seedance(work, prompt, refs=refs, mode="r2v")
        else:
            # 无参考 → 纯文生视频；有 hero → I2V（首帧用 hero，绝不用整张设定板）
            task_id = _submit_seedance(work, prompt, first_frame=hero, mode="i2v")
    except VideoGenError:
        # R2V 提交失败 → 兜底 I2V（首帧优先 hero，其次整板，最后纯 T2V）
        ff = hero or board
        task_id = _submit_seedance(work, prompt, first_frame=ff, mode="i2v")
    dl = work / "download"
    raw_video = _poll_download_with_heartbeat(task_id, dl, prog)

    silent = session_dir / "video_silent.mp4"
    shutil.copy2(raw_video, silent)

    # 可编辑叠层默认配置（品牌/CTA/倒计时）——随资产返回，前端可改后重渲染。
    overlay = default_overlay(character, plate)

    result: Dict = {
        "silent": {"file": silent.name},
        "prompt": prompt,
        "task_id": task_id,
        "mode": mode if refs else "i2v",
        "hero_file": hero.name if hero else None,
        "scene_ref": bg.name if bg else None,
        "has_audio": False,
        "audio_lang": None,
        "overlay": overlay,
        "out_size": f"{getattr(C, 'VIDEO_OUT_W', 1080)}x{getattr(C, 'VIDEO_OUT_H', 1920)}",
    }
    voice_wav = None
    if voice and voice.get("tracks"):
        track = next((t for t in voice["tracks"] if t.get("key") == C.VIDEO_AUDIO_TRACK), voice["tracks"][0])
        cand = session_dir / track["file"]
        if cand.is_file():
            voice_wav = cand
            result["audio_lang"] = track.get("label")

    # 无论有无配音，成片都统一走 1080×1920 9:16 + 叠层渲染。
    prog(80, "混入配音 + 合成叠层(1080×1920)…" if voice_wav else "合成叠层(1080×1920)…")
    final = session_dir / "video_final.mp4"
    _mux(silent, voice_wav, final, overlay=overlay)
    result["final"] = {"file": final.name}
    result["has_audio"] = bool(voice_wav)
    result["duration"] = _probe_duration(final)

    prog(96, "收尾中…")
    return result


def remux_overlay(
    session_dir: Path,
    video: dict,
    voice: Optional[dict],
    overlay: dict,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> Dict:
    """叠层秒级重混：改 CTA / 倒计时 / 品牌文字 → 仅复用已有静音片 + 已有配音，
    重跑一次 ffmpeg 合成，不再重跑 seedance（几秒完成）。返回更新后的 video 资产 dict。
    """

    def prog(pct: int, msg: str) -> None:
        if progress_cb:
            progress_cb(pct, msg)

    silent = None
    sf = (video.get("silent") or {}).get("file")
    if sf and (session_dir / sf).is_file():
        silent = session_dir / sf
    if not silent:
        raise VideoGenError("mux", "缺静音样片，无法只重混叠层（请重做样片）")

    voice_wav = None
    if voice and voice.get("tracks"):
        track = next(
            (t for t in voice["tracks"] if t.get("key") == C.VIDEO_AUDIO_TRACK),
            voice["tracks"][0],
        )
        cand = session_dir / track["file"]
        if cand.is_file():
            voice_wav = cand

    prog(40, "按新叠层重新合成成片…")
    final = session_dir / "video_final.mp4"
    _mux(silent, voice_wav, final, overlay=overlay)

    out = dict(video)
    out["overlay"] = overlay
    out["final"] = {"file": final.name}
    out["has_audio"] = bool(voice_wav)
    out["duration"] = _probe_duration(final)
    prog(96, "收尾中…")
    return out
