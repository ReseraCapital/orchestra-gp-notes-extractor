#!/usr/bin/env bash
# Start the backend (:8765) and the Vite dev server (:5180) together.
# Run from anywhere; Ctrl-C stops both.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

PY="$ROOT/.venv/bin/python"
[ -x "$PY" ] || { echo "No .venv found. Run: python3.11 -m venv .venv && .venv/bin/pip install -e '.[app]'"; exit 1; }

"$PY" -m uvicorn app.backend.main:app --port 8765 --reload --reload-dir gp_notes --reload-dir app/backend &
BACKEND=$!
trap 'kill $BACKEND 2>/dev/null || true' EXIT

cd app/frontend
[ -d node_modules ] || npm install
npm run dev
