#!/usr/bin/env bash
# Phase 5 template: verified graceful stop of the dedicated loopback Qwen service.
# Never stop by bare PID or process name. Verify identity, loopback listener,
# GPU process ownership and idle state first. Keeps weights and configuration.
# Does not touch the instance, SSH, firewall or other processes.
set -euo pipefail

PID_FILE="${CT_P5_PID_FILE:-/mnt/workspace/qwen3-14b/run/server.pid}"
PORT="${CT_P5_PORT:-8766}"
EXPECTED_UID="${CT_P5_UID:-65534}"
EXPECTED_DIR="${CT_P5_SERVICE_DIR:-/mnt/workspace/qwen3-14b}"
EXPECTED_USER="${CT_P5_USER:-nobody}"
EXPECTED_MODEL_NAME="${CT_P5_MODEL_NAME:-ct-candidate}"

CHECK_ONLY=0
if [[ "${1:-}" == "--check-only" ]]; then
  CHECK_ONLY=1
  shift
fi
[[ $# -eq 0 ]] || { echo "usage: stop_service.example.sh [--check-only]" >&2; exit 2; }

[[ -f "$PID_FILE" && ! -L "$PID_FILE" ]] || { echo "pid file missing or unsafe" >&2; exit 2; }
pid="$(tr -d ' \n' < "$PID_FILE")"
[[ "$pid" =~ ^[1-9][0-9]*$ ]] || { echo "pid file is not numeric" >&2; exit 2; }
proc="/proc/$pid"
[[ -d "$proc" ]] || { echo "target process not running" >&2; exit 2; }

cmdline="$(tr '\0' ' ' < "$proc/cmdline" 2>/dev/null || true)"
[[ "$cmdline" == *"vllm serve $EXPECTED_DIR/model"* ]] || { echo "unexpected cmdline" >&2; exit 2; }
[[ "$cmdline" == *"--served-model-name $EXPECTED_MODEL_NAME"* ]] || { echo "unexpected model name" >&2; exit 2; }
[[ "$cmdline" == *"--host 127.0.0.1"* ]] || { echo "unexpected host" >&2; exit 2; }
[[ "$cmdline" == *"--port $PORT"* ]] || { echo "unexpected port" >&2; exit 2; }

uid="$(awk '/^Uid:/{print $2}' "$proc/status" 2>/dev/null || true)"
[[ "$uid" == "$EXPECTED_UID" ]] || { echo "unexpected process uid" >&2; exit 2; }

listeners="$(ss -ltnH "sport = :$PORT" 2>/dev/null || true)"
[[ "$listeners" == *"127.0.0.1:$PORT"* ]] || { echo "loopback listener missing" >&2; exit 2; }
if [[ "$listeners" == *"0.0.0.0:$PORT"* || "$listeners" == *"*:$PORT"* || "$listeners" == *"[::]:$PORT"* ]]; then
  echo "non-loopback listener detected" >&2
  exit 2
fi

ppid_of() {
  local stat rest
  stat="$(cat "/proc/$1/stat" 2>/dev/null)" || return 1
  rest="${stat##*) }"
  set -- $rest
  echo "$2"
}

is_descendant() {
  local current="$1" target="$2" hops=0
  while [[ "$current" =~ ^[1-9][0-9]*$ && "$current" -gt 1 && "$hops" -lt 16 ]]; do
    [[ "$current" == "$target" ]] && return 0
    current="$(ppid_of "$current" || echo 0)"
    hops=$((hops + 1))
  done
  return 1
}

apps="$(nvidia-smi --query-compute-apps=pid --format=csv,noheader,nounits 2>/dev/null | tr -d ' ' | grep -E '^[0-9]+$' | sort -u || true)"
[[ -n "$apps" ]] || { echo "no gpu process for the service" >&2; exit 2; }
while read -r app; do
  [[ -n "$app" ]] || continue
  is_descendant "$app" "$pid" || { echo "unexpected gpu process outside the service tree" >&2; exit 2; }
done <<< "$apps"

util="$(nvidia-smi --query-gpu=utilization.gpu --format=csv,noheader,nounits 2>/dev/null | tr -d ' ' | head -1)"
[[ "$util" =~ ^[0-9]+$ ]]; [[ "$util" -le 2 ]] || { echo "gpu busy" >&2; exit 2; }

echo "verified pid=$pid uid=$uid user=$EXPECTED_USER listener=127.0.0.1:$PORT gpu_util=$util gpu_apps=$(echo $apps | tr '\n' ' ')"
if [[ "$CHECK_ONLY" == "1" ]]; then
  echo "check-only: not stopping"
  exit 0
fi

kill -TERM "$pid"
for _ in $(seq 1 60); do
  if ! kill -0 "$pid" 2>/dev/null; then
    break
  fi
  sleep 1
done
if kill -0 "$pid" 2>/dev/null; then
  echo "process did not exit within 60s after SIGTERM; no harder kill attempted" >&2
  exit 1
fi
if ss -ltnH "sport = :$PORT" 2>/dev/null | grep -q ":$PORT"; then
  echo "listener still present after stop" >&2
  exit 1
fi
for _ in $(seq 1 10); do
  remaining="$(nvidia-smi --query-compute-apps=pid --format=csv,noheader,nounits 2>/dev/null | tr -d ' ' | grep -E '^[0-9]+$' || true)"
  [[ -z "$remaining" ]] && break
  sleep 1
done
if [[ -n "${remaining:-}" ]]; then
  echo "gpu process still present after stop" >&2
  exit 1
fi
echo "stopped gracefully; weights and configuration kept under $EXPECTED_DIR"
