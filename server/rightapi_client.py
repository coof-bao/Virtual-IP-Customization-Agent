"""RightAPI configuration and HTTP helpers shared by text and image models."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_BASE_URL = "https://www.rightapi.ai"
DEFAULT_USER_AGENT = "curl/8.7.1"
PROJECT_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
USER_CONFIG_FILE = Path.home() / ".config" / "avatars-studio" / "env"


class RightAPIError(RuntimeError):
    def __init__(self, category: str, message: str, status: Optional[int] = None):
        self.category = category
        self.status = status
        super().__init__(message)


def _parse_env_file(path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.removeprefix("export ").split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def config_value(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    if value:
        return value.strip()
    project_value = _parse_env_file(PROJECT_ENV_FILE).get(name)
    if project_value:
        return project_value.strip()
    return _parse_env_file(USER_CONFIG_FILE).get(name, default).strip()


def api_key() -> str:
    key = config_value("RIGHTAPI_API_KEY")
    if not key:
        raise RightAPIError(
            "auth",
            "RIGHTAPI_API_KEY is not configured; run ./configure.command",
        )
    return key


def base_url() -> str:
    return config_value("RIGHTAPI_BASE_URL", DEFAULT_BASE_URL).rstrip("/")


def request_json(
    method: str,
    url: str,
    *,
    body: Optional[Dict[str, Any]] = None,
    timeout: int = 120,
) -> Dict[str, Any]:
    payload = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key()}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": config_value("RIGHTAPI_USER_AGENT", DEFAULT_USER_AGENT),
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1200]
        raise RightAPIError("http", f"RightAPI HTTP {exc.code}: {detail}", exc.code) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        category = "timeout" if "timed out" in str(reason).lower() else "connection"
        raise RightAPIError(category, f"RightAPI request failed: {reason}") from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RightAPIError("parse", f"RightAPI returned non-JSON data: {raw[:300]!r}") from exc
    if not isinstance(data, dict):
        raise RightAPIError("parse", "RightAPI response is not a JSON object")
    return data


def download(url: str, *, timeout: int = 120) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "image/*",
            "User-Agent": config_value("RIGHTAPI_USER_AGENT", DEFAULT_USER_AGENT),
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        raise RightAPIError("http", f"Image download HTTP {exc.code}", exc.code) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        category = "timeout" if "timed out" in str(reason).lower() else "connection"
        raise RightAPIError(category, f"Image download failed: {reason}") from exc
