#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-$(command -v python3 || true)}"
if [[ -z "$PYTHON" ]]; then
  echo "未找到 Python 3，请先安装 Python 3.9+。"
  exit 1
fi

if ! "$PYTHON" - <<'PY'
import sys
raise SystemExit(0 if sys.version_info >= (3, 9) else 1)
PY
then
  echo "Python 版本过低，需要 Python 3.9+。"
  exit 1
fi

if [[ ! -x "$ROOT/.venv/bin/python" ]]; then
  echo "[1/2] 创建本地 Python 环境..."
  "$PYTHON" -m venv "$ROOT/.venv"
else
  echo "[1/2] 复用已有 Python 环境。"
fi

echo "[2/2] 安装 Python 依赖..."
if compgen -G "$ROOT/wheels/*.whl" >/dev/null; then
  if ! "$ROOT/.venv/bin/python" -m pip install \
      --disable-pip-version-check \
      --no-index \
      --find-links "$ROOT/wheels" \
      -r "$ROOT/requirements.txt"; then
    echo "本机 Python 与离线 wheel 不匹配，改用包源安装..."
    "$ROOT/.venv/bin/python" -m pip install \
      --disable-pip-version-check \
      -r "$ROOT/requirements.txt"
  fi
else
  "$ROOT/.venv/bin/python" -m pip install \
    --disable-pip-version-check \
    -r "$ROOT/requirements.txt"
fi

echo
"$ROOT/.venv/bin/python" "$ROOT/scripts/check_environment.py"
echo
if (
  cd "$ROOT"
  "$ROOT/.venv/bin/python" -c "from server.rightapi_client import api_key; api_key()"
) >/dev/null 2>&1; then
  echo "安装完成，模型配置已就绪。运行 ./start.command 启动。"
else
  echo "安装完成。首次使用先运行 ./configure.command，再运行 ./start.command。"
fi
