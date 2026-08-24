"""Session manifest — production audit trail."""
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from . import config as C


def _path(sid: str) -> Path:
    return C.SESSIONS_DIR / sid / "manifest.json"


def load(sid: str) -> Dict[str, Any]:
    p = _path(sid)
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    return {
        "live": True,
        "session_id": sid,
        "case": None,
        "uploads": [],
        "selected_product_ids": [],
        "character_brief": None,
        "brand_brief": None,
        "generations": [],
        "updated_at": None,
    }


def save(sid: str, data: Dict[str, Any]) -> None:
    data["updated_at"] = datetime.now(timezone.utc).isoformat()
    p = _path(sid)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def sync_from_session(session: dict) -> None:
    sid = session["session_id"]
    m = load(sid)
    m["live"] = True
    m["case"] = session.get("case")
    meta = session.get("meta") or {}
    m["uploads"] = meta.get("upload_manifest") or m.get("uploads") or []
    m["selected_product_ids"] = meta.get("selected_product_ids") or []
    pack = session.get("pack") or {}
    if pack.get("brief"):
        m["character_brief"] = pack["brief"]
    if meta.get("brand_brief"):
        m["brand_brief"] = meta["brand_brief"]
    m["generations"] = meta.get("generations") or m.get("generations") or []
    save(sid, m)


def append_generation(sid: str, entry: Dict[str, Any]) -> None:
    m = load(sid)
    m.setdefault("generations", []).append(entry)
    save(sid, m)
