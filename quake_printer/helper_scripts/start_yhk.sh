#!/bin/bash
cd "$(dirname "$(readlink -f "$0")")"

rm -f /tmp/quake_pipe
mkfifo /tmp/quake_pipe

trap 'echo "[Wrapper] Stop..."; kill -INT $HONCHO_PID 2>/dev/null' SIGINT SIGTERM SIGHUP EXIT

source .venv/bin/activate


honcho start -f ./Procfile.YHK &
HONCHO_PID=$!

wait $HONCHO_PID
