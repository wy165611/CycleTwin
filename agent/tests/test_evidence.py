import pytest

pytest.importorskip("qdrant_client", reason="Install agent/requirements.txt for Agent tests")

from agent.core import Context, Turn, ask
from agent.rag import Lexical, Library


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    pages = ["测试标准\n1.2.3 示例车道的宽度不得低于 2.8m。\n1.2.4 桥面应平整。",
             "条 文 说 明\n1.2.3 示例车道的宽度应为 9m。\n1.2.5 桥面应采用石材。"]
    monkeypatch.setattr("agent.rag.chunks", lambda raw: (
        [dict(page=i, start=0, text=t) for i, t in enumerate(pages, 1)], []))
    pdf = tmp_path / "fixture.pdf"
    pdf.write_bytes(b"synthetic")
    db = Library(tmp_path / "index", Lexical())
    try:
        db.ingest(pdf)
        yield Context(db, tmp_path, ())
    finally:
        db.close()


def test_direct_clause_not_candidate_score(ctx, monkeypatch):
    monkeypatch.setattr(ctx.library, "search", lambda q: [])
    result = ask(ctx, Turn(question="第 1.2.3 条示例车道的宽度是多少？"))
    ref, = result["events"][0]["data"]["citations"]
    assert ref["page"] == 1 and "2.8m" in ref["quote"] and "9m" not in ref["quote"]
    assert "原文" in result["answer"]


@pytest.mark.parametrize("query", [
    "1.2.5 桥面应采用石材吗？", "1.2.3 桥面应平整吗？", "1.2.3 示例车道的宽度不得低于 8m 吗？",
    "1.2.3 示例车道的宽度上限是多少？", "1.2.4 桥面质保多少年？",
    "1.2.3 与 1.2.4 规定了什么？", "其他市标准1.2.3示例车道的宽度是多少？",
])
def test_fail_closed(ctx, query):
    result = ask(ctx, Turn(question=query))
    assert result["status"] == "no_evidence" and "没有足够依据" in result["answer"]
    assert result["events"][0]["data"]["citations"] == []
    if query.startswith("1.2.5"):
        assert "说明" in result["answer"]
