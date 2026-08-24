#!/usr/bin/env python3
"""Build a clean, relocatable delivery archive."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "dist"
TOP_LEVEL = "Avatars-Studio-Demo"
MAX_ARCHIVE_BYTES = 100_000_000

ROOT_FILES = {
    "README.md",
    "DEPENDENCIES.md",
    "configure.command",
    "requirements.txt",
    "setup.command",
    "start.command",
    "start.sh",
}
SCRIPT_FILES = {
    "scripts/build_delivery.py",
    "scripts/check_environment.py",
    "scripts/smoke_test.py",
}
TREE_DIRS = {"server", "static", "data"}
EXCLUDED_PARTS = {
    "__pycache__",
    ".DS_Store",
    ".git",
    ".venv",
    "_playwright-qa",
    "_qa",
    "_e2e",
    "_track",
    "_runs",
    "_staging",
    "node_modules",
}
EXCLUDED_PREFIXES = {
    "static/assets/_flame_tmp",
    "static/assets/mode_samples/prod_tmp",
    "static/assets/mode_samples/ref_tmp",
    "static/assets/skill_icons/character",
    "static/assets/skill_icons/plate",
    "static/assets/skill_icons/video",
    "static/assets/skill_icons/voice",
}
EXCLUDED_FILES = {
    ".env",
    "static/_track.js",
    "static/assets/flame.png",
    "static/assets/manifest.json",
}
OPTIONAL_UVICORN_WHEELS = {
    "httptools",
    "pyyaml",
    "uvloop",
    "watchfiles",
    "websockets",
}


def _excluded(relative: Path) -> bool:
    as_posix = relative.as_posix()
    if as_posix in EXCLUDED_FILES:
        return True
    if any(part in EXCLUDED_PARTS for part in relative.parts):
        return True
    if any(as_posix.startswith(prefix + "/") or as_posix == prefix for prefix in EXCLUDED_PREFIXES):
        return True
    return relative.suffix in {".pyc", ".log"}


def source_files(include_wheels: bool, include_project_env: bool = False) -> Iterable[Path]:
    for name in sorted(ROOT_FILES):
        path = ROOT / name
        if not path.is_file():
            raise FileNotFoundError(f"交付文件缺失：{path}")
        yield path

    for name in sorted(SCRIPT_FILES):
        path = ROOT / name
        if not path.is_file():
            raise FileNotFoundError(f"交付脚本缺失：{path}")
        yield path

    for dirname in sorted(TREE_DIRS):
        root = ROOT / dirname
        if not root.is_dir():
            raise FileNotFoundError(f"交付目录缺失：{root}")
        for path in sorted(root.rglob("*")):
            if path.is_file() and not _excluded(path.relative_to(ROOT)):
                yield path

    keep = ROOT / "sessions" / ".gitkeep"
    if keep.is_file():
        yield keep

    if include_project_env:
        project_env = ROOT / ".env"
        if not project_env.is_file():
            raise FileNotFoundError(f"项目密钥文件缺失：{project_env}")
        yield project_env

    if include_wheels:
        wheels = ROOT / "wheels"
        for path in sorted(wheels.glob("*.whl")):
            distribution = path.name.split("-", 1)[0].lower().replace("_", "-")
            if distribution not in OPTIONAL_UVICORN_WHEELS:
                yield path


def _zip_info(arcname: str, executable: bool, private: bool = False) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(arcname, date_time=(2026, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    mode = 0o600 if private else (0o755 if executable else 0o644)
    info.external_attr = (stat.S_IFREG | mode) << 16
    info.create_system = 3
    return info


def build(
    output_dir: Path,
    include_wheels: bool,
    include_project_env: bool = False,
) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    version = datetime.now().strftime("%Y%m%d")
    suffix = "-Review" if include_project_env else ""
    archive = output_dir / f"{TOP_LEVEL}{suffix}-{version}.zip"
    files = list(dict.fromkeys(source_files(include_wheels, include_project_env)))
    records = []

    with zipfile.ZipFile(archive, "w", compresslevel=6) as bundle:
        for path in files:
            relative = path.relative_to(ROOT)
            data = path.read_bytes()
            executable = relative.name.endswith(".command") or relative.name == "start.sh"
            arcname = f"{TOP_LEVEL}/{relative.as_posix()}"
            bundle.writestr(_zip_info(arcname, executable, relative.as_posix() == ".env"), data)
            records.append(
                {
                    "path": relative.as_posix(),
                    "bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            )

        manifest = {
            "product": "Avatars Studio Demo",
            "version": version,
            "built_at": datetime.now(timezone.utc).isoformat(),
            "python": "3.9+",
            "files": records,
            "runtime_data_excluded": True,
            "wheels_included": any(item["path"].startswith("wheels/") for item in records),
            "project_env_included": include_project_env,
        }
        manifest_data = json.dumps(manifest, ensure_ascii=False, indent=2).encode()
        bundle.writestr(
            _zip_info(f"{TOP_LEVEL}/DELIVERY_MANIFEST.json", False),
            manifest_data,
        )
        if include_project_env:
            notice = (
                "# Review Package\n\n"
                "This controlled review archive includes `.env` with an active RightAPI API Key so "
                "the reviewer can test `gpt-5.5` and `gpt-image-2` without extra configuration.\n\n"
                "Do not publish this archive. Delete it after the review and rotate the key if it "
                "leaves the intended review group.\n"
            ).encode()
            bundle.writestr(
                _zip_info(f"{TOP_LEVEL}/REVIEW_PACKAGE.md", False),
                notice,
            )

    archive_bytes = archive.stat().st_size
    if archive_bytes >= MAX_ARCHIVE_BYTES:
        raise RuntimeError(
            f"交付包超过 100 MB 上限：{archive_bytes:,} bytes >= "
            f"{MAX_ARCHIVE_BYTES:,} bytes"
        )

    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    checksum = archive.with_suffix(".zip.sha256")
    checksum.write_text(f"{digest}  {archive.name}\n", encoding="ascii")
    return archive, checksum


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--without-wheels",
        action="store_true",
        help="不打包 wheels 目录中的离线 Python 依赖",
    )
    parser.add_argument(
        "--include-project-env",
        action="store_true",
        help="将项目 .env 一并打入受控审查包；生成文件名带 Review",
    )
    args = parser.parse_args()
    archive, checksum = build(
        args.output.resolve(),
        not args.without_wheels,
        args.include_project_env,
    )
    print(f"交付包：{archive}")
    print(f"SHA256：{checksum}")
    size = archive.stat().st_size
    print(f"大小：{size / 1_000_000:.1f} MB ({size / 1024 / 1024:.1f} MiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
