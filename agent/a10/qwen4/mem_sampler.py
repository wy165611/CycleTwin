#!/usr/bin/env python3
"""Sample whole-card GPU memory used in MiB while a stop file does not exist."""
import os
import subprocess
import sys
import time

out, stop = sys.argv[1], sys.argv[2]
peak = 0
with open(out, "a", buffering=1) as stream:
    while not os.path.exists(stop):
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True, text=True)
        try:
            used = int(result.stdout.strip().splitlines()[0])
        except Exception:
            time.sleep(0.1)
            continue
        peak = max(peak, used)
        stream.write(f"{time.time():.3f} {used}\n")
print("PEAK_MIB", peak)
