#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."

python=.venv/bin/python
if [[ ! -x $python ]]; then
    echo 'Run uv venv --python 3.12 && uv pip install -e ".[graph]" first.' >&2
    exit 1
fi

host=${EXPLORER_HOST:-0.0.0.0}
port=${EXPLORER_PORT:-8091}
server=("$python" -m uvicorn web.app:app --host "$host" --port "$port")

case ${1:-} in
    --foreground) exec "${server[@]}" ;;
    --check) exec "$python" -c 'import uvicorn, web.app' ;;
    '') ;;
    *) echo "Usage: $0 [--foreground|--check]" >&2; exit 2 ;;
esac

umask 077
mkdir -p logs
log=logs/explorer.log
nohup "${server[@]}" </dev/null >>"$log" 2>&1 &
pid=$!
sleep 1
if ! kill -0 "$pid" 2>/dev/null; then
    echo "Explorer exited during startup. See $log." >&2
    tail -n 15 "$log" >&2
    exit 1
fi
echo "Starting Explorer on $host:$port (PID $pid). Follow startup with tail -f $log"
echo "Stop this process with kill $pid"
