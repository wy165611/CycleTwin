from hashlib import sha256

import pytest

pytest.importorskip("qdrant_client", reason="Install agent/requirements.txt for Agent tests")

from reportlab.pdfgen.canvas import Canvas

from agent.rag import BGE, Lexical, Library, chunks


def write(path, *pages):
    pdf = Canvas(str(path), invariant=True)
    for page in pages:
        pdf.drawString(20, 600, page)
        pdf.showPage()
    pdf.save()


def test_incremental_and_restart(tmp_path):
    path = tmp_path / "manual.pdf"
    write(path, "Preface", "synthetic curb inspection")
    with_library = tmp_path / "index"
    lib = Library(with_library, Lexical())
    first = lib.ingest(path)
    assert first["chunks"] == 2 and lib.ingest(path)["status"] == "unchanged"
    assert lib.db.count(lib.name).count == 2
    lib.close()
    lib = Library(with_library, Lexical())
    hit, = lib.search("curb")
    assert hit["document"] == path.name and hit["page"] == 2
    assert hit["quote"].strip() == "synthetic curb inspection"
    assert hit["sha256"] == sha256(path.read_bytes()).hexdigest()
    write(path, "replacement bridge")
    lib.ingest(path)
    assert not lib.search("curb") and lib.db.count(lib.name).count == 1
    assert lib.search("bridge")
    lib.close()
    another = Lexical()
    another.spec = "different"
    lib = Library(with_library, another)
    assert not lib.docs and not lib.search("bridge")
    lib.close()


def test_page_boundaries_and_ocr(tmp_path):
    path = tmp_path / "test.pdf"
    write(path, "a" * 350, "", "bbb")
    parts, empty = chunks(path.read_bytes())
    assert empty == [2]
    assert [(p["page"], p["start"]) for p in parts] == [(1, 0), (1, 280), (3, 0)]
    assert parts[0]["text"][-60:] == parts[1]["text"][:60]
    lib = Library(tmp_path / "db", Lexical())
    lib.ingest(path)
    write(path, "")
    assert lib.ingest(path)["status"] == "no_text_needs_ocr"
    assert lib.db.count(lib.name).count == 0 and not lib.search("bbb")
    lib.close()


def test_failed_encoding_preserves_active_generation(tmp_path, monkeypatch):
    path = tmp_path / "demo.pdf"
    write(path, "old")
    lib = Library(tmp_path / "db", Lexical())
    lib.ingest(path)
    write(path, "new")
    with monkeypatch.context() as patch:
        patch.setattr(lib.encoder, "encode", lambda values: [])
        with pytest.raises(ValueError):
            lib.ingest(path)
    assert lib.search("old") and not lib.search("new")
    lib.close()


def test_no_implicit_download(tmp_path):
    with pytest.raises(ValueError):
        BGE(tmp_path)


def test_batch_cli_redaction_limits_and_replacement(tmp_path):
    import json
    import os
    import subprocess
    import sys
    from agent.rag import MAX_PDF_BYTES

    root = tmp_path / "db"
    path = tmp_path / "private.pdf"
    write(path, "original fixture")
    lib = Library(root, Lexical())
    lib.ingest(path)
    lib.close()
    path.write_bytes(b"SECRET BYTES")
    large = tmp_path / "oversize.pdf"
    with large.open("wb") as stream:
        stream.truncate(MAX_PDF_BYTES + 1)
    good = tmp_path / "sample.pdf"
    write(good, "later fixture")

    def run(*files):
        return subprocess.run([sys.executable, "-m", "agent.rag", *files], text=True,
                              capture_output=True, env={**os.environ, "CT_INDEX": str(root),
                                                        "CT_BGE_DIR": ""})

    result = run(path, large, tmp_path / "missing.pdf", good)
    assert result.returncode == 1 and not result.stderr
    for secret in ("private", "SECRET", "oversize", "missing", str(tmp_path)):
        assert secret not in result.stdout
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    assert [r["input_index"] for r in rows] == [1, 2, 3, 4]
    assert [r["status"] for r in rows] == ["error", "error", "error", "indexed"]
    assert rows[1]["reason"] == "too_large"
    assert run(good).returncode == 0
    lib = Library(root, Lexical())
    assert lib.search("original") and lib.search("later")
    lib.close()


def test_failed_second_batch_is_invisible(tmp_path, monkeypatch):
    path = tmp_path / "test.pdf"
    write(path, "original")
    lib = Library(tmp_path / "db", Lexical())
    lib.ingest(path)
    write(path, *(["replacement"] * 33))
    encode = lib.encoder.encode

    def fail_last(texts):
        if len(texts) == 1:
            raise ValueError("synthetic failure")
        return encode(texts)

    with monkeypatch.context() as patch:
        patch.setattr(lib.encoder, "encode", fail_last)
        with pytest.raises(ValueError):
            lib.ingest(path)
    lib.close()
    lib = Library(tmp_path / "db", Lexical())
    assert lib.search("original") and not lib.search("replacement")
    lib.close()
