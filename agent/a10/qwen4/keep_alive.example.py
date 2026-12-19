"""Lightweight heartbeat template for cloud GPU dev instances."""
import math
import time

print("DSW keep-alive started...")
while True:
    _ = sum(math.sqrt(i) for i in range(100000))
    with open("/tmp/.dsw_heartbeat", "w", encoding="ascii") as handle:
        handle.write(str(time.time()))
    time.sleep(60)
