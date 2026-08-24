#!/usr/bin/env python3
"""HTTP smoke test for the packaged application."""

from __future__ import annotations

import argparse
import io
import json
import time
import urllib.request
import uuid

from PIL import Image


def request(base: str, path: str, method: str = "GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        base.rstrip("/") + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=20) as response:
        return response.status, json.loads(response.read())


def new_mode(base: str, value: str):
    status, session = request(base, "/api/sessions", "POST")
    assert status == 200
    sid = session["session_id"]
    status, state = request(
        base,
        f"/api/sessions/{sid}/actions",
        "POST",
        {"type": "quick_reply", "value": value},
    )
    assert status == 200
    return sid, state


def upload_sample(base: str, sid: str, slot: int):
    image = Image.new("RGB", (24, 24), (160 + slot * 20, 120, 80))
    image_data = io.BytesIO()
    image.save(image_data, format="JPEG")
    boundary = f"----avatars-{uuid.uuid4().hex}"
    chunks = [
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="slot"\r\n\r\n'
        f"{slot}\r\n",
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="slot-{slot}.jpg"\r\n'
        "Content-Type: image/jpeg\r\n\r\n",
    ]
    body = chunks[0].encode() + chunks[1].encode() + image_data.getvalue()
    body += f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        base.rstrip("/") + f"/api/sessions/{sid}/upload",
        data=body,
        method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.loads(response.read())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8765")
    args = parser.parse_args()

    _, health = request(args.base, "/api/health")
    assert health["ok"] is True

    _, styles = request(args.base, "/api/styles")
    assert styles["total"] >= 12
    assert all(item.get("preview_url") for item in styles["styles"])

    reference_sid, reference = new_mode(args.base, "case_gifford")
    assert reference["stage"] == "gifford_upload"
    for slot in range(3):
        reference = upload_sample(args.base, reference_sid, slot)
    deadline = time.time() + 90
    while reference["stage"] == "gifford_analyzing" and time.time() < deadline:
        time.sleep(0.5)
        _, reference = request(args.base, f"/api/sessions/{reference_sid}")
    assert reference["stage"] == "gifford_persona"
    assert reference["canvas"]["brief"]

    product_sid, product = new_mode(args.base, "case_joy")
    assert product["stage"] == "joy_product_pick"
    assert len(product["canvas"]["products"]) == 3
    assert all(item.get("image_url") for item in product["canvas"]["products"])
    product_id = product["canvas"]["products"][0]["product_id"]
    _, product = request(
        args.base,
        f"/api/sessions/{product_sid}/actions",
        "POST",
        {"type": "product_select", "product_ids": [product_id]},
    )
    _, product = request(
        args.base,
        f"/api/sessions/{product_sid}/actions",
        "POST",
        {"type": "canvas_action", "action_id": "confirm_products"},
    )
    assert product["stage"] == "joy_dual_ip"
    assert len(product["canvas"]["ips"]) == 2

    print(
        "SMOKE OK:",
        f"version={health['version']}",
        f"styles={styles['total']}",
        "modes=2",
        "products=3",
        "upload_fallback=ok",
        "character_options=2",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
