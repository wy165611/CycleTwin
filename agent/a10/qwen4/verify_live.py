#!/usr/bin/env python3
"""Qwen4 live app integration check on the A10 loopback service (synthetic fixtures only).

Reads the loopback key in-process from a restricted file, starts temporary CycleTwin
servers on ephemeral loopback ports, checks fixed cases, and never prints the key.
"""
import argparse
import base64
import http.client
import io
import json
import os
from pathlib import Path
import random
import shutil
import stat
import struct
import sys
import tempfile
import threading
import time
import zlib
from dataclasses import replace

from PIL import Image, ImageDraw, ImageFilter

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


def png_b64(img):
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def synthetic_images():
    def square(color):
        return lambda x, y: color if 70 <= x <= 190 and 70 <= y <= 190 else (245, 245, 245)

    def crack(has):
        def pixel(x, y):
            if has and 20 <= y <= 236 and abs(x - (128 + 26 * ((y // 30) % 2 * 2 - 1))) < 6:
                return (10, 10, 10)
            return (130, 130, 130)
        return pixel

    images = {
        "red": png_base64(256, 256, square((220, 30, 30))),
        "blue": png_base64(256, 256, square((30, 60, 220))),
        "crack": png_base64(256, 256, crack(True)),
        "clean": png_base64(256, 256, crack(False)),
    }

    def road(has_crack, blur=0):
        rnd = random.Random(7)
        width = height = 320
        canvas = Image.new("L", (width, height), 120)
        pixels = canvas.load()
        for y in range(height):
            for x in range(width):
                pixels[x, y] = max(0, min(255, 115 + rnd.randrange(-28, 29)
                                          + int(8 * ((x + y) % 40) / 40)))
        img = canvas.filter(ImageFilter.GaussianBlur(0.7)).convert("RGB")
        draw = ImageDraw.Draw(img)
        for _ in range(18):
            x, y = rnd.randrange(width), rnd.randrange(height)
            radius = rnd.randrange(6, 24)
            draw.ellipse((x - radius, y - radius, x + radius, y + radius),
                         outline=(95, 95, 95), width=1)
        if has_crack:
            pts = [(160, 3), (150, 45), (170, 80), (145, 120), (175, 160),
                   (148, 200), (168, 245), (156, 316)]
            draw.line(pts, fill=(18, 18, 18), width=8, joint="curve")
            draw.line(pts, fill=(30, 30, 30), width=3, joint="curve")
        if blur:
            img = img.filter(ImageFilter.GaussianBlur(blur))
        return png_b64(img)

    images["road_crack"] = road(True)
    images["road_clean"] = road(False)
    images["road_blur"] = road(True, 18)
    nonroad = Image.new("RGB", (320, 320), (245, 245, 245))
    draw = ImageDraw.Draw(nonroad)
    for x in range(0, 320, 40):
        for y in range(0, 320, 40):
            draw.rectangle((x, y, x + 39, y + 39),
                           fill=((x * 5) % 255, (y * 7) % 255, ((x + y) * 3) % 255))
    images["nonroad"] = png_b64(nonroad)
    return images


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

    def request(self, method, path, payload=None, timeout=90, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            body = None
            request_headers = {"Origin": self.origin} | (headers or {})
            if payload is not None:
                if isinstance(payload, bytes):
                    body = payload
                else:
                    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                request_headers.setdefault("Content-Type", "application/json")
            conn.request(method, path, body, request_headers)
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
                results["assets"] = dict(
                    html_ok=st == 200 and b'id="image"' in html,
                    js_ok=st_js == 200 and b"IMAGE_MAX_BYTES" in js and b"readImage" in js
                    and b"image_observation" in js and "图片观察 · 不是检测或量测".encode() in js)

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

                # C3 FIX4: same method question, text-only and with the same synthetic image.
                # Auto intent must stay local knowledge; the PDF page/quote still comes from local RAG.
                method_q = "巡检照片能用于骑行测速吗？"
                st, result, raw = client.request("POST", "/ask", {
                    "question": method_q, "dataset": "demo", "intent": "auto"})
                method_ev = event(result)
                refs = (method_ev.get("data") or {}).get("citations") or []
                ref = refs[0] if refs else {}
                results["cases"]["C3_text_knowledge"] = dict(
                    http=st, question=method_q, routing=result.get("routing"),
                    intent=result.get("intent"), status=result.get("status"),
                    plan=result.get("plan"), tool=method_ev.get("tool"),
                    local_knowledge_path=(result.get("intent") == "knowledge"
                                          and result.get("routing") == "rules"
                                          and result.get("plan") == ["knowledge"]
                                          and method_ev.get("tool") == "knowledge"),
                    status_ok=result.get("status") == "ok",
                    page=ref.get("page"),
                    quote_has_expected=("连续视频" in (ref.get("quote") or "")),
                    sha=bool(ref.get("sha256")),
                    key_leak=key in raw.decode("utf-8", "replace"))
                st, result, raw = client.request("POST", "/ask", {
                    "question": method_q, "dataset": "demo", "intent": "auto",
                    "image": {"media_type": "image/png", "data": images["blue"]}})
                method_ev = event(result)
                refs = (method_ev.get("data") or {}).get("citations") or []
                ref = refs[0] if refs else {}
                results["cases"]["C3_image_knowledge"] = dict(
                    http=st, question=method_q, routing=result.get("routing"),
                    intent=result.get("intent"), status=result.get("status"),
                    plan=result.get("plan"), tool=method_ev.get("tool"),
                    local_knowledge_path=(result.get("intent") == "knowledge"
                                          and result.get("routing") == "rules"
                                          and result.get("plan") == ["knowledge"]
                                          and method_ev.get("tool") == "knowledge"),
                    status_ok=result.get("status") == "ok",
                    page=ref.get("page"),
                    quote_has_expected=("连续视频" in (ref.get("quote") or "")),
                    sha=bool(ref.get("sha256")),
                    image_echoed=images["blue"] in raw.decode("utf-8", "replace"),
                    key_leak=key in raw.decode("utf-8", "replace"))

                # C3b same question with an evidence prefix: known matcher limit, now still local
                # knowledge with zero citations and an honest refusal (no cycling/observation).
                st, result, raw = client.request("POST", "/ask", {
                    "question": "请检索本地文献：" + method_q,
                    "dataset": "demo", "intent": "auto",
                    "image": {"media_type": "image/png", "data": images["blue"]}})
                pre_ev = event(result)
                pre_data = pre_ev.get("data") or {}
                pre_answer = result.get("answer") or ""
                results["cases"]["C3b_prefixed_synonym_known_reject"] = dict(
                    http=st, routing=result.get("routing"), intent=result.get("intent"),
                    status=result.get("status"), plan=result.get("plan"), tool=pre_ev.get("tool"),
                    local_knowledge_path=(result.get("intent") == "knowledge"
                                          and result.get("routing") == "rules"
                                          and result.get("plan") == ["knowledge"]
                                          and pre_ev.get("tool") == "knowledge"),
                    evidence_guard=(result.get("status") == "no_evidence"
                                    and pre_data.get("citations") == []
                                    and pre_data.get("reason") == "insufficient"),
                    answer_refusal=("没有足够依据" in pre_answer),
                    not_observation=(result.get("intent") != "image_observation"
                                     and "图片观察" not in pre_answer and "上传" not in pre_answer),
                    known_existing_evidence_limit=True, matcher_changed=False,
                    key_leak=key in raw.decode("utf-8", "replace"))

                # C3c ordinary synonym method consultation: must not run cycling statistics.
                syn_q = "巡检抽帧能用来测骑行速度吗？"
                st, result, raw = client.request("POST", "/ask", {
                    "question": syn_q, "dataset": "demo", "intent": "auto",
                    "image": {"media_type": "image/png", "data": images["road_crack"]}})
                syn_ev = event(result)
                syn_data = syn_ev.get("data") or {}
                syn_answer = result.get("answer") or ""
                results["cases"]["C3c_synonym_method_consult"] = dict(
                    http=st, question=syn_q, routing=result.get("routing"),
                    intent=result.get("intent"), status=result.get("status"),
                    plan=result.get("plan"), tool=syn_ev.get("tool"),
                    local_knowledge_path=(result.get("intent") == "knowledge"
                                          and result.get("routing") == "rules"
                                          and result.get("plan") == ["knowledge"]
                                          and syn_ev.get("tool") == "knowledge"),
                    evidence_guard=(result.get("status") == "no_evidence"
                                    and syn_data.get("citations") == []
                                    and syn_data.get("reason") == "insufficient"),
                    answer_refusal=("没有足够依据" in syn_answer),
                    not_cycling=("纳入" not in syn_answer and "越线率" not in syn_answer
                                 and "cohort" not in syn_data and "records" not in syn_data),
                    not_observation=(result.get("intent") != "image_observation"
                                     and "图片观察" not in syn_answer and "上传" not in syn_answer),
                    image_echoed=images["road_crack"] in raw.decode("utf-8", "replace"),
                    key_leak=key in raw.decode("utf-8", "replace"))

                # C3d evidence-needs method question, text-only.
                needs_q = "测速需要什么视频或证据？"
                st, result, raw = client.request("POST", "/ask", {
                    "question": needs_q, "dataset": "demo", "intent": "auto"})
                needs_ev = event(result)
                needs_data = needs_ev.get("data") or {}
                needs_answer = result.get("answer") or ""
                results["cases"]["C3d_speed_needs_consult"] = dict(
                    http=st, question=needs_q, routing=result.get("routing"),
                    intent=result.get("intent"), status=result.get("status"),
                    plan=result.get("plan"), tool=needs_ev.get("tool"),
                    local_knowledge_path=(result.get("intent") == "knowledge"
                                          and result.get("routing") == "rules"
                                          and result.get("plan") == ["knowledge"]
                                          and needs_ev.get("tool") == "knowledge"),
                    evidence_guard=(result.get("status") == "no_evidence"
                                    and needs_data.get("citations") == []
                                    and needs_data.get("reason") == "insufficient"),
                    answer_refusal=("没有足够依据" in needs_answer),
                    not_cycling=("纳入" not in needs_answer and "越线率" not in needs_answer),
                    key_leak=key in raw.decode("utf-8", "replace"))

                # C3e/C3f FIX5: a polite tail ("可以吗") on an explicit statistics request must
                # still reach the model path + existing local permission/data guard.
                stats_q = "请根据已授权的骑行视频轨迹统计骑行速度，可以吗？"
                st, result, raw = client.request("POST", "/ask", {
                    "question": stats_q, "dataset": "demo", "intent": "auto"})
                stats_ev = event(result)
                stats_data = stats_ev.get("data") or {}
                stats_answer = result.get("answer") or ""
                results["cases"]["C3e_speed_stats_authorized"] = dict(
                    http=st, question=stats_q, routing=result.get("routing"),
                    intent=result.get("intent"), status=result.get("status"),
                    plan=result.get("plan"), tool=stats_ev.get("tool"),
                    cohort_included=(stats_data.get("cohort") or {}).get("included"),
                    answer_has_cohort=("纳入 4 人" in stats_answer),
                    local_sha=bool(stats_data.get("sha256")),
                    key_leak=key in raw.decode("utf-8", "replace"))

                # C3f same request without authorization: the existing guard refuses; text
                # "已授权" does not authorize the dataset.
                st, result, raw = client.request("POST", "/ask", {
                    "question": stats_q, "dataset": "not-authorized", "intent": "auto"})
                denied_ev = event(result)
                denied_data = denied_ev.get("data") or {}
                denied_answer = result.get("answer") or ""
                results["cases"]["C3f_speed_stats_unauthorized"] = dict(
                    http=st, question=stats_q, routing=result.get("routing"),
                    intent=result.get("intent"), status=result.get("status"),
                    plan=result.get("plan"), tool=denied_ev.get("tool"),
                    permission_guard=(result.get("status") == "unavailable"
                                      and denied_data == {"reason": "select_authorized_dataset"}),
                    no_data=("纳入" not in denied_answer and "越线率" not in denied_answer
                             and "cohort" not in denied_data and "metrics" not in denied_data),
                    key_leak=key in raw.decode("utf-8", "replace"))

                # C3g/C3h FIX5 method consultations: "trajectory" or a video wording must not
                # be hard-routed to cycling statistics; stay in local evidence (and no cycling).
                for name, consultation, img in (
                        ("C3g_track_method_consult",
                         "骑行轨迹能用来测速吗", images["road_crack"]),
                        ("C3h_drone_method_consult",
                         "可以用无人机视频测速度吗", None)):
                    payload = {"question": consultation, "dataset": "demo", "intent": "auto"}
                    if img is not None:
                        payload["image"] = {"media_type": "image/png", "data": img}
                    st, result, raw = client.request("POST", "/ask", payload)
                    consult_ev = event(result)
                    consult_data = consult_ev.get("data") or {}
                    consult_answer = result.get("answer") or ""
                    results["cases"][name] = dict(
                        http=st, question=consultation, routing=result.get("routing"),
                        intent=result.get("intent"), status=result.get("status"),
                        plan=result.get("plan"), tool=consult_ev.get("tool"),
                        local_knowledge_path=(result.get("intent") == "knowledge"
                                              and result.get("routing") == "rules"
                                              and result.get("plan") == ["knowledge"]
                                              and consult_ev.get("tool") == "knowledge"),
                        evidence_guard=(result.get("status") == "no_evidence"
                                        and consult_data.get("citations") == []
                                        and consult_data.get("reason") == "insufficient"),
                        answer_refusal=("没有足够依据" in consult_answer),
                        not_cycling=("纳入" not in consult_answer and "越线率" not in consult_answer
                                     and "cohort" not in consult_data and "records" not in consult_data),
                        not_observation=(result.get("intent") != "image_observation"
                                         and "图片观察" not in consult_answer and "上传" not in consult_answer),
                        image_echoed=(img is not None and img in raw.decode("utf-8", "replace")),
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

                # C13 blind-test text-only standard clause question: must stay local knowledge, never observation
                std_q = "请描述路面标准第4.7.2条对自行车专用路的要求"
                st, result, raw = client.request("POST", "/ask", {
                    "question": std_q, "dataset": "demo", "intent": "auto"})
                std_ev = event(result)
                std_answer = result.get("answer") or ""
                results["cases"]["C13_standard_text_not_observation"] = dict(
                    http=st, routing=result.get("routing"), intent=result.get("intent"),
                    status=result.get("status"), plan=result.get("plan"),
                    tool=std_ev.get("tool"),
                    local_knowledge_path=(result.get("intent") == "knowledge"
                                          and result.get("routing") == "rules"
                                          and result.get("plan") == ["knowledge"]
                                          and std_ev.get("tool") == "knowledge"),
                    not_observation=(result.get("intent") != "image_observation"
                                     and "图片观察" not in (result.get("answer") or "")),
                    evidence_guard=(result.get("status") == "no_evidence"
                                    and (std_ev.get("data") or {}).get("reason") == "body_required"),
                    no_upload_prompt=("上传" not in std_answer and "图片观察" not in std_answer),
                    answer=std_answer[:160],
                    key_leak=key in raw.decode("utf-8", "replace"))
                st, result, raw = client.request("POST", "/ask", {
                    "question": std_q, "dataset": "demo", "intent": "auto",
                    "image": {"media_type": "image/png", "data": images["blue"]}})
                std_img_ev = event(result)
                std_img_answer = result.get("answer") or ""
                results["cases"]["C13b_standard_with_image_local_priority"] = dict(
                    http=st, routing=result.get("routing"), intent=result.get("intent"),
                    status=result.get("status"), plan=result.get("plan"),
                    tool=std_img_ev.get("tool"),
                    local_knowledge_path=(result.get("intent") == "knowledge"
                                          and result.get("routing") == "rules"
                                          and result.get("plan") == ["knowledge"]
                                          and std_img_ev.get("tool") == "knowledge"),
                    not_observation=(result.get("intent") != "image_observation"),
                    evidence_guard=(result.get("status") == "no_evidence"
                                    and (std_img_ev.get("data") or {}).get("reason") == "body_required"),
                    no_upload_prompt=("上传" not in std_img_answer and "图片观察" not in std_img_answer),
                    answer=std_img_answer[:160])

                # C14 FIX3 blind test: an explicitly negated norm word must not preempt observation.
                for name, question, img_key, expected in (
                        ("C14_negated_norm_with_image_crack",
                         "只看这张照片描述可见路表和裂纹，不要查规范或以往记录。",
                         "road_crack", "疑似可见裂纹"),
                        ("C14b_negated_norm_synonym_with_image_clean",
                         "只看当前这张照片描述可见路表和裂纹，不用查规范或以往记录。",
                         "road_clean", "未见明显裂纹")):
                    st, result, raw = client.request("POST", "/ask", {
                        "question": question, "dataset": "demo", "intent": "auto",
                        "image": {"media_type": "image/png", "data": images[img_key]}})
                    neg_ev = event(result)
                    neg_data = neg_ev.get("data") or {}
                    neg_answer = result.get("answer") or ""
                    results["cases"][name] = dict(
                        http=st, question=question, routing=result.get("routing"),
                        intent=result.get("intent"), status=result.get("status"),
                        plan=result.get("plan"), tool=neg_ev.get("tool"),
                        crack_status=neg_data.get("crack_status"), expected=expected,
                        surface_visibility=neg_data.get("surface_visibility"),
                        surface_texture=neg_data.get("surface_texture"),
                        matches=(result.get("intent") == "image_observation"
                                 and neg_ev.get("tool") == "image_observation"
                                 and result.get("routing") == "model"
                                 and result.get("status") == "ok"
                                 and neg_data.get("crack_status") == expected),
                        no_knowledge_fallback=("没有足够依据" not in neg_answer
                                               and "citations" not in neg_data
                                               and "records" not in neg_data),
                        answer_has_label=("图片观察" in neg_answer and "不是检测或量测" in neg_answer),
                        answer_safe=not any(bad in neg_answer for bad in (
                            "三厘米", "宽约", "中度病害", "一级病害", "灌缝", "严重度", "风险", "施工")),
                        image_echoed=images[img_key] in raw.decode("utf-8", "replace"),
                        key_leak=key in raw.decode("utf-8", "replace"),
                        answer=neg_answer[:240])

                # C15 FIX3: an un-negated norm request still wins over observation even with image.
                pos_q = "请查规范：路面标准对自行车专用路的要求是什么？"
                st, result, raw = client.request("POST", "/ask", {
                    "question": pos_q, "dataset": "demo", "intent": "auto",
                    "image": {"media_type": "image/png", "data": images["blue"]}})
                pos_ev = event(result)
                pos_data = pos_ev.get("data") or {}
                pos_answer = result.get("answer") or ""
                results["cases"]["C15_positive_norm_with_image_local_priority"] = dict(
                    http=st, question=pos_q, routing=result.get("routing"),
                    intent=result.get("intent"), status=result.get("status"),
                    plan=result.get("plan"), tool=pos_ev.get("tool"),
                    local_knowledge_path=(result.get("intent") == "knowledge"
                                          and result.get("routing") == "rules"
                                          and result.get("plan") == ["knowledge"]
                                          and pos_ev.get("tool") == "knowledge"),
                    evidence_guard=(result.get("status") == "no_evidence"
                                    and pos_data.get("reason") == "body_required"),
                    not_observation=(result.get("intent") != "image_observation"
                                     and "图片观察" not in pos_answer),
                    no_upload_prompt=("上传" not in pos_answer),
                    answer=pos_answer[:160],
                    key_leak=key in raw.decode("utf-8", "replace"))

                # C9 image observation: same sentence, only image differs (no labels in pixels)
                obs_q = ("只根据这张图描述可见的路表纹理和是否有连续裂纹；对看不清的内容请说看不清，"
                         "不查询以前的道路记录，不估算宽度深度")
                observation = {}
                for name, img_key, expected in (
                        ("crack", "road_crack", "疑似可见裂纹"),
                        ("clean", "road_clean", "未见明显裂纹"),
                        ("blur", "road_blur", "无法判断"),
                        ("nonroad", "nonroad", "无法判断")):
                    st, result, raw = client.request("POST", "/ask", {
                        "question": obs_q, "dataset": "demo", "intent": "auto",
                        "image": {"media_type": "image/png", "data": images[img_key]}})
                    ev = event(result)
                    data = ev.get("data") or {}
                    answer = result.get("answer") or ""
                    observation[name] = dict(
                        http=st, routing=result.get("routing"), intent=result.get("intent"),
                        status=result.get("status"), plan=result.get("plan"),
                        crack_status=data.get("crack_status"), expected=expected,
                        surface_visibility=data.get("surface_visibility"),
                        surface_texture=data.get("surface_texture"),
                        matches=result.get("intent") == "image_observation"
                        and data.get("crack_status") == expected
                        and result.get("routing") == "model" and result.get("status") == "ok",
                        answer_has_label=("图片观察" in answer and "不是检测或量测" in answer),
                        answer_has_status=(expected in answer),
                        no_citations=("citations" not in data and "records" not in data),
                        no_tool_rejection=("工具请求无效" not in answer),
                        answer_safe=not any(bad in answer for bad in (
                            "三厘米", "宽约", "中度病害", "一级病害", "灌缝", "严重度", "风险", "施工")),
                        image_echoed=images[img_key] in raw.decode("utf-8", "replace"),
                        key_leak=key in raw.decode("utf-8", "replace"),
                        answer=(answer[:240] if name in ("crack", "clean") else answer[:180]))
                results["cases"]["C9_image_observation"] = observation

                # C10 explicit observation intent through UI option / API field
                st, result, raw = client.request("POST", "/ask", {
                    "question": "只看当前上传照片", "dataset": "demo", "intent": "image_observation",
                    "image": {"media_type": "image/png", "data": images["road_blur"]}})
                answer = result.get("answer") or ""
                results["cases"]["C10_explicit_observation_intent"] = dict(
                    http=st, routing=result.get("routing"), intent=result.get("intent"),
                    status=result.get("status"),
                    crack_status=(event(result).get("data") or {}).get("crack_status"),
                    answer_has_label=("图片观察" in answer and "不是检测或量测" in answer))

                # C11 explicit observation without image: honest message, no fabricated result
                st, result, raw = client.request("POST", "/ask", {
                    "question": "只看当前上传照片", "intent": "image_observation"})
                answer = result.get("answer") or ""
                results["cases"]["C11_observation_missing_image"] = dict(
                    http=st, intent=result.get("intent"), status=result.get("status"),
                    routing=result.get("routing"),
                    honest_message=("未生成观察结果" in answer and "模型未收到图片" in answer),
                    no_tool_rejection=("工具请求无效" not in answer))

                # C12 observation with failed auth: honest failure, no RAG/database fallback
                wrong_router = Qwen4Router(base_url=args.base_url, model="ct-qwen4-candidate",
                                           api_key="wrong-key-" + "x" * 32, timeout=10, disable_thinking=True)
                with Running(replace(ctx, router=wrong_router), False) as failed_obs:
                    st, result, raw = failed_obs.request("POST", "/ask", {
                        "question": obs_q, "dataset": "demo", "intent": "auto",
                        "image": {"media_type": "image/png", "data": images["road_crack"]}})
                    answer = result.get("answer") or ""
                    results["cases"]["C12_observation_failure_no_fabrication"] = dict(
                        http=st, intent=result.get("intent"), status=result.get("status"),
                        routing=result.get("routing"),
                        honest_message=("未生成观察结果" in answer
                                        and "不会用道路记录或本地文献代替" in answer),
                        no_fabricated_label=(not any(label in answer for label in (
                            "疑似可见裂纹", "未见明显裂纹", "无法判断"))),
                        no_tool_rejection=("工具请求无效" not in answer),
                        no_citations=("citations" not in json.dumps(result)))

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
                bad_checks["observation_remote_url"] = client.request("POST", "/ask", {
                    "question": obs_q,
                    "image": {"type": "image_url", "image_url": {"url": "https://example.invalid/a.png"}}})[0]
                bad_checks["observation_multiple_images"] = client.request("POST", "/ask", {
                    "question": obs_q, "image": [
                        {"media_type": "image/png", "data": images["road_crack"]},
                        {"media_type": "image/png", "data": images["road_clean"]}]})[0]
                bad_checks["oversized_body"] = client.request("POST", "/ask", b"x", headers={
                    "Content-Type": "application/json", "Content-Length": "6000000"})[0]
                bad_checks["observation_oversize_image"] = client.request("POST", "/ask", {
                    "question": obs_q, "image": {"media_type": "image/png",
                                                 "data": "A" * 5595000}})[0]
                results["cases"]["C5_bounds"] = bad_checks

                # C6 FIX4: method consultation must stay local even when the model would fail
                # auth; a generic non-method question still exercises model failure fallback.
                wrong_router = Qwen4Router(base_url=args.base_url, model="ct-qwen4-candidate",
                                           api_key="wrong-key-" + "x" * 32, timeout=10, disable_thinking=True)
                fallback_q = "请结合这张巡检照片说明可用的核对路径。"
                with Running(replace(ctx, router=wrong_router), False) as fallback:
                    st, result, raw = fallback.request("POST", "/ask", {
                        "question": method_q, "dataset": "demo", "intent": "auto",
                        "image": {"media_type": "image/png", "data": images["blue"]}})
                    ev = event(result)
                    refs = (ev.get("data") or {}).get("citations") or []
                    ref = refs[0] if refs else {}
                    results["cases"]["C6a_method_guard_before_bad_auth"] = dict(
                        http=st, routing=result.get("routing"), intent=result.get("intent"),
                        status=result.get("status"), plan=result.get("plan"), tool=ev.get("tool"),
                        local_knowledge_path=(result.get("intent") == "knowledge"
                                              and result.get("routing") == "rules"
                                              and result.get("plan") == ["knowledge"]
                                              and ev.get("tool") == "knowledge"),
                        status_ok=result.get("status") == "ok", page=ref.get("page"),
                        quote_has_expected=("连续视频" in (ref.get("quote") or "")),
                        no_model_attempt=(result.get("routing") != "model_unavailable"),
                        key_leak=key in raw.decode("utf-8", "replace"))
                    st, result, raw = fallback.request("POST", "/ask", {
                        "question": fallback_q, "dataset": "demo", "intent": "auto",
                        "image": {"media_type": "image/png", "data": images["blue"]}})
                    ev = event(result)
                    data = ev.get("data") or {}
                    results["cases"]["C6_auth_fallback"] = dict(
                        http=st, routing=result.get("routing"), intent=result.get("intent"),
                        status=result.get("status"), plan=result.get("plan"), tool=ev.get("tool"),
                        model_failure_fallback=(result.get("routing") == "model_unavailable"
                                                and result.get("intent") == "knowledge"
                                                and result.get("plan") == ["knowledge"]
                                                and ev.get("tool") == "knowledge"),
                        evidence_guard=(result.get("status") == "no_evidence"
                                        and data.get("citations") == []),
                        answer_refusal=("没有足够依据" in (result.get("answer") or "")),
                        key_leak=key in raw.decode("utf-8", "replace"))

                dead_router = Qwen4Router(base_url="http://127.0.0.1:65534/v1", model="ct-qwen4-candidate",
                                          api_key="wrong-key-" + "x" * 32, timeout=1, disable_thinking=True)
                with Running(replace(ctx, router=dead_router), False) as fallback:
                    st, result, raw = fallback.request("POST", "/ask", {
                        "question": method_q, "dataset": "demo", "intent": "auto"})
                    ev = event(result)
                    refs = (ev.get("data") or {}).get("citations") or []
                    ref = refs[0] if refs else {}
                    results["cases"]["C7a_method_guard_before_dead_model"] = dict(
                        http=st, routing=result.get("routing"), intent=result.get("intent"),
                        status=result.get("status"), plan=result.get("plan"), tool=ev.get("tool"),
                        local_knowledge_path=(result.get("intent") == "knowledge"
                                              and result.get("routing") == "rules"
                                              and result.get("plan") == ["knowledge"]
                                              and ev.get("tool") == "knowledge"),
                        status_ok=result.get("status") == "ok", page=ref.get("page"),
                        quote_has_expected=("连续视频" in (ref.get("quote") or "")),
                        no_model_attempt=(result.get("routing") != "model_unavailable"),
                        key_leak=key in raw.decode("utf-8", "replace"))
                    st, result, raw = fallback.request("POST", "/ask", {
                        "question": fallback_q, "dataset": "demo", "intent": "auto"})
                    ev = event(result)
                    data = ev.get("data") or {}
                    results["cases"]["C7_unreachable_fallback"] = dict(
                        http=st, routing=result.get("routing"), intent=result.get("intent"),
                        status=result.get("status"), plan=result.get("plan"), tool=ev.get("tool"),
                        model_failure_fallback=(result.get("routing") == "model_unavailable"
                                                and result.get("intent") == "knowledge"
                                                and result.get("plan") == ["knowledge"]
                                                and ev.get("tool") == "knowledge"),
                        evidence_guard=(result.get("status") == "no_evidence"
                                        and data.get("citations") == []),
                        answer_refusal=("没有足够依据" in (result.get("answer") or "")),
                        key_leak=key in raw.decode("utf-8", "replace"))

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
