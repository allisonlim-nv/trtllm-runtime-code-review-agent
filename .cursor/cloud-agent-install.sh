#!/usr/bin/env bash
# Idempotent Cloud Agent bootstrap: TensorRT-LLM shallow clone + pinned ruff for rules v19.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

export TRTLLM_CLONE="${TRTLLM_CLONE:-$ROOT/TensorRT-LLM}"
if [ ! -d "$TRTLLM_CLONE/.git" ]; then
  git clone --depth 1 https://github.com/NVIDIA/TensorRT-LLM.git "$TRTLLM_CLONE"
fi

if [ ! -x "$ROOT/.cursor/ruff-packages/bin/ruff" ]; then
  python3 -m pip install -q 'ruff==0.17.6' --target "$ROOT/.cursor/ruff-packages"
fi
if [ ! -L /usr/local/bin/ruff-harness ] || [ "$(readlink -f /usr/local/bin/ruff-harness)" != "$ROOT/.cursor/ruff-packages/bin/ruff" ]; then
  sudo ln -sf "$ROOT/.cursor/ruff-packages/bin/ruff" /usr/local/bin/ruff-harness
fi

# Workflows expect gh on PATH (preinstalled on Cloud Agent images).
command -v gh >/dev/null