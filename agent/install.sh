#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
venv="${CT_VENV:-$HOME/.local/share/cycletwin-agent/venv}"
python3 -m venv "$venv"
"$venv/bin/python" -m pip install -r agent/requirements.txt -r requirements-test.txt -r workbench/requirements-video.txt
