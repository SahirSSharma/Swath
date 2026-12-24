#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if [ -f .venv/bin/activate ]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
# Use a new shared secret for the two local simulator processes on each run.
export ICAS_API_URL=http://127.0.0.1:8080/api
export ICAS_TOKEN_URL=http://127.0.0.1:8080/oauth/token
export ICAS_CLIENT_ID=swath-demo
SWATH_DEMO_SECRET="$(python -c 'import secrets; print(secrets.token_hex(24))')"
export SWATH_DEMO_SECRET ICAS_CLIENT_SECRET="$SWATH_DEMO_SECRET"
python -m mock_icas &
MOCK_PID=$!
trap 'kill $MOCK_PID 2>/dev/null || true' EXIT
sleep 1.2
python -m swath_console
