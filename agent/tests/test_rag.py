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
