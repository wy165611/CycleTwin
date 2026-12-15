#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
umask 077
exec "${CT_VENV:-$HOME/.local/share/cycletwin-agent/venv}/bin/python" -m agent.server "$@"
