#!/usr/bin/env bash
# Starts DineFlow. No Docker: everything stays inside this folder.
#   ./start.sh                 this computer only
#   HOST=0.0.0.0 ./start.sh    also phones on the same Wi-Fi (no staff login yet!)
#   MINUTE_S=6 ./start.sh      dish deadlines run 10 times faster, to demo delays
#   PORT=8500 ./start.sh       another port
set -euo pipefail
cd "$(dirname "$0")"
export HOST="${HOST:-127.0.0.1}" PORT="${PORT:-8420}"

PY=""
for p in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$p" >/dev/null && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then PY="$p"; break; fi
done
[ -n "$PY" ] || { echo "DineFlow needs Python 3.10 or newer: https://www.python.org/downloads/"; exit 1; }

# Never take over a port that something else, such as a container, is using.
if ! "$PY" -c 'import os, socket, sys
s = socket.socket(); s.settimeout(1)
sys.exit(s.connect_ex(("127.0.0.1", int(os.environ["PORT"]))) == 0)'; then
  echo "Port $PORT is already in use. Try: PORT=$((PORT + 1)) ./start.sh"; exit 1
fi

[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/pip install -q --disable-pip-version-check -r backend/requirements.txt

if [ ! -d frontend/dist ]; then
  command -v npm >/dev/null || { echo "Building the screens needs Node.js 20 or newer: https://nodejs.org"; exit 1; }
  (cd frontend && npm install && npm run build)
fi

echo "DineFlow is at http://localhost:$PORT"
cd backend
exec ../.venv/bin/python -m uvicorn app.main:app --host "$HOST" --port "$PORT"
