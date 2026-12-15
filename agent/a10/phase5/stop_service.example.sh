#!/usr/bin/env bash
# Phase 5 template: verified check and explicit graceful stop for the dedicated loopback Qwen service.
# Default is READ-ONLY verification. Sending a signal requires the explicit --stop flag.
# Never stop by bare PID or process name; no kill -9 fallback; leaves weights and configuration intact.
# Run as the service account uid (or with equivalent ptrace access) so the listener socket inode can be
# matched to the verified process: e.g. setpriv --reuid=65534 --regid=65534 --clear-groups ...
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/stop_service.py" "$@"
