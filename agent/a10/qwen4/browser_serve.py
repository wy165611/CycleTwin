#!/usr/bin/env python3
"""Temporary synthetic CycleTwin app server backed by the fixed Qwen4 loopback service.

Reads the API key in-process from a restricted file and never prints it. Used only for
temporary browser verification on loopback; not the production entry point.
"""
import argparse
from dataclasses import replace
import os
from pathlib import Path
import stat
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.model import Qwen4Router
from agent.server import demo, make_server


def read_key(path):
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise SystemExit("key file must be regular non-symlink")
    if info.st_mode & 0o077:
        raise SystemExit("key file permission not 0600")
    key = Path(path).read_text(encoding="ascii").strip()
    if not key:
        raise SystemExit("empty key file")
    return key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key-file", required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:8770/v1")
    parser.add_argument("--model", default="ct-qwen4-candidate")
    parser.add_argument("--port", type=int, default=8781)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        raise SystemExit("bad port")
    key = read_key(args.key_file)
    with tempfile.TemporaryDirectory() as tmp:
        ctx = demo(Path(tmp))
        ctx = replace(ctx, router=Qwen4Router(
            base_url=args.base_url, model=args.model, api_key=key,
            timeout=60, disable_thinking=True))
        with make_server(ctx, args.port, True) as server:
            print(f"READY http://127.0.0.1:{server.server_port}", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
