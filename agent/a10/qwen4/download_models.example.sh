#!/usr/bin/env bash
# Download and SHA-256 verify the three pinned Qwen4-35B-A3B GGUF files.
# Usage: bash download_models.example.sh [/mnt/workspace/qwen4-35b-a3b/model]
set -euo pipefail

DIR="${1:-${CT_Q4_MODEL_DIR:-/mnt/workspace/qwen4-35b-a3b/model}}"
BASE="${CT_Q4_MODEL_BASE:-https://modelscope.cn/api/v1/models/Xylolabs/Qwen4-35B-A3B-GGUF/repo}"
REV="${CT_Q4_MS_REV:-18c5b92737a23cb9d7834d3ec30d47861941022f}"

mkdir -p "$DIR"
chmod 0755 "$DIR"

dl() {
  local name="$1" size="$2" sha="$3"
  local out="$DIR/$name"
  local url="$BASE?Revision=$REV&FilePath=$name"
  if [[ -f "$out" && "$(stat -c %s "$out")" == "$size" ]]; then
    if echo "$sha  $out" | sha256sum -c - >/dev/null 2>&1; then
      echo "ALREADY_OK $name"
      chmod 0644 "$out"
      return 0
    fi
  fi
  for attempt in $(seq 1 20); do
    echo "[$(date -Is)] attempt $attempt START $name"
    curl -sS -L -C - --retry 10 --retry-delay 5 --retry-all-errors \
      --connect-timeout 30 --speed-time 60 --speed-limit 1024 \
      -o "$out" "$url" || true
    local sz
    sz="$(stat -c %s "$out" 2>/dev/null || echo 0)"
    echo "[$(date -Is)] attempt $attempt SIZE=$sz/$size"
    if [[ "$sz" == "$size" ]]; then
      echo "$sha  $out" | sha256sum -c -
      chmod 0644 "$out"
      echo "SHA256_OK $name"
      return 0
    fi
    sleep 5
  done
  echo "GIVE_UP $name" >&2
  return 1
}

dl mmproj-Qwen4-35B-A3B-Q8_0.gguf 614194528 6f9358287d3c21e03d3b37675a12ac295d90cb924027874ee37fe7929e992435
dl mtp-Qwen4-35B-A3B-Q4_K_M.gguf 1303576544 ef4f78f67a203efeeec9027e971a1407fd34d7efd067dc4a4c86baa567b071a8
dl Qwen4-35B-A3B-16GB-VRAM-Q8E.gguf 36366429792 07ce315b35208cc7501075cbc055e012fcabb14797968be262adc8ffa574abd9
echo "ALL_DONE"
