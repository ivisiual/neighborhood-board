#!/bin/sh
# Start the private model server only if it isn't already running. No system service.
set -eu
umask 077
cd "$(dirname "$0")/.."
runtime="$PWD/.runtime/local-llm"
export STUDIO_LOCAL_MODEL="${STUDIO_LOCAL_MODEL:-linli-qwen3:4b}"
export STUDIO_AUTO_PHRASE=1
url=http://127.0.0.1:11434
ready() { curl --noproxy '*' -fs --max-time 2 "$url/api/version" >/dev/null; }
if ! ready; then
  if [ ! -x "$runtime/bin/ollama" ]; then
    echo "缺少本机模型程序。可在 ai-agent 下运行 .venv/bin/python src/main.py studio 使用原文模式。" >&2
    exit 1
  fi
  HOME="$runtime" OLLAMA_HOST=127.0.0.1:11434 OLLAMA_NO_CLOUD=1 OLLAMA_NUM_PARALLEL=1 \
    OLLAMA_MODELS="$runtime/models" OLLAMA_CONTEXT_LENGTH=4096 \
    "$runtime/bin/ollama" serve >"$runtime/ollama.log" 2>&1 &
  server=$!
  trap 'kill "$server" 2>/dev/null || true' EXIT
  attempts=0
  until ready; do
    attempts=$((attempts+1))
    if [ "$attempts" -ge 20 ]; then
      echo "本机模型未启动，请检查 .runtime/local-llm/ollama.log" >&2
      exit 1
    fi
    sleep 1
  done
fi
.venv/bin/python -B src/main.py studio "$@"
