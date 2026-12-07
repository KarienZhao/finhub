#!/usr/bin/env bash
set -e

cd "$(dirname "$0")/backend"

if [ ! -d ".venv" ]; then
  python -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate 2>/dev/null || source .venv/Scripts/activate

pip install -q -r requirements.txt

echo "启动 FinHub → http://127.0.0.1:8100"
uvicorn app.main:app --host 127.0.0.1 --port 8100
