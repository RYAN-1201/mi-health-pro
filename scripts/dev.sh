#!/usr/bin/env bash
# 本地一键启动（Git Bash / macOS / Linux）：API + 同步 worker
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

export MIHP_DATA_DIR="${MIHP_DATA_DIR:-$ROOT/data}"
export MIHP_FRONTEND_DIST="${MIHP_FRONTEND_DIST:-$ROOT/frontend/dist}"
export PYTHONPATH="$ROOT/backend"

PY="$ROOT/.venv/Scripts/python.exe"
[ -x "$PY" ] || PY="$ROOT/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "未找到虚拟环境。先执行："
  echo "  python -m venv .venv"
  echo "  .venv/Scripts/python -m pip install -e 'backend[dev]'   # Windows"
  echo "  .venv/bin/python -m pip install -e 'backend[dev]'       # macOS/Linux"
  exit 1
fi

if [ ! -f "$ROOT/frontend/dist/index.html" ]; then
  echo "构建前端……"
  (cd "$ROOT/frontend" && npm install && npm run build)
fi

PORT="${MIHP_PORT:-8000}"
"$PY" -m uvicorn mihp.main:app --app-dir "$ROOT/backend" --host "${MIHP_HOST:-127.0.0.1}" --port "$PORT" &
API_PID=$!
"$PY" -m mihp.worker &
WORKER_PID=$!

cleanup() {
  kill "$API_PID" "$WORKER_PID" 2>/dev/null || true
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "API      http://localhost:$PORT"
echo "接口文档  http://localhost:$PORT/docs"
echo "MCP      http://localhost:$PORT/mcp"
echo "数据目录  $MIHP_DATA_DIR"
wait
