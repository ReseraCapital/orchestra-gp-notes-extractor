#!/usr/bin/env bash
# Build the UI into app/frontend/dist; `gp-notes serve` then serves it on :8765.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../frontend"
npm ci
npm run build
