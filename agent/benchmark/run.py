"""Evaluate a frozen corpus without emitting PDF text or keeping an index."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from pypdf import PdfReader

from agent.rag import Library, Lexical, MAX_PDF_BYTES

HERE = Path(__file__).parent
SOURCES = json.loads((HERE / "sources.json").read_text())


def questions():
    with (HERE / "questions.psv").open(encoding="utf8") as stream:
        return list(csv.DictReader(stream, delimiter="|"))


def verify(path, meta):
    if (not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_PDF_BYTES
            or sha256(path.read_bytes()).hexdigest() != meta["sha256"]):
        raise ValueError(f"{path.name}: file missing, unsafe or hash mismatch")


def prepare(root, download):
    for key, meta in SOURCES.items():
        path = root / (key + ".pdf")
        if download and not path.exists():
            with urlopen(meta["url"], timeout=60) as response:
                raw = response.read(MAX_PDF_BYTES + 1)
            if sha256(raw).hexdigest() != meta["sha256"]:
                raise ValueError(f"{key}: download hash mismatch")
            with path.open("xb") as stream:
                stream.write(raw)
        verify(path, meta)


def require(ok, label):
    if not ok:
        raise ValueError(label)


def evaluate(root, db):
    pages = {}
    counts = {}
    for key, meta in SOURCES.items():
        path = root / (key + ".pdf")
        pages[key] = [p.extract_text() for p in PdfReader(path).pages]
        require(len(pages[key]) == meta["pages"], key)
        counts[key] = db.ingest(path)["chunks"]
        require(db.ingest(path)["status"] == "unchanged", key)
    require(db.db.count(db.name).count == sum(counts.values()), "duplicate points")
    results, groups = {}, {}
    for row in questions():
        key = row["document"]
        if key:
            target = int(row["page"])
            require(row["anchor"] in " ".join(pages[key][target - 1].split()), row["id"])
        hits = db.search(row["question"])
        ranks, locations = [], []
        for rank, hit in enumerate(hits, 1):
            name = Path(hit["document"]).stem
            page, start, quote = hit["page"], hit["start"], hit["quote"]
            located = (name in pages and hit["document"] == name + ".pdf"
                       and SOURCES[name]["sha256"] == hit["sha256"]
                       and 1 <= page <= len(pages[name]) and start >= 0 and bool(quote)
                       and pages[name][page-1][start:start+len(quote)] == quote)
            locations.append(located)
            if key and hit["document"] == key + ".pdf" and page == target:
                ranks.append(rank)
        results[row["id"]] = dict(rank=min(ranks, default=None),
            hits=[[h["document"], h["page"], h["score"]] for h in hits])
        group = groups.setdefault(row["language"], Counter())
        group.update(n=1, top1=int(1 in ranks), top3=int(bool(ranks)), empty=int(not hits),
                     located=sum(locations), returned=len(hits))
    return dict(chunks=counts, groups=groups, results=results)


def replace_check(root, db, tmp):
    # Same temporary basename, two different unmodified real files, after scoring.
    path = tmp / "revision.pdf"
    for key in ("uav", "delft"):
        shutil.copyfile(root / (key + ".pdf"), path)
        item = db.ingest(path)
    from qdrant_client import models
    selector = models.Filter(must=[models.FieldCondition(
        key="title", match=models.MatchValue(value=path.name))])
    points, more = db.db.scroll(db.name, scroll_filter=selector, limit=item["chunks"] + 1)
    require(not more and len(points) == item["chunks"] > 0 and
            all(p.payload["sha256"] == SOURCES["delft"]["sha256"] for p in points),
            "stale revision")
    return len(points)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("--download", action="store_true", help="fetch missing public PDFs")
    args = parser.parse_args()
    if args.corpus.resolve().is_relative_to(HERE.parents[1]):
        parser.error("keep corpus outside the repository")
    args.corpus.mkdir(parents=True, exist_ok=True, mode=0o700)
    prepare(args.corpus, args.download)
    with TemporaryDirectory() as folder:
        tmp = Path(folder)
        db = Library(tmp / "index", Lexical())
        try:
            report = evaluate(args.corpus, db)
            report["replacement_points"] = replace_check(args.corpus, db, tmp)
            print(json.dumps(report, sort_keys=True))
        finally:
            db.close()


if __name__ == "__main__":
    main()
