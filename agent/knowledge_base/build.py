"""Rebuild the private lexical index from the documented, SHA-256-pinned PDFs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from pypdf import PdfReader, PdfWriter

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from agent import rag


def run(argv, **kw):
    subprocess.run(argv, check=True, **kw)


def verify(path, entry):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != entry["bytes"]:
        return False
    with path.open("rb") as f:
        if not f.read(1024).lstrip().startswith(b"%PDF-"):
            return False
        f.seek(0)
        return hashlib.file_digest(f, "sha256").hexdigest() == entry["sha256"]


def original(d, folder, download):
    name = d["filename"]
    if Path(name).name != name or not name.endswith(".pdf"):
        raise ValueError("invalid PDF filename")
    path = folder / name
    if path.exists() or path.is_symlink():
        if not verify(path, d):
            raise ValueError("local PDF mismatches manifest; preserved unchanged")
        return path
    if not download:
        raise ValueError("PDF missing; supply the original or use --download")
    url = urlsplit(d["url"])
    if url.scheme != "https" or not url.hostname or url.username or url.password:
        raise ValueError("expected a public HTTPS source")
    with TemporaryDirectory(prefix="ct-download-", dir=folder) as td:
        tmp = Path(td) / "source.pdf"
        run(["curl", "--disable", "--fail", "--silent", "--show-error", "--location",
             "--proto", "=https", "--proto-redir", "=https", "--max-redirs", "5",
             "--connect-timeout", "15", "--max-time", "180",
             "--max-filesize", str(d["bytes"]), "--output", str(tmp), "--", d["url"]])
        if not verify(tmp, d):
            raise ValueError("download does not match the recorded PDF size and SHA-256")
        os.link(tmp, path)
    return path


def prepare(path, d, work):
    kind = d.get("preprocess")
    result = work / f"{path.stem}__{kind}.pdf"
    if not kind:
        return path
    if kind == "render":
        run(["pdftocairo", "-pdf", str(path), str(result)])
    elif kind == "compress":
        run(["gs", "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=pdfwrite",
             "-dPDFSETTINGS=/ebook", f"-sOutputFile={result}", str(path)])
    elif kind == "ocr":
        def page(i):
            stem = work / f"p{i:04d}"
            run(["pdftoppm", "-jpeg", "-r", "145", "-f", str(i), "-l", str(i),
                 "-singlefile", str(path), str(stem)])
            pdf = stem.with_suffix(".pdf")
            with stem.with_suffix(".jpg").open("rb") as img, pdf.open("wb") as out:
                run(["tesseract", "stdin", "stdout", "-l", "chi_sim+eng", "pdf"],
                    stdin=img, stdout=out, env={**os.environ, "OMP_THREAD_LIMIT": "1"})
            return pdf
        writer = PdfWriter()
        with ThreadPoolExecutor(max_workers=4) as pool:
            for pdf in pool.map(page, range(1, d["pages"] + 1)):
                writer.append(pdf)
        writer.write(result)
    else:
        raise ValueError(f"unknown preprocessing {kind!r}")
    return result


def pieces(path, reader, lo, hi, work):
    if lo == 0 and hi == len(reader.pages) and path.stat().st_size <= rag.MAX_PDF_BYTES:
        yield path, lo + 1, hi
        return
    piece = work / f"{path.stem}__orig-p{lo+1:03d}-{hi:03d}.pdf"
    writer = PdfWriter()
    for p in reader.pages[lo:hi]:
        writer.add_page(p)
    writer.write(piece)
    if piece.stat().st_size <= rag.MAX_PDF_BYTES:
        yield piece, lo + 1, hi
    elif hi - lo == 1:
        raise ValueError("single original page exceeds importer limit")
    else:
        piece.unlink()
        mid = (lo + hi) // 2
        yield from pieces(path, reader, lo, mid, work)
        yield from pieces(path, reader, mid, hi, work)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pdf-dir", type=Path, required=True)
    ap.add_argument("--index", type=Path, required=True)
    ap.add_argument("--download", action="store_true", help="fetch missing verified originals")
    args = ap.parse_args()
    pdfs, index = args.pdf_dir.resolve(), args.index.resolve()
    if any(p == REPO or REPO in p.parents for p in (pdfs, index)):
        ap.error("keep originals and index outside the repository")
    if pdfs == index or pdfs in index.parents or index in pdfs.parents:
        ap.error("use separate directories for PDFs and index")
    docs = json.loads(Path(__file__).with_name("sources.json").read_text())["documents"]
    os.environ.update(CT_INDEX=str(index), CT_BGE_DIR="")
    pdfs.mkdir(parents=True, exist_ok=True)
    index.mkdir(parents=True, exist_ok=True)
    lib = rag.configured()
    report = []
    try:
        for d in docs:
            row = {"original": d["filename"], "parts": []}
            try:
                raw = original(d, pdfs, args.download)
                with TemporaryDirectory(prefix="ct-prepare-") as td:
                    work = Path(td)
                    ready = prepare(raw, d, work)
                    reader = PdfReader(ready)
                    if len(reader.pages) != d["pages"]:
                        raise ValueError("PDF page count mismatch")
                    for part, start, end in pieces(ready, reader, 0, d["pages"], work):
                        stats = lib.ingest(part)
                        row["parts"].append(dict(document=part.name, original_start=start,
                                                 original_end=end, chunks=stats["chunks"]))
                if not any(p["chunks"] for p in row["parts"]):
                    raise ValueError("no searchable text")
                row["status"] = "indexed"
            except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
                row.update(status="failed", error=str(exc))
            report.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
        out = index / "source-report.json"
        tmp = out.with_suffix(".tmp")
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(out)
    finally:
        lib.close()
    count = sum(x["status"] == "indexed" for x in report)
    print(f"Indexed {count}/{len(docs)} source PDFs.")
    return 0 if count == len(docs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
