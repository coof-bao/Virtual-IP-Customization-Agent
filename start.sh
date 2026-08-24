#!/usr/bin/env bash
set -uo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

PYTHON="$ROOT/.venv/bin/python"
if [[ ! -x "$PYTHON" ]]; then
  PYTHON="$(command -v python3 || true)"
fi
if [[ -z "$PYTHON" ]]; then
  echo "未找到 Python 3，请先安装 Python 3.9+。"
  exit 1
fi

if ! "$PYTHON" -c "import fastapi, uvicorn, pydantic, multipart, PIL" >/dev/null 2>&1; then
  echo "Python 依赖尚未安装，请先运行 ./setup.command"
  exit 1
fi

if ! mkdir -p "$ROOT/sessions"; then
  echo "无法创建本地会话目录：$ROOT/sessions"
  exit 1
fi
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8765}"

if ! "$PYTHON" scripts/check_environment.py; then
  exit 1
fi
echo

exec "$PYTHON" - "$HOST" "$PORT" <<'PY'
import socket
import sys

import uvicorn

host, requested_port = sys.argv[1], int(sys.argv[2])
with socket.socket() as sock:
    try:
        sock.bind((host, requested_port))
        port = requested_port
    except OSError:
        sock.bind((host, 0))
        port = sock.getsockname()[1]

print(f"服务端口：{port}（默认 {requested_port}；占用时自动切换）。")
print(f"Avatars Studio 已启动：http://{host}:{port}")
print("按 Control+C 停止服务。", flush=True)
uvicorn.run("server.main:app", host=host, port=port)
PY
