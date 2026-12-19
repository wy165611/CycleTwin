"""Rebuild the private lexical index from the documented, SHA-256-pinned PDFs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas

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


_OCR_CHAR_REPLACE = {
    "\u2014": "-",
    "\u2013": "-",
    "\u2012": "-",
    "\u2212": "-",
    "\u2022": ".",
    "\u00b7": ".",
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2192": "->",
    "\u2264": "<=",
    "\u2265": ">=",
    "\u00b0": " deg ",
    "\u00df": "B",
    "\u00ae": "(R)",
    "\u00a2": "c",
    "\uff08": "(",
    "\uff09": ")",
    "\uff1a": ":",
    "\uff0c": ",",
    "\uff1b": ";",
    "\u3002": ".",
}

_SWIFT_VISION_OCR = r"""
import AppKit
import Foundation
import Vision

let args = CommandLine.arguments
let imgPath = args[1]
let oriName = args[2]
let oriMap: [String: CGImagePropertyOrientation] = [
    "up": .up,
    "left": .left,
    "right": .right,
    "down": .down,
]
let ori = oriMap[oriName] ?? .up
guard let img = NSImage(contentsOfFile: imgPath),
      let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    fputs("failed to load image\n", stderr)
    exit(1)
}
let req = VNRecognizeTextRequest()
req.recognitionLevel = .accurate
req.recognitionLanguages = ["en-US", "zh-Hans"]
req.usesLanguageCorrection = true
let handler = VNImageRequestHandler(cgImage: cg, orientation: ori, options: [:])
try handler.perform([req])
let items: [(y: CGFloat, x: CGFloat, text: String)] = (req.results ?? []).compactMap { obs in
    guard let cand = obs.topCandidates(1).first else { return nil }
    let text = cand.string.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !text.isEmpty else { return nil }
    return (y: obs.boundingBox.midY, x: obs.boundingBox.minX, text: text)
}
let sortedByY = items.sorted { $0.y > $1.y }
var rows: [[(y: CGFloat, x: CGFloat, text: String)]] = []
for item in sortedByY {
    if let last = rows.indices.last, abs(rows[last][0].y - item.y) < 0.012 {
        rows[last].append(item)
    } else {
        rows.append([item])
    }
}
for row in rows {
    print(row.sorted { $0.x < $1.x }.map { $0.text }.joined(separator: "  "))
}
"""


def _sanitize_ocr_line(line: str) -> str:
    for src, dst in _OCR_CHAR_REPLACE.items():
        line = line.replace(src, dst)
    cleaned = "".join(ch if 32 <= ord(ch) < 127 else " " for ch in line)
    return re.sub(r"\s+", " ", cleaned).strip()


def _ocr_image(img_path: Path, orientation: str) -> str:
    if sys.platform == "darwin" and shutil.which("swift"):
        proc = subprocess.run(
            ["swift", "-", str(img_path), orientation],
            input=_SWIFT_VISION_OCR,
            text=True,
            capture_output=True,
            check=True,
        )
        return proc.stdout
    target = img_path
    if orientation in ("left", "right"):
        from PIL import Image
        angle = 90 if orientation == "left" else -90
        rotated = img_path.with_name(f"{img_path.stem}_rot.png")
        with Image.open(img_path) as im:
            im.rotate(angle, expand=True).save(rotated)
        target = rotated
    proc = subprocess.run(
        ["tesseract", str(target), "stdout", "-l", "eng+chi_sim", "--psm", "6"],
        text=True,
        capture_output=True,
        check=True,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"},
    )
    return proc.stdout


def _text_overlay(text: str, width: float, height: float):
    buf = io.BytesIO()
    canvas = Canvas(buf, pagesize=(width, height), invariant=True)
    text_obj = canvas.beginText()
    text_obj.setTextOrigin(18, max(24, height - 24))
    text_obj.setFont("Helvetica", 8)
    text_obj.setTextRenderMode(3)  # Invisible searchable text layer.
    lines = [ln for ln in (_sanitize_ocr_line(raw) for raw in text.splitlines()) if ln]
    if lines:
        leading = max(4.0, min(11.0, (height - 48) / max(len(lines), 1)))
        text_obj.setLeading(leading)
        for ln in lines:
            text_obj.textLine(ln)
    canvas.drawText(text_obj)
    canvas.save()
    buf.seek(0)
    return PdfReader(buf).pages[0]


def apply_ocr_pages(path: Path, pages_map: dict, work: Path) -> Path:
    """Attach invisible OCR text layers only to the listed 1-based image pages."""
    ocr_texts = {}
    for page_key, orientation in sorted(pages_map.items(), key=lambda kv: int(kv[0])):
        page_no = int(page_key)
        if orientation not in ("up", "left", "right", "down"):
            raise ValueError(f"unsupported OCR orientation {orientation!r} on page {page_no}")
        stem = work / f"ocr_p{page_no:04d}"
        run(["pdftoppm", "-png", "-r", "300", "-f", str(page_no), "-l", str(page_no),
             "-singlefile", str(path), str(stem)])
        ocr_texts[page_no] = _ocr_image(stem.with_suffix(".png"), orientation)
    reader = PdfReader(path)
    writer = PdfWriter()
    for page_no, page in enumerate(reader.pages, 1):
        if page_no in ocr_texts:
            overlay = _text_overlay(ocr_texts[page_no], float(page.mediabox.width),
                                    float(page.mediabox.height))
            page.merge_page(overlay)
        writer.add_page(page)
    out = work / f"{path.stem}__ocr_pages.pdf"
    with out.open("wb") as stream:
        writer.write(stream)
    return out


def prepare(path, d, work):
    kind = d.get("preprocess")
    result = path
    if kind:
        result = work / f"{path.stem}__{kind}.pdf"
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
    ocr_pages = d.get("ocr_pages")
    if ocr_pages:
        result = apply_ocr_pages(result, ocr_pages, work)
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
                                                 original_end=end, chunks=stats["chunks"],
                                                 no_text_pages=stats["no_text_pages"]))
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
