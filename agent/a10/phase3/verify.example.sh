#!/usr/bin/env bash
# Phase 3 template: loopback-only verification through the stdlib Python script.
# The script reads the key file in-process; never pass the key as an argument.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/verify.py" "$@"
