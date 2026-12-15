#!/usr/bin/env bash
# Phase 3 template only. Fill placeholders outside the repository; never commit keys.
set -euo pipefail
DIR="${CT_P3_DIR:?set CT_P3_DIR to a dedicated deployment directory}"
MODEL_DIR="${CT_P3_MODEL:?set CT_P3_MODEL to the verified model directory}"
KEY_FILE="${CT_P3_KEY_FILE:?set CT_P3_KEY_FILE to a 0600 key file readable by the service account}"
HOST="${CT_P3_HOST:-127.0.0.1}"
PORT="${CT_P3_PORT:-8766}"
CONTEXT="${CT_P3_CONTEXT:-1024}"
MEMORY_FRACTION="${CT_P3_MEMORY_FRACTION:-0.85}"

[[ "$HOST" == "127.0.0.1" ]] || { echo "loopback host only" >&2; exit 2; }
[[ "$CONTEXT" =~ ^[1-9][0-9]{0,4}$ && "$CONTEXT" -le 32768 ]] || { echo "bad context" >&2; exit 2; }
[[ "$MEMORY_FRACTION" =~ ^0\.[0-9]{1,3}$ && ! "$MEMORY_FRACTION" =~ ^0\.0+$ ]] || { echo "bad fraction" >&2; exit 2; }

export HOME="$DIR/cache/home"
export HF_HOME="$DIR/cache/huggingface"
export XDG_CACHE_HOME="$DIR/cache"
export VLLM_CACHE_ROOT="$DIR/cache/vllm"
export TORCHINDUCTOR_CACHE_DIR="$DIR/cache/inductor"
export TRITON_CACHE_DIR="$DIR/cache/triton"
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export VLLM_NO_USAGE_STATS=1
mkdir -p "$HOME" "$HF_HOME" "$VLLM_CACHE_ROOT" "$TORCHINDUCTOR_CACHE_DIR" "$TRITON_CACHE_DIR"

VLLM_API_KEY="$(cat "$KEY_FILE")"
export VLLM_API_KEY

exec vllm serve "$MODEL_DIR" \
  --served-model-name ct-candidate \
  --host "$HOST" --port "$PORT" \
  --quantization awq \
  --max-model-len "$CONTEXT" \
  --gpu-memory-utilization "$MEMORY_FRACTION" \
  --tensor-parallel-size 1 \
  --max-num-seqs 1
