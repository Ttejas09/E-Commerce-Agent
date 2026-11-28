#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_ROOT"

if [[ -x ".venv/bin/python" ]]; then
  PYTHON_EXE=".venv/bin/python"
else
  PYTHON_EXE="$(command -v python3)"
fi

cleanup() {
  if [[ -n "${BACKEND_PID:-}" ]]; then kill "$BACKEND_PID" 2>/dev/null || true; fi
  if [[ -n "${FRONTEND_PID:-}" ]]; then kill "$FRONTEND_PID" 2>/dev/null || true; fi
}
trap cleanup EXIT INT TERM

"$PYTHON_EXE" -m uvicorn api.main:app --host 0.0.0.0 --port 8000 --reload &
BACKEND_PID=$!

(
  cd "$REPO_ROOT/frontend"
  npm run dev -- --host
) &
FRONTEND_PID=$!

echo "Agent backend: http://localhost:8000 (docs: http://localhost:8000/docs)"
echo "Agent frontend: http://localhost:5173"
wait "$BACKEND_PID" "$FRONTEND_PID"
