#!/bin/bash
set -e
cd "$(dirname "$0")/backend"
# Use the original Python environment when available.
PY=/usr/bin/python3
if ! "$PY" -c 'from WindPy import w; import uvicorn, fastapi' >/dev/null 2>&1; then
  PY="$(command -v python3)"
  "$PY" -c 'from WindPy import w; import uvicorn, fastapi' || { echo 'Python 环境不匹配，请使用原来的 Python 3.9 环境。'; exit 1; }
fi
if curl -fsS --max-time 2 http://127.0.0.1:8000/api/health >/dev/null 2>&1; then
  open 'https://xueqing-f.github.io/stock-quant/'
  exit 0
fi
if lsof -nP -iTCP:8000 -sTCP:LISTEN >/dev/null 2>&1; then
  echo '8000端口已被占用，请先停止旧后端。'; exit 1
fi
( for i in {1..60}; do
    if curl -fsS --max-time 1 http://127.0.0.1:8000/api/health >/dev/null 2>&1; then open 'https://xueqing-f.github.io/stock-quant/'; exit 0; fi
    sleep 1
  done
  echo '后端未就绪，请检查 Wind 登录及下方日志。' ) &
exec "$PY" -m uvicorn main:app --host 127.0.0.1 --port 8000
