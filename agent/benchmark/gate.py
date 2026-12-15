"""Replay /ask against an isolated four-PDF index. Export only citation metadata."""
import argparse
import csv
from hashlib import sha256
import json
import sys
from pathlib import Path
from threading import Thread

import httpx
from pypdf import PdfReader

from agent.benchmark.run import SOURCES, prepare, require
from agent.server import make_server, session


def replay(ctx, corpus, review=False, suite=None):
    prepare(corpus, download=False)
    docs = ctx.library.docs
    require(set(docs) == {k + ".pdf" for k in SOURCES}, "use a dedicated four-file index")
    pages = {}
    for key, entry in SOURCES.items():
        name = key + ".pdf"
        require(docs[name]["sha256"] == entry["sha256"], "unexpected index revision")
        pages[name] = [p.extract_text() for p in PdfReader(corpus / name).pages]
    rows = {}
    with Path(suite or Path(__file__).with_name("evidence.psv")).open(encoding="utf8") as stream:
        cases = list(csv.DictReader(stream, delimiter="|"))
    with make_server(ctx, 0, False) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        worker = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        worker.start()
        try:
            with httpx.Client(base_url=url, headers={"Origin": url}, trust_env=False,
                              timeout=30) as client:
                for case in cases:
                    response = client.post("/ask", json={"question": case["question"],
                                                         "intent": "knowledge"})
                    response.raise_for_status()
                    result = response.json()
                    event, = result["events"]
                    data = event["data"]
                    refs = data["citations"]
                    require(result["status"] == ("ok" if refs else "no_evidence"), "bad status")
                    citations = []
                    for ref in refs:
                        name, page = ref["document"], ref["page"]
                        start, quote = ref["start"], ref["quote"]
                        require(ref["sha256"] == docs[name]["sha256"] and 1 <= page <= len(pages[name])
                                and start >= 0 and quote
                                and pages[name][page-1][start:start+len(quote)] == quote, "bad span")
                        citations.append([name, page, start, len(quote), sha256(quote.encode()).hexdigest()])
                    if review and refs:
                        print(case["id"], refs[0]["quote"], file=sys.stderr)
                    rows[case["id"]] = dict(status=result["status"], reason=data.get("reason"),
                                            citations=citations)
        finally:
            server.shutdown()
            worker.join()
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("--review", action="store_true", help="local only: show first excerpt on stderr")
    parser.add_argument("--questions", type=Path,
                        help="question set in the frozen id|document|page|anchor|question|reference form")
    args = parser.parse_args()
    with session(False) as ctx:
        require(not ctx.allowed and ctx.router is None, "disable datasets and model routing")
        print(json.dumps(replay(ctx, args.corpus, args.review, args.questions), sort_keys=True))
