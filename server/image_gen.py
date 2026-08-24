"""gpt-image-2 through RightAPI's asynchronous OpenAI Images interface."""

from __future__ import annotations

import base64
import binascii
import io
import json
import re
import struct
import time
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import unquote_to_bytes

from PIL import Image, ImageOps

from . import config as C
from . import rightapi_client as rightapi


class ImageGenError(RuntimeError):
    """Image generation failure with a stable category for UI error mapping."""

    def __init__(self, category: str, message: str):
        self.category = category
        super().__init__(f"[{category}] {message}")


def prewarm() -> None:
    """Validate local configuration without making a billable model request."""
    try:
        rightapi.api_key()
    except rightapi.RightAPIError:
        pass


def _img_dims(data: bytes) -> Optional[tuple]:
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            width, height = struct.unpack(">II", data[16:24])
            return int(width), int(height)
        if data[:2] == b"\xff\xd8":
            index, total = 2, len(data)
            sof = {
                0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
            }
            while index + 4 < total:
                if data[index] != 0xFF:
                    index += 1
                    continue
                marker = data[index + 1]
                index += 2
                if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                    continue
                if index + 2 > total:
                    break
                segment = struct.unpack(">H", data[index:index + 2])[0]
                if marker in sof and index + 7 <= total:
                    height, width = struct.unpack(">HH", data[index + 3:index + 7])
                    return int(width), int(height)
                index += segment
    except Exception:
        pass
    return None


def _encode_ref(path: Path) -> str:
    raw = path.read_bytes()
    dims = _img_dims(raw)
    if dims and max(dims) <= C.REF_MAX_DIM and path.suffix.lower() in (".jpg", ".jpeg"):
        data = raw
    else:
        try:
            with Image.open(io.BytesIO(raw)) as image:
                image = ImageOps.exif_transpose(image).convert("RGB")
                image.thumbnail((C.REF_MAX_DIM, C.REF_MAX_DIM), Image.Resampling.LANCZOS)
                output = io.BytesIO()
                image.save(
                    output,
                    format="JPEG",
                    quality=C.REF_JPEG_QUALITY,
                    optimize=True,
                )
                data = output.getvalue()
        except Exception:
            data = raw
    return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")


def _decode_data_url(value: str) -> bytes:
    header, separator, payload = value.partition(",")
    if not separator:
        raise ImageGenError("parse", "Malformed image data URL")
    if ";base64" in header:
        return _decode_base64(payload)
    return unquote_to_bytes(payload)


def _decode_base64(value: str) -> bytes:
    try:
        return base64.b64decode(value)
    except (binascii.Error, ValueError) as exc:
        raise ImageGenError("parse", "Malformed base64 image result") from exc


def _download_result(url: str) -> bytes:
    try:
        return rightapi.download(url)
    except rightapi.RightAPIError as exc:
        raise ImageGenError(exc.category, str(exc)) from exc


def _find_result(data: Dict) -> Optional[bytes]:
    for item in data.get("data") or []:
        if not isinstance(item, dict):
            continue
        encoded = item.get("b64_json") or item.get("base64")
        if isinstance(encoded, str) and encoded:
            return _decode_base64(encoded)
        url = item.get("url")
        if isinstance(url, str) and url:
            return _decode_data_url(url) if url.startswith("data:") else _download_result(url)

    for candidate in data.get("candidates") or []:
        content = candidate.get("content") if isinstance(candidate, dict) else None
        for part in (content or {}).get("parts") or []:
            if not isinstance(part, dict):
                continue
            inline = part.get("inlineData") or part.get("inline_data") or {}
            encoded = inline.get("data") if isinstance(inline, dict) else None
            if isinstance(encoded, str) and encoded:
                return _decode_base64(encoded)
            text = part.get("text")
            if isinstance(text, str):
                match = re.search(r"https?://\S+", text)
                if match:
                    return _download_result(match.group(0).rstrip(".,)"))
    return None


def _request(method: str, url: str, body: Optional[Dict] = None, timeout: int = 120) -> Dict:
    try:
        return rightapi.request_json(method, url, body=body, timeout=timeout)
    except rightapi.RightAPIError as exc:
        raise ImageGenError(exc.category, str(exc)) from exc


def _submit(prompt: str, ref_paths: Optional[List[Path]], size: str) -> Dict:
    body: Dict = {
        "model": rightapi.config_value("RIGHTAPI_IMAGE_MODEL", "gpt-image-2"),
        "prompt": prompt,
        "n": 1,
        "size": size,
        "async": True,
    }
    if ref_paths:
        body["image"] = [_encode_ref(path) for path in ref_paths if path.is_file()]
    return _request(
        "POST",
        rightapi.base_url() + "/draw/v1/images/generations",
        body,
        timeout=60,
    )


def _poll(task_id: str) -> bytes:
    deadline = time.monotonic() + C.IMAGE_HTTP_TIMEOUT
    url = rightapi.base_url() + f"/v1/tasks/{task_id}"
    while time.monotonic() < deadline:
        data = _request("GET", url, timeout=60)
        result = _find_result(data)
        if result:
            return result
        status = str(data.get("status") or "").lower()
        if status == "failed":
            error = data.get("error") or {}
            message = error.get("message") if isinstance(error, dict) else str(error)
            raise ImageGenError("gateway", f"Image task failed: {message or 'unknown error'}")
        if status and status not in ("queued", "processing", "in_progress", "pending", "running"):
            raise ImageGenError("parse", f"Unknown image task status: {status}")
        time.sleep(getattr(C, "IMAGE_POLL_INTERVAL", 3))
    raise ImageGenError("timeout", f"Image task exceeded {C.IMAGE_HTTP_TIMEOUT}s")


def _write_image(raw: bytes, out_path: Path) -> int:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with Image.open(io.BytesIO(raw)) as image:
            image = ImageOps.exif_transpose(image)
            image.save(out_path, format="PNG" if out_path.suffix.lower() == ".png" else None)
    except Exception as exc:
        raise ImageGenError("parse", "Generated payload is not a supported image") from exc
    return out_path.stat().st_size


def _is_retryable(error: ImageGenError) -> bool:
    if error.category in ("timeout", "connection"):
        return True
    if error.category == "http":
        match = re.search(r"HTTP (\d+)", str(error))
        if match:
            status = int(match.group(1))
            return status == 429 or 500 <= status < 600
    return False


def generate(
    prompt: str,
    out_path: Path,
    *,
    ref_paths: Optional[List[Path]] = None,
    size: str = "1024x1536",
    quality: str = "high",
) -> Dict:
    del quality  # RightAPI uses the selected model and requested output size.
    last_error: Optional[ImageGenError] = None
    for attempt in range(C.IMAGE_MAX_ATTEMPTS):
        if attempt:
            wait = C.IMAGE_RETRY_BACKOFF[min(attempt - 1, len(C.IMAGE_RETRY_BACKOFF) - 1)]
            time.sleep(wait)
        try:
            submitted = _submit(prompt, ref_paths, size)
            raw = _find_result(submitted)
            if not raw:
                task_id = submitted.get("task_id")
                if not isinstance(task_id, str) or not task_id:
                    raise ImageGenError(
                        "parse",
                        f"RightAPI image response has no task_id: {json.dumps(submitted)[:400]}",
                    )
                raw = _poll(task_id)
            output_bytes = _write_image(raw, out_path)
            return {
                "path": str(out_path),
                "bytes": output_bytes,
                "live": True,
                "model": rightapi.config_value("RIGHTAPI_IMAGE_MODEL", "gpt-image-2"),
                "provider": "rightapi",
                "attempts": attempt + 1,
            }
        except ImageGenError as exc:
            last_error = exc
            if not _is_retryable(exc) or attempt == C.IMAGE_MAX_ATTEMPTS - 1:
                raise
    raise last_error or ImageGenError("gateway", "Unknown image generation failure")
