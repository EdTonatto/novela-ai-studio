#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt
(cd backend && exec .venv/bin/python -m novela) &
backend_pid=$!
trap 'kill "$backend_pid" 2>/dev/null || true' EXIT
cd frontend
npm ci
npm run dev
