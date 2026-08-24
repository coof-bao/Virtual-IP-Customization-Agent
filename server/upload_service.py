"""User upload handling — exactly 3 reference images for Gifford I2I."""
import hashlib
import io
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from PIL import Image, ImageOps, UnidentifiedImageError

from . import config as C

REQUIRED = 3
MAX_BYTES = 10 * 1024 * 1024
ALLOWED = {".jpg", ".jpeg", ".png", ".heic", ".heif"}


def uploads_dir(sid: str) -> Path:
    d = C.SESSIONS_DIR / sid / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def slot_path(sid: str, slot: int) -> Path:
    return uploads_dir(sid) / f"slot_{slot}.jpg"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _to_jpeg(raw: bytes, src_name: str, dest: Path) -> None:
    ext = Path(src_name).suffix.lower()
    if ext in (".jpg", ".jpeg"):
        dest.write_bytes(raw)
        return
    if ext == ".png":
        try:
            with Image.open(io.BytesIO(raw)) as image:
                image = ImageOps.exif_transpose(image)
                if image.mode in ("RGBA", "LA") or (
                    image.mode == "P" and "transparency" in image.info
                ):
                    rgba = image.convert("RGBA")
                    canvas = Image.new("RGB", rgba.size, "white")
                    canvas.paste(rgba, mask=rgba.getchannel("A"))
                    image = canvas
                else:
                    image = image.convert("RGB")
                image.save(dest, format="JPEG", quality=92, optimize=True)
            return
        except (OSError, UnidentifiedImageError) as e:
            raise RuntimeError(f"PNG 转换失败：{e}") from e

    tmp = dest.parent / f".{dest.stem}{ext}"
    tmp.write_bytes(raw)
    try:
        subprocess.run(
            ["sips", "-s", "format", "jpeg", str(tmp), "--out", str(dest)],
            check=True,
            capture_output=True,
            timeout=60,
        )
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        raise RuntimeError(f"HEIC 转换失败，请改用 JPG/PNG：{e}") from e
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def list_slots(sid: str) -> List[Optional[Dict[str, Any]]]:
    out: List[Optional[Dict[str, Any]]] = [None, None, None]
    for i in range(REQUIRED):
        p = slot_path(sid, i)
        if p.is_file():
            data = p.read_bytes()
            out[i] = {
                "slot": i,
                "filename": p.name,
                "sha256": _sha256(data),
                "mime": "image/jpeg",
                "url": f"/api/sessions/{sid}/uploads/{i}",
                "bytes": len(data),
            }
    return out


def count_filled(sid: str) -> int:
    return sum(1 for s in list_slots(sid) if s)


def ref_paths(sid: str) -> List[Path]:
    paths = []
    for i in range(REQUIRED):
        p = slot_path(sid, i)
        if not p.is_file():
            raise ValueError(f"upload slot {i} missing")
        paths.append(p)
    return paths


def ref_urls(sid: str) -> List[str]:
    return [f"/api/sessions/{sid}/uploads/{i}" for i in range(REQUIRED)]


def save_upload(sid: str, slot: int, filename: str, data: bytes) -> Dict[str, Any]:
    if slot < 0 or slot >= REQUIRED:
        raise ValueError("slot must be 0, 1, or 2")
    if len(data) > MAX_BYTES:
        raise ValueError("单张图片不能超过 10MB")
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED:
        raise ValueError("仅支持 JPG / PNG / HEIC")

    dest = slot_path(sid, slot)
    _to_jpeg(data, filename, dest)
    final = dest.read_bytes()
    return {
        "slot": slot,
        "original_name": filename,
        "filename": dest.name,
        "sha256": _sha256(final),
        "mime": "image/jpeg",
        "url": f"/api/sessions/{sid}/uploads/{slot}",
        "bytes": len(final),
    }


def delete_slot(sid: str, slot: int) -> None:
    p = slot_path(sid, slot)
    if p.is_file():
        p.unlink()


def manifest_entries(sid: str) -> List[Dict[str, Any]]:
    entries = []
    for s in list_slots(sid):
        if s:
            entries.append(
                {
                    "slot": s["slot"],
                    "path": str(slot_path(sid, s["slot"])),
                    "sha256": s["sha256"],
                    "mime": s["mime"],
                }
            )
    return entries


def is_complete(sid: str) -> bool:
    return count_filled(sid) == REQUIRED
