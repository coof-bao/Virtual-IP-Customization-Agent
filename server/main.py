from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import catalog_service, config as C, orchestrator, style_library_service, upload_service

app = FastAPI(title="Avatars Studio Demo", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ActionBody(BaseModel):
    type: str = "quick_reply"
    value: str = ""
    label: str = ""
    chip_id: Optional[str] = None
    product_ids: Optional[List[str]] = None
    action_id: Optional[str] = None
    style_ids: Optional[List[str]] = None
    dim: Optional[str] = None
    text: Optional[str] = None
    overlay: Optional[Dict[str, Any]] = None
    script: Optional[str] = None
    key: Optional[str] = None


@app.post("/api/sessions")
def create_session():
    return orchestrator.create_session()


@app.get("/api/sessions/{sid}")
def get_session(sid: str):
    s = orchestrator.get_session(sid)
    if not s:
        raise HTTPException(404, "session not found")
    return s


@app.post("/api/sessions/{sid}/actions")
def post_action(sid: str, body: ActionBody):
    try:
        if body.type == "style_select":
            return orchestrator.handle_action(
                sid, {"type": "style_select", "style_ids": body.style_ids or []}
            )
        if body.type == "chip_toggle" and body.chip_id:
            return orchestrator.handle_action(sid, {"type": "chip_toggle", "chip_id": body.chip_id})
        if body.type == "product_select":
            return orchestrator.handle_action(
                sid, {"type": "product_select", "product_ids": body.product_ids or []}
            )
        if body.type in ("persona_pick", "persona_dim_toggle", "persona_custom_add", "persona_custom_remove"):
            return orchestrator.handle_action(
                sid,
                {"type": body.type, "dim": body.dim, "value": body.value, "text": body.text},
            )
        if body.type in ("prompt_edit", "prompt_reset"):
            return orchestrator.handle_action(sid, {"type": body.type, "text": body.text})
        if body.type == "overlay_update":
            return orchestrator.handle_action(
                sid,
                {"type": "overlay_update", "overlay": body.overlay or {}, "label": body.label},
            )
        if body.type == "voice_edit":
            return orchestrator.handle_action(
                sid,
                {"type": "voice_edit", "script": body.script or "", "key": body.key or "en", "label": body.label},
            )
        if body.type == "canvas_action":
            return orchestrator.handle_action(
                sid,
                {"type": "canvas_action", "value": body.value or body.action_id, "action_id": body.action_id},
            )
        return orchestrator.handle_action(
            sid,
            {"type": body.type, "value": body.value, "label": body.label},
        )
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/sessions/{sid}/upload")
async def upload_file(
    sid: str,
    file: UploadFile = File(...),
    slot: int = Form(...),
):
    data = await file.read()
    try:
        return orchestrator.handle_upload(sid, slot, file.filename or "upload.jpg", data)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.delete("/api/sessions/{sid}/upload/{slot}")
def delete_upload(sid: str, slot: int):
    try:
        return orchestrator.handle_delete_upload(sid, slot)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/sessions/{sid}/uploads/{slot}")
def get_upload(sid: str, slot: int):
    path = upload_service.slot_path(sid, slot)
    if not path.is_file():
        raise HTTPException(404, "upload not found")
    return FileResponse(path, media_type="image/jpeg")


@app.get("/api/products/joyprotyn")
def joy_products():
    return {"brand": catalog_service.brand_meta(), "products": catalog_service.list_products()}


@app.get("/api/sessions/{sid}/files/{name}")
def get_session_file(sid: str, name: str):
    path = C.SESSIONS_DIR / sid / name
    if not path.is_file():
        raise HTTPException(404, "file not found")
    return FileResponse(path, media_type="image/png")


@app.get("/api/sessions/{sid}/audio/{name}")
def get_session_audio(sid: str, name: str):
    # 声音设计产出的双语口播（wav/mp3）；仅本机会话目录，非公网。
    path = C.SESSIONS_DIR / sid / name
    if not path.is_file():
        raise HTTPException(404, "audio not found")
    media = "audio/wav" if name.lower().endswith(".wav") else "audio/mpeg"
    return FileResponse(path, media_type=media)


@app.get("/api/sessions/{sid}/video/{name}")
def get_session_video(sid: str, name: str):
    # 样例视频（mp4）；仅本机会话目录，非公网。
    path = C.SESSIONS_DIR / sid / name
    if not path.is_file():
        raise HTTPException(404, "video not found")
    return FileResponse(path, media_type="video/mp4")


@app.get("/api/assets/joy/products/{pid}.jpg")
def joy_product_image(pid: str):
    for p in catalog_service.list_products():
        if p["product_id"] == pid and p.get("image_path"):
            path = Path(p["image_path"])
            if path.is_file():
                return FileResponse(path, media_type="image/jpeg")
    raise HTTPException(404, "product image not found")


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "agent_display": C.AGENT_DISPLAY_NAME,
        "painter_display": C.PAINTER_DISPLAY_NAME,
        "model_dialogue": C.AGENT_INTERNAL_MODEL,
        "model_image": C.IMAGE_INTERNAL_MODEL,
        # AI LIVE 召唤层 · P0 骨架
        "agents_enabled": getattr(C, "AGENTS_ENABLED", False),
        "host_display": getattr(C, "HOST_DISPLAY_NAME", C.AGENT_DISPLAY_NAME),
        "model_video": getattr(C, "VIDEO_MODEL", ""),
        "character_agent": getattr(C, "CHARACTER_AGENT", {}),
        "agent_registry": [
            {
                "key": k,
                "display": v.get("display"),
                "icon": v.get("icon", ""),
                "desc": v.get("desc", ""),
                "depends": v.get("depends", []),
            }
            for k, v in getattr(C, "AGENT_REGISTRY", {}).items()
        ],
        "version": "1.0.0-production",
    }


@app.get("/api/styles")
def list_styles(q: str = "", tag: str = "", tab: str = "all"):
    return style_library_service.api_list_payload(q=q or None, tag=tag or None, tab=tab)


@app.get("/api/styles/{style_id}")
def get_style(style_id: str):
    item = style_library_service.get_style(style_id)
    if not item:
        raise HTTPException(404, "style not found")
    return item


static = C.STATIC_DIR
style_lib = C.STYLE_LIBRARY_DIR
if style_lib.is_dir():
    app.mount("/api/style-library", StaticFiles(directory=str(style_lib)), name="style-library")
if static.is_dir():
    app.mount("/", StaticFiles(directory=str(static), html=True), name="static")
