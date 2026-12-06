#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT_DIR"

if [ -f "$ROOT_DIR/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT_DIR/.env"
  set +a
fi

PYTHON_BIN="${PYTHON_BIN:-python3}"
if [ -x "$ROOT_DIR/backend/.venv/bin/python" ]; then
  PYTHON_BIN="$ROOT_DIR/backend/.venv/bin/python"
fi

REGION="${SZZZ_REGION:-cn}"
if [ "$REGION" = "global" ] && [ -d "$ROOT_DIR/frontend/dist-global" ]; then
  export SZZZ_UI_DIR="${SZZZ_UI_DIR:-$ROOT_DIR/frontend/dist-global}"
elif [ -d "$ROOT_DIR/frontend/dist" ]; then
  export SZZZ_UI_DIR="${SZZZ_UI_DIR:-$ROOT_DIR/frontend/dist}"
fi

export SZZZ_HACKATHON_OPEN_DEMO="${SZZZ_HACKATHON_OPEN_DEMO:-1}"
export SZZZ_HOST="${SZZZ_HOST:-127.0.0.1}"
export SZZZ_PORT="${SZZZ_PORT:-8765}"
export PYTHONPATH="$ROOT_DIR/backend${PYTHONPATH:+:$PYTHONPATH}"

echo "Starting Qingjiao Cross-Border Privacy Airlock (region=$REGION) at http://${SZZZ_HOST}:${SZZZ_PORT}"
exec "$PYTHON_BIN" -m app.server
