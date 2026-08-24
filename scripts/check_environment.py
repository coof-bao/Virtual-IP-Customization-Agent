#!/usr/bin/env python3
"""Check local files and optional runtime capabilities without exposing secrets."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[1]


def _has_module(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def _has_rightapi_config() -> bool:
    if os.environ.get("RIGHTAPI_API_KEY"):
        return True
    for path in (
        ROOT / ".env",
        Path.home() / ".config" / "avatars-studio" / "env",
    ):
        if path.is_file() and any(
            line.strip().removeprefix("export ").startswith("RIGHTAPI_API_KEY=")
            for line in path.read_text(encoding="utf-8", errors="ignore").splitlines()
        ):
            return True
    return False


def _maas_auth_ok() -> bool:
    runner = shutil.which("lumen-ai-infra-maas-runner")
    if not runner:
        return False
    try:
        result = subprocess.run(
            [runner, "auth", "status"],
            capture_output=True,
            text=True,
            timeout=45,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and '"authenticated": true' in result.stdout


def _item(key: str, label: str, ok: bool, required: bool, detail: str) -> Dict[str, object]:
    return {
        "key": key,
        "label": label,
        "ok": ok,
        "required": required,
        "detail": detail,
    }


def collect(deep: bool = False) -> Dict[str, object]:
    required_files = [
        ROOT / "static" / "index.html",
        ROOT / "static" / "app.js",
        ROOT / "data" / "gifford" / "character-brief.json",
        ROOT / "data" / "gifford" / "board_prompt.txt",
        ROOT / "data" / "merchants" / "joyprotyn" / "_feishu_export" / "parsed-products.json",
        ROOT / "data" / "merchants" / "joyprotyn" / "schemes" / "clucky_joy" / "character-brief.json",
        ROOT / "data" / "merchants" / "joyprotyn" / "schemes" / "buzz_calci" / "character-brief.json",
        ROOT / "data" / "style_library" / "manifest.json",
    ]
    modules = ["fastapi", "uvicorn", "pydantic", "multipart", "PIL"]
    file_ok = all(path.is_file() for path in required_files)
    modules_ok = all(_has_module(name) for name in modules)
    runner = shutil.which("lumen-ai-infra-maas-runner")
    ffmpeg = shutil.which("ffmpeg") or os.environ.get("FFMPEG")

    checks: List[Dict[str, object]] = [
        _item(
            "python",
            "Python 3.9+",
            sys.version_info >= (3, 9),
            True,
            f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        ),
        _item(
            "python_packages",
            "Python 运行包",
            modules_ok,
            True,
            "已安装" if modules_ok else "运行 setup.command 安装",
        ),
        _item(
            "local_data",
            "内置业务数据",
            file_ok,
            True,
            "商品、角色方案、风格库、静态页面",
        ),
        _item(
            "rightapi",
            "RightAPI 大模型/生图",
            _has_rightapi_config(),
            False,
            "gpt-5.5 + gpt-image-2；缺失时运行 ./configure.command",
        ),
        _item(
            "maas_runner",
            "声音/视频 MaaS Runner",
            bool(runner),
            False,
            "已安装" if runner else "未安装",
        ),
        _item(
            "maas_auth",
            "MaaS 登录态",
            _maas_auth_ok() if deep else bool(runner),
            False,
            "已深度校验" if deep else "使用 --deep 校验登录态",
        ),
        _item(
            "ffmpeg",
            "贴片/视频 ffmpeg",
            bool(ffmpeg),
            False,
            "已安装" if ffmpeg else "macOS: brew install ffmpeg",
        ),
    ]

    capabilities = {
        "base_ui": file_ok and modules_ok and sys.version_info >= (3, 9),
        "dialogue_and_vision": _has_rightapi_config(),
        "image_generation": _has_rightapi_config(),
        "voice": bool(runner) and (_maas_auth_ok() if deep else True),
        "video": bool(runner and ffmpeg) and (_maas_auth_ok() if deep else True),
    }
    return {"checks": checks, "capabilities": capabilities}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--deep", action="store_true", help="校验 MaaS 登录态")
    parser.add_argument("--strict", action="store_true", help="可选能力缺失也返回失败")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args()
    result = collect(deep=args.deep)
    checks = result["checks"]
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("Avatars Studio 环境检查")
        for check in checks:
            status = "OK" if check["ok"] else ("FAIL" if check["required"] else "WARN")
            print(f"[{status:4}] {check['label']}: {check['detail']}")
        ready = [key for key, ok in result["capabilities"].items() if ok]
        print("可用能力: " + ", ".join(ready))

    required_failed = any(not item["ok"] and item["required"] for item in checks)
    optional_failed = any(not item["ok"] and not item["required"] for item in checks)
    if required_failed:
        return 1
    if args.strict and optional_failed:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
