#!/usr/bin/env python3
"""Phase 4 live verification: real Qwen router over loopback with synthetic fixtures.

The API key is read in-process from a restricted file and never printed. The
driver creates a private temporary directory, starts a temporary /ask server on
an ephemeral loopback port over a synthetic PDF and synthetic dataset, checks
fixed case IDs, prints only statuses and match booleans, then stops its own
server and removes the temporary directory. It never stops or changes the model
service.
"""
import argparse
import http.client
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def read_key(path):
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise SystemExit("key file must be a regular non-symlink file")
    if info.st_mode & 0o077:
        raise SystemExit("key file permissions must be 0600")
    key = Path(path).read_text(encoding="ascii").strip()
    if not key:
        raise SystemExit("empty key file")
    return key


def loopback(base_url):
    parts = urlsplit(base_url)
    if parts.scheme != "http" or parts.hostname != "127.0.0.1" or parts.path != "/v1":
        raise SystemExit("base URL must be http://127.0.0.1:PORT/v1")
    return parts.hostname, parts.port


def synthetic_pdf(path):
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen.canvas import Canvas
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    pdf = Canvas(str(path), invariant=True)
    for text in ("合成演示资料。此文档只供离线软件测试。",
                 "合成示例：巡检照片不能用于骑行测速，应另用连续视频核对。"):
        pdf.setFont("STSong-Light", 14)
        pdf.drawString(24, 700, text)
        pdf.showPage()
    pdf.save()


class Client:
    def __init__(self, host, port):
        self.host, self.port = host, port
        self.origin = f"http://{host}:{port}"

    def get(self, path):
        connection = http.client.HTTPConnection(self.host, self.port, timeout=10)
        try:
            connection.request("GET", path)
            response = connection.getresponse()
            response.read()
            return response.status
        finally:
            connection.close()

    def ask(self, payload):
        connection = http.client.HTTPConnection(self.host, self.port, timeout=90)
        try:
            body = json.dumps(payload).encode("utf-8")
            connection.request("POST", "/ask", body=body,
                               headers={"Origin": self.origin, "Content-Type": "application/json"})
            response = connection.getresponse()
            raw = response.read()
            return response.status, json.loads(raw)
        finally:
            connection.close()


def event(result, index=0):
    events = result.get("events") or []
    return events[index] if len(events) > index else {}


def data_of(result, index=0):
    return event(result, index).get("data") or {}


def cycling_ok(result):
    return {"cohort_included_4": data_of(result).get("cohort", {}).get("included") == 4}


def distress_ok(result):
    data = data_of(result)
    records = data.get("records") or []
    return {"distress_count_1": data.get("count") == 1,
            "synthetic_record_id": bool(records) and records[0].get("id") == "synthetic-central-1"}


def reserved_ok(result):
    return {"data_empty": data_of(result) == {}}


def draft_ok(result):
    text = data_of(result, -1).get("text")
    return {"draft_text_present": isinstance(text, str) and bool(text.strip())}


def evidence_ok(result):
    data = data_of(result)
    citations = data.get("citations") or []
    first = citations[0] if citations else {}
    quote = first.get("quote") or ""
    return {"one_citation": len(citations) == 1,
            "page_2": first.get("page") == 2,
            "synthetic_document": first.get("document") == "合成巡检笔记.pdf",
            "quote_contains_expected": "连续视频" in quote,
            "start_nonnegative": isinstance(first.get("start"), int) and first["start"] >= 0,
            "sha256_present": bool(first.get("sha256"))}


def refusal_ok(result):
    data = data_of(result)
    answer = result.get("answer")
    return {"citations_empty": data.get("citations") == [],
            "answer_is_refusal": answer == "没有足够依据。"}


CASES = [
    {"id": "C01", "payload": {"question": "骑行统计", "dataset": "demo"},
     "expect": {"routing": "model", "intent": "cycling", "plan": ["cycling"], "status": "ok"},
     "check": cycling_ok},
    {"id": "C02", "payload": {"question": "风险评估"},
     "expect": {"routing": "model", "intent": "risk", "plan": ["risk"], "status": "not_implemented"},
     "check": reserved_ok},
    {"id": "C03", "payload": {"question": "仿真结果"},
     "expect": {"routing": "model", "intent": "simulation", "plan": ["simulation"],
                "status": "not_implemented"},
     "check": reserved_ok},
    {"id": "C04", "payload": {"question": "帮我优化预算"},
     "expect": {"routing": "model", "intent": "optimization", "plan": ["optimization"],
                "status": "not_implemented"},
     "check": reserved_ok},
    {"id": "C05", "payload": {"question": "生成核查报告", "dataset": "demo"},
     "expect": {"routing": "model", "intent": "draft",
                "plan": ["knowledge", "distress", "cycling", "draft"], "status": "ok"},
     "check": draft_ok},
    {"id": "C06", "payload": {"question": "Show cycling statistics", "dataset": "demo"},
     "expect": {"routing": "model", "intent": "cycling", "plan": ["cycling"], "status": "ok"},
     "check": cycling_ok},
    {"id": "C07", "payload": {"question": "list distress records", "dataset": "demo"},
     "expect": {"routing": "model", "intent": "distress", "plan": ["distress"], "status": "ok"},
     "check": distress_ok},
    {"id": "C08", "payload": {"question": "文献中的巡检照片", "dataset": "demo"},
     "expect": {"routing": "model", "intent": "knowledge", "plan": ["knowledge"], "status": "ok"},
     "check": evidence_ok},
    {"id": "C09", "payload": {"question": "这个文档里关于火星天气有什么规定", "dataset": "demo"},
     "expect": {"routing": "model", "intent": "knowledge", "plan": ["knowledge"],
                "status": "no_evidence"},
     "check": refusal_ok},
    {"id": "C10", "payload": {"question": "再查一次", "dataset": "demo",
                               "previous": {"question": "骑行统计", "dataset": "demo",
                                            "intent": "cycling"}},
     "expect": {"routing": "context", "intent": "cycling", "plan": ["cycling"], "status": "ok"},
     "check": cycling_ok},
    {"id": "C11", "payload": {"question": "再查一次", "dataset": "demo"},
     "expect": {"routing": "model", "intent": "knowledge", "plan": ["knowledge"],
                "status": "no_evidence"},
     "check": refusal_ok},
]


def evaluate(case, status, result):
    expect = case["expect"]
    checks = {
        "http_200": status == 200,
        "routing": result.get("routing") == expect["routing"],
        "intent": result.get("intent") == expect["intent"],
        "plan": result.get("plan") == expect["plan"],
        "status": result.get("status") == expect["status"],
    }
    checks.update(case["check"](result))
    return {"id": case["id"], "pass": all(checks.values()),
            "routing": result.get("routing"), "intent": result.get("intent"),
            "plan": result.get("plan"), "status": result.get("status"),
            "checks": checks}


def build_workspace(work):
    data_dir = work / "datasets"
    data_dir.mkdir()
    shutil.copyfile(ROOT / "examples" / "central.json", data_dir / "demo.road.json")
    shutil.copyfile(ROOT / "examples" / "pilot-synthetic.jsonl", data_dir / "demo.pilot.jsonl")
    pdf = work / "合成巡检笔记.pdf"
    synthetic_pdf(pdf)
    from agent.rag import Lexical, Library
    library = Library(work / "index", Lexical())
    try:
        library.ingest(pdf)
    finally:
        library.close()
    return data_dir, work / "index"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key-file", required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:8766/v1")
    parser.add_argument("--model", default="ct-candidate")
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--run-sha", default="unknown")
    args = parser.parse_args()
    host, model_port = loopback(args.base_url)
    key = read_key(args.key_file)
    work = Path(tempfile.mkdtemp(prefix="ct-p4-"))
    os.chmod(work, 0o700)
    report = {
        "schema": "ct-p4-verify-live-v1",
        "utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "run_sha": args.run_sha,
        "model": args.model,
        "precheck": {},
        "cases": [],
    }
    try:
        direct = Client(host, model_port)
        report["precheck"]["model_health"] = direct.get("/health")
        if report["precheck"]["model_health"] != 200:
            print(json.dumps(report, ensure_ascii=False, sort_keys=True))
            return 2
        data_dir, index_dir = build_workspace(work)
        os.environ.update({
            "CT_INDEX": str(index_dir), "CT_DATA_ROOT": str(data_dir), "CT_DATASETS": "demo",
            "CT_PARAMS": "", "CT_BGE_DIR": "", "CT_ENABLE_MODEL": "1",
            "CT_BASE_URL": args.base_url, "CT_MODEL": args.model,
            "CT_TIMEOUT": str(args.timeout), "CT_API_KEY": key,
        })
        from agent.server import make_server, session
        with session(False) as ctx, make_server(ctx, 0, False) as server:
            worker = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
            worker.start()
            try:
                client = Client("127.0.0.1", server.server_port)
                for case in CASES:
                    status, result = client.ask(case["payload"])
                    report["cases"].append(evaluate(case, status, result))
            finally:
                server.shutdown()
                worker.join()
    finally:
        shutil.rmtree(work, ignore_errors=True)
    passed = sum(1 for item in report["cases"] if item["pass"])
    report["pass_count"] = passed
    report["total"] = len(CASES)
    report["all_pass"] = passed == len(CASES)
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0 if report["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
