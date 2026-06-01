#!/usr/bin/env bash
# ✦ Marionette — start the control room and open it.
set -e
cd "$(dirname "$0")"
PORT="${1:-8787}"
# kill a stale instance on this port, if any
lsof -ti tcp:"$PORT" 2>/dev/null | xargs kill 2>/dev/null || true
python3 server.py --port "$PORT" &
sleep 1
open "http://127.0.0.1:$PORT"
wait
