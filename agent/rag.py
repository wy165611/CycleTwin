"""Offline PDF ingestion. Only the operator CLI can mutate this local index."""
import argparse
from collections import Counter
from hashlib import file_digest, sha256
from io import BytesIO
import json
import logging
import warnings
import os
from pathlib import Path
import re
from uuid import NAMESPACE_URL, uuid5

from pypdf import PdfReader
from qdrant_client import QdrantClient, models as q


MAX_PDF_BYTES = 16 * 1024 * 1024


class PDFTooLarge(ValueError):
    pass


class Lexical:
    """Deterministic CPU baseline, not a semantic model."""
    size = 4096
    spec = "terms-v1"

    def encode(self, texts):
        result = []
        for text in texts:
            tokens = re.findall(r"[a-z0-9]+|[\u3400-\u9fff]", text.lower())
            pairs = [a + b for a, b in zip(tokens, tokens[1:]) if not a.isascii() and not b.isascii()]
            vector = [0.0] * self.size
            for token, n in Counter(tokens + pairs * 2).items():
                vector[int.from_bytes(sha256(token.encode()).digest()[:4]) % self.size] += n
            result.append(vector)
        return result


class BGE:
    """Use only a local, trusted BGE-M3 SentenceTransformer export."""
    def __init__(self, directory):
        root = Path(directory)
        if not root.is_dir() or not (root / "modules.json").is_file():
            raise ValueError("provide a local BGE-M3 directory")
        os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                          HF_HUB_DISABLE_TELEMETRY="1", CUDA_VISIBLE_DEVICES="")
        from sentence_transformers import SentenceTransformer

        digest = sha256()
        for path in sorted(root.rglob("*")):
            if path.is_file():
                digest.update(str(path.relative_to(root)).encode())
                with path.open("rb") as stream:
                    digest.update(file_digest(stream, "sha256").digest())
        self.model = SentenceTransformer(str(root.resolve()), device="cpu",
                                         local_files_only=True, trust_remote_code=False)
        self.size = self.model.get_sentence_embedding_dimension()
        self.spec = "bge-m3-dense-v1:" + digest.hexdigest()

    def encode(self, texts):
        return self.model.encode(texts, normalize_embeddings=True, show_progress_bar=False,
                                 batch_size=4).tolist()


def chunks(raw):
    reader = PdfReader(BytesIO(raw))
    if reader.is_encrypted:
        raise ValueError("encrypted PDF unsupported")
    parts, empty = [], []
    for page_no, page in enumerate(reader.pages, 1):
        text = page.extract_text() or ""
        if not text.strip():
            empty.append(page_no)
        for start in range(0, len(text), 280):
            piece = text[start:start + 340]
            if piece.strip():
                parts.append(dict(page=page_no, start=start, text=piece))
            if start + 340 >= len(text):
                break
    return parts, empty


def version_filter(ids):
    return q.Filter(must=[q.FieldCondition(key="version", match=q.MatchAny(any=ids))])


class Library:
    def __init__(self, root, encoder):
        self.encoder = encoder
        spec = f"{encoder.spec}:{encoder.size}:pdf-v1:340:60"
        self.name = "pdf_" + sha256(spec.encode()).hexdigest()
        root = Path(root)
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = QdrantClient(path=str(root / "vectors"))
        self.manifest = root / (self.name + ".json")
        self.docs = {}
        if not self.db.collection_exists(self.name):
            self.db.create_collection(self.name, vectors_config=q.VectorParams(
                size=encoder.size, distance=q.Distance.COSINE))
        elif self.manifest.exists():
            self.docs = json.loads(self.manifest.read_text(encoding="utf-8"))

    def close(self):
        self.db.close()

    def ingest(self, path):
        if path.is_symlink() or not path.is_file() or path.suffix.lower() != ".pdf":
            raise ValueError("expected a local PDF")
        with path.open("rb") as stream:
            raw = stream.read(MAX_PDF_BYTES + 1)
        if len(raw) > MAX_PDF_BYTES:
            raise PDFTooLarge("PDF exceeds size limit")
        digest = sha256(raw).hexdigest()
        old = self.docs.get(path.name)
        if old and old["sha256"] == digest:
            return dict(status="unchanged", **old)
        parts, empty = chunks(raw)
        version = str(uuid5(NAMESPACE_URL, path.name + ":" + digest))
        for start in range(0, len(parts), 32):
            batch = parts[start:start + 32]
            vectors = self.encoder.encode([part["text"] for part in batch])
            points = [q.PointStruct(
                id=str(uuid5(NAMESPACE_URL, f"{version}:{part['page']}:{part['start']}")),
                vector=vector, payload=dict(part, version=version, title=path.name, sha256=digest)
            ) for part, vector in zip(batch, vectors, strict=True)]
            self.db.upsert(self.name, points, wait=True)
        # Publish only complete revisions. Queries never search inactive generations.
        item = dict(sha256=digest, version=version, chunks=len(parts), no_text_pages=empty)
        updated = {**self.docs, path.name: item}
        temp = self.manifest.with_suffix(".tmp")
        temp.write_text(json.dumps(updated, sort_keys=True), encoding="utf-8")
        temp.replace(self.manifest)
        self.docs = updated
        if old:
            self.db.delete(self.name, q.FilterSelector(filter=version_filter([old["version"]])),
                           wait=True)
        return dict(status="indexed" if parts else "no_text_needs_ocr", **item)

    def search(self, question, limit=3):
        active = [d["version"] for d in self.docs.values() if d["chunks"]]
        if not active:
            return []
        hits = self.db.query_points(
            self.name, query=self.encoder.encode([question])[0], query_filter=version_filter(active),
            limit=limit, score_threshold=0.08 if isinstance(self.encoder, Lexical) else 0.5,
            with_payload=True).points
        if isinstance(self.encoder, Lexical):
            terms = re.findall(r"[a-z0-9]+", question.lower())
            terms += re.findall(r"(?=([\u3400-\u9fff]{2}))", question)
            hits = [p for p in hits if any(t in p.payload["text"].lower() for t in terms)]
        return [dict(id=str(p.id), document=p.payload["title"], page=p.payload["page"],
                     start=p.payload["start"], sha256=p.payload["sha256"],
                     quote=p.payload["text"], score=round(p.score, 5)) for p in hits]


def configured():
    weights = os.getenv("CT_BGE_DIR")
    return Library(os.environ["CT_INDEX"], BGE(weights) if weights else Lexical())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path, nargs="+")
    args = parser.parse_args()
    if not os.getenv("CT_INDEX"):
        parser.error("set CT_INDEX to a private index directory")
    # CLI only. PDF parser diagnostics may include excerpts of untrusted bytes.
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    failed = False
    try:
        library = configured()
        try:
            for index, pdf in enumerate(args.pdf, 1):
                try:
                    result = dict(document=pdf.name, **library.ingest(pdf))
                except Exception as exc:
                    failed = True
                    reason = "too_large" if isinstance(exc, PDFTooLarge) else "import_failed"
                    result = dict(status="error", reason=reason)
                print(json.dumps(dict(input_index=index, **result)))
        finally:
            library.close()
    except Exception:
        parser.error("index unavailable: check local settings, files and lock")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
