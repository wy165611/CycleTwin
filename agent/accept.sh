#!/usr/bin/env bash
# Offline acceptance. The caller supplies an already verified local PDF directory.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${1:?provide the absolute directory of the four verified PDFs}"
[[ "$1" == /* && -d "$1" ]] || exit 2
export CT_VENV="${CT_VENV:-$HOME/.local/share/cycletwin-agent/venv}"
export OPENBLAS_NUM_THREADS=1
py="$CT_VENV/bin/python"
"$py" -c 'import qdrant_client, pypdf, reportlab, httpx'
"$py" -m pytest -q -ra
"$py" workflow.py --demo
"$py" sections.py examples/central.json > /dev/null
"$py" pilot_stats.py examples/pilot-synthetic.jsonl > /dev/null
"$py" - <<'PY'
from pathlib import Path
import subprocess
import sys
import tempfile

with tempfile.TemporaryDirectory() as folder:
    out = Path(folder) / "synthetic"
    subprocess.run([sys.executable, "-m", "agent.fixtures.generate", out], check=True)
    for script, name in [("sections.py", "synthetic.road.json"),
                         ("pilot_stats.py", "synthetic.pilot.jsonl")]:
        subprocess.run([sys.executable, script, out / name], stdout=subprocess.DEVNULL, check=True)
print("Original CLI and generated fixtures passed")
PY
"$py" -m agent.benchmark.run "$1" | cmp - agent/benchmark/baseline.json
echo "PDF baseline reproduced"
mock=""
app=""
cleanup() {
    for pid in "$app" "$mock"; do
        if [[ -n "$pid" ]]; then
            kill "$pid" 2>/dev/null || true
            wait "$pid" 2>/dev/null || true
        fi
    done
}
trap cleanup EXIT
"$py" -m agent.mock --port 8767 --delay 1.5 &
mock=$!
sh agent/run.sh --demo --mock-port 8767 --mock-timeout 2 &
app=$!
"$py" - <<'PY'
import http.client
import json
import time

for _ in range(100):
    try:
        conn = http.client.HTTPConnection("127.0.0.1", 8765, timeout=1)
        conn.request("GET", "/status")
        data = json.load(conn.getresponse())
        if data["demo"] and data["mock"]:
            break
    except OSError:
        pass
    time.sleep(0.1)
else:
    raise SystemExit("Local demo not ready")
PY
kill -0 "$mock" "$app"
"${CT_BROWSER_PYTHON:-python}" agent/browser_check.py
