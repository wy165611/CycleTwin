#!/usr/bin/env bash
# Dedicated Qwen4 llama.cpp loopback service (final passing configuration: MTP n-max 3).
# Copy to the deployment dir together with keyfile.py (from agent/a10/phase3/keyfile.py).
# Runs as nobody (uid 65534) via setpriv. The 0600 key file is validated fail-closed;
# the API key itself is never passed in argv or environment and is never logged.
set -euo pipefail
DIR="${CT_Q4_DIR:-/mnt/workspace/qwen4-35b-a3b}"
KEYFILE="${CT_Q4_KEYFILE:-$DIR/keyfile.py}"
BIN="$DIR/llama.cpp/build/bin"
MODEL="$DIR/model/Qwen4-35B-A3B-16GB-VRAM-Q8E.gguf"
MMPROJ="$DIR/model/mmproj-Qwen4-35B-A3B-Q8_0.gguf"
MTP="$DIR/model/mtp-Qwen4-35B-A3B-Q4_K_M.gguf"
KEY="${CT_Q4_KEY_FILE:-$DIR/run/api_key}"
PORT="${CT_QW4_PORT:-8770}"
MTP_N="${CT_QW4_MTP_N:-3}"

[[ "$PORT" =~ ^[0-9]{4,5}$ && "$PORT" -ge 1024 && "$PORT" -le 65535 ]] || { echo "bad port" >&2; exit 2; }
[[ "$MTP_N" =~ ^[0-3]$ ]] || { echo "bad MTP draft count" >&2; exit 2; }
[[ -x "$BIN/llama-server" && -f "$MODEL" && -f "$MMPROJ" && -f "$KEY" && -f "$KEYFILE" ]] || {
  echo "missing deployment files" >&2; exit 2;
}

setpriv --reuid=65534 --regid=65534 --clear-groups \
  python3 "$KEYFILE" --check "$KEY"

EXTRA=()
if [[ "$MTP_N" != "0" ]]; then
  [[ -f "$MTP" ]] || { echo "missing MTP sidecar" >&2; exit 2; }
  EXTRA+=(--spec-type draft-mtp --spec-draft-model "$MTP" --spec-draft-ngl 99 --spec-draft-n-max "$MTP_N")
fi

exec setpriv --reuid=65534 --regid=65534 --clear-groups \
  env HOME="$DIR/run/home" LD_LIBRARY_PATH="$BIN" \
  "$BIN/llama-server" \
    --host 127.0.0.1 --port "$PORT" \
    --model "$MODEL" --mmproj "$MMPROJ" \
    --alias ct-qwen4-candidate \
    --ctx-size 16384 \
    --parallel 1 \
    --image-min-tokens 1024 \
    --image-max-tokens 2116 \
    --mtmd-batch-max-tokens 1024 \
    --cache-type-k f16 --cache-type-v f16 \
    --n-gpu-layers 99 \
    --override-tensor "per_layer_token_embd=CPU" \
    --load-mode mmap \
    --lazy-mode auto \
    --fit off \
    --no-context-shift \
    --cache-ram 0 \
    --no-webui --no-slots \
    --timeout 300 \
    --api-key-file "$KEY" \
    --log-timestamps \
    "${EXTRA[@]}"
