#!/usr/bin/env python3
"""Qwen4 live app integration check on the A10 loopback service (synthetic fixtures only).

Reads the loopback key in-process from a restricted file, starts temporary CycleTwin
servers on ephemeral loopback ports, checks fixed cases, and never prints the key.
"""
import argparse
import base64
import http.client
import json
import os
from pathlib import Path
import shutil
import stat
import struct
import sys
import tempfile
import threading
import time
import zlib
from dataclasses import replace

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from agent import rag
from agent.core import Context
from agent.model import Qwen4Router
from agent.server import make_server, session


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


def png_base64(width, height, pixel):
    rows = []
    for y in range(height):
        row = bytearray([0])
        for x in range(width):
            row.extend(pixel(x, y))
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 6)

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")
    return base64.b64encode(png).decode("ascii")


def synthetic_images():
    def square(color):
        return lambda x, y: color if 70 <= x <= 190 and 70 <= y <= 190 else (245, 245, 245)

    def crack(has):
        def pixel(x, y):
            if has and 20 <= y <= 236 and abs(x - (128 + 26 * ((y // 30) % 2 * 2 - 1))) < 6:
                return (10, 10, 10)
            return (130, 130, 130)
        return pixel

    return {
        "red": png_base64(256, 256, square((220, 30, 30))),
        "blue": png_base64(256, 256, square((30, 60, 220))),
        "crack": png_base64(256, 256, crack(True)),
        "clean": png_base64(256, 256, crack(False)),
    }


def write_synthetic_pdf(path):
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    pdf = Canvas(str(path), invariant=True)
    for text in ("合成演示资料。此文档只供离线软件测试。",
                 "合成示例：巡检照片不能用于骑行测速，应另用连续视频核对。"):
        pdf.setFont("STSong-Light", 14)
        pdf.drawString(24, 700, text)
        pdf.showPage()
    pdf.save()


class Client:
    def __init__(self, port):
        self.port = port
        self.origin = f"http://127.0.0.1:{port}"

    def request(self, method, path, payload=None, timeout=90):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            body = None
            headers = {"Origin": self.origin}
            if payload is not None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                headers["Content-Type"] = "application/json"
            conn.request(method, path, body, headers)
            response = conn.getresponse()
            raw = response.read()
            try:
                parsed = json.loads(raw)
            except ValueError:
                parsed = {"raw_len": len(raw)}
            return response.status, parsed, raw
        finally:
            conn.close()


class Running:
    def __init__(self, ctx, is_demo):
        self.server = make_server(ctx, 0, is_demo)
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)

    def __enter__(self):
        self.thread.start()
        return Client(self.server.server_port)

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


def event(result, index=0):
    events = result.get("events") or []
    return events[index] if len(events) > index else {}


def prepare_private_data(root, index_dir):
    root.mkdir(mode=0o700)
    examples = ROOT / "examples"
    shutil.copyfile(examples / "central.json", root / "demo.road.json")
    shutil.copyfile(examples / "pilot-synthetic.jsonl", root / "demo.pilot.jsonl")
    pdf_path = root / "合成巡检笔记.pdf"
    write_synthetic_pdf(pdf_path)
    library = rag.Library(index_dir, rag.Lexical())
    try:
        library.ingest(pdf_path)
    finally:
        library.close()


def configure_env(root, index_dir, key, base="http://127.0.0.1:8770/v1", model_key=None):
    os.environ.update({
        "CT_INDEX": str(index_dir), "CT_DATA_ROOT": str(root), "CT_DATASETS": "demo",
        "CT_PARAMS": "", "CT_BGE_DIR": "", "CT_ENABLE_MODEL": "1",
        "CT_MODEL_MODE": "qwen4", "CT_BASE_URL": base, "CT_MODEL": "ct-qwen4-candidate",
        "CT_TIMEOUT": "60", "CT_API_KEY": model_key or key,
    })


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--key-file", required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:8770/v1")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    key = read_key(args.key_file)
    images = synthetic_images()
    results = {"synthetic_only": True, "base_url": args.base_url, "cases": {}}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        root, index_dir = tmp / "data", tmp / "index"
        prepare_private_data(root, index_dir)
        configure_env(root, index_dir, key, base=args.base_url)
        with session(False) as ctx:
            assert isinstance(ctx.router, Qwen4Router)
            with Running(ctx, False) as client:
                st, status, raw = client.request("GET", "/status")
                results["status"] = dict(http=st, demo=status.get("demo"),
                    model_enabled=status.get("model_enabled"), model_mode=status.get("model_mode"),
                    vision_enabled=status.get("vision_enabled"), documents=status.get("documents"))
                st, _, html = client.request("GET", "/")
                st_js, _, js = client.request("GET", "/app.js")
                results["assets"] = dict(html_ok=st == 200 and b'id="image"' in html,
                    js_ok=st_js == 200 and b"IMAGE_MAX_BYTES" in js and b"readImage" in js)

                # C1 text distress: true tool_calls from Qwen4, values from local synthetic data
                st, result, raw = client.request("POST", "/ask", {
                    "question": "请查询这条合成道路的病害记录数量，调用已注册的只读工具。",
                    "dataset": "demo", "intent": "auto"})
                data = event(result).get("data") or {}
                results["cases"]["C1_text_distress"] = dict(
                    http=st, routing=result.get("routing"), intent=result.get("intent"),
                    status=result.get("status"), count=data.get("count"),
                    record_id=((data.get("records") or [{}])[0]).get("id"),
                    local_sha=bool(data.get("sha256")), key_leak=key in raw.decode("utf-8", "replace"))

                # C2 text cycling
                st, result, raw = client.request("POST", "/ask", {
                    "question": "请汇总合成骑行样本的越线率，调用已注册的只读工具。",
                    "dataset": "demo", "intent": "auto"})
                data = event(result).get("data") or {}
                results["cases"]["C2_text_cycling"] = dict(
                    http=st, routing=result.get("routing"), intent=result.get("intent"),
                    status=result.get("status"),
                    cohort_included=(data.get("cohort") or {}).get("included"),
                    local_sha=bool(data.get("sha256")), key_leak=key in raw.decode("utf-8", "replace"))

                # C3 image + knowledge: local PDF quote/page still comes from local RAG
                st, result, raw = client.request("POST", "/ask", {
                    "question": "巡检照片能用于骑行测速吗？",
                    "dataset": "demo", "intent": "auto",
                    "image": {"media_type": "image/png", "data": images["blue"]}})
                refs = (event(result).get("data") or {}).get("citations") or []
                ref = refs[0] if refs else {}
                results["cases"]["C3_image_knowledge"] = dict(
                    http=st, routing=result.get("routing"), intent=result.get("intent"),
                    status=result.get("status"), page=ref.get("page"),
                    quote_has_expected=("连续视频" in (ref.get("quote") or "")),
                    sha=bool(ref.get("sha256")), image_echoed=images["blue"] in raw.decode("utf-8", "replace"),
                    key_leak=key in raw.decode("utf-8", "replace"))

                # C4 image + tools: Qwen4 tool_calls selects distress; local data decides count/id
                st, result, raw = client.request("POST", "/ask", {
                    "question": "这是一张合成道路病害图片，请调用合适工具查询这条合成道路的病害记录。",
                    "dataset": "demo", "intent": "auto",
                    "image": {"media_type": "image/png", "data": images["crack"]}})
                data = event(result).get("data") or {}
                results["cases"]["C4_image_distress"] = dict(
                    http=st, routing=result.get("routing"), intent=result.get("intent"),
                    status=result.get("status"), count=data.get("count"),
                    record_id=((data.get("records") or [{}])[0]).get("id"),
                    image_echoed=images["crack"] in raw.decode("utf-8", "replace"),
                    key_leak=key in raw.decode("utf-8", "replace"))

                # C5 validation boundaries
                bad_checks = {}
                bad_checks["explicit_intent"] = client.request("POST", "/ask", {
                    "question": "巡检照片", "intent": "knowledge",
                    "image": {"media_type": "image/png", "data": images["blue"]}})[0]
                bad_checks["bad_magic"] = client.request("POST", "/ask", {
                    "question": "巡检照片", "image": {"media_type": "image/png", "data": "AAAA"}})[0]
                bad_checks["url_field"] = client.request("POST", "/ask", {
                    "question": "巡检照片", "image": {"media_type": "image/png", "data": images["blue"],
                                                    "url": "https://example.invalid/a.png"}})[0]
                bad_checks["list_image"] = client.request("POST", "/ask", {
                    "question": "巡检照片", "image": [{"media_type": "image/png", "data": images["blue"]}]})[0]
                results["cases"]["C5_bounds"] = bad_checks

                # C6 fallback: wrong key triggers 401 from the real loopback service -> local rules
                wrong_router = Qwen4Router(base_url=args.base_url, model="ct-qwen4-candidate",
                                           api_key="wrong-key-" + "x" * 32, timeout=10, disable_thinking=True)
                with Running(replace(ctx, router=wrong_router), False) as fallback:
                    st, result, raw = fallback.request("POST", "/ask", {
                        "question": "巡检照片能用于骑行测速吗？", "dataset": "demo", "intent": "auto",
                        "image": {"media_type": "image/png", "data": images["blue"]}})
                    refs = (event(result).get("data") or {}).get("citations") or []
                    ref = refs[0] if refs else {}
                    results["cases"]["C6_auth_fallback"] = dict(
                        http=st, routing=result.get("routing"), intent=result.get("intent"),
                        status=result.get("status"), page=ref.get("page"),
                        quote_has_expected=("连续视频" in (ref.get("quote") or "")),
                        key_leak=key in raw.decode("utf-8", "replace"))

                dead_router = Qwen4Router(base_url="http://127.0.0.1:65534/v1", model="ct-qwen4-candidate",
                                          api_key="wrong-key-" + "x" * 32, timeout=1, disable_thinking=True)
                with Running(replace(ctx, router=dead_router), False) as fallback:
                    st, result, raw = fallback.request("POST", "/ask", {
                        "question": "巡检照片能用于骑行测速吗？", "dataset": "demo", "intent": "auto"})
                    results["cases"]["C7_unreachable_fallback"] = dict(
                        http=st, routing=result.get("routing"), intent=result.get("intent"),
                        status=result.get("status"))

        # C8 default offline unchanged
        os.environ["CT_ENABLE_MODEL"] = "0"
        os.environ.pop("CT_MODEL_MODE", None)
        with session(False) as offline:
            assert offline.router is None
            with Running(offline, False) as client:
                st, status, raw = client.request("GET", "/status")
                st_img, img_body, _ = client.request("POST", "/ask", {
                    "question": "巡检照片", "image": {"media_type": "image/png", "data": images["blue"]}})
                results["cases"]["C8_offline_default"] = dict(
                    http=st, model_enabled=status.get("model_enabled"),
                    model_mode=status.get("model_mode"), vision_enabled=status.get("vision_enabled"),
                    image_status=st_img, image_error=img_body.get("error"))

    serialized = json.dumps(results, ensure_ascii=False, indent=2)
    if key in serialized:
        raise SystemExit("refusing to write result containing key")
    Path(args.out).write_text(serialized + "\n", encoding="utf-8")
    print(serialized)


if __name__ == "__main__":
    main()
