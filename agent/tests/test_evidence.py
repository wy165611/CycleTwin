import pytest

pytest.importorskip("qdrant_client", reason="Install agent/requirements.txt for Agent tests")

from agent.core import Context, Turn, ask
from agent.evidence import contains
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


@pytest.fixture
def paraphrase(tmp_path, monkeypatch):
    pages = ["测试标准\n3.1.2 分隔带内的绿篱高度不宜小于 0.8m。\n"
             "3.1.3 阻车桩应设置夜间反光标记。\n"
             "3.1.4 路口通行空间的分配应按照行人、非机动车的优先次序。\n"
             "3.1.5 树池边框的内距不宜小于 1.2m。\n"
             "3.1.7 平面交叉口不应设置右转渠化岛，已经设置的应取消。\n"
             "3.1.8 城市道路附近设置绿道的，不应取消城市道路两侧的非机动车道。\n"
             "3.1.9 人行道路面应连续、平整。符合透水要求的人行道应采用透水铺装路面。\n"
             "3.1.10 非机动车道路面应平整、耐磨，宜采用透水沥青路面。\n"
             "3.1.11 设计速度大于 40km/h 的道路应设置隔离设施。非机动车道宽度不应小于 2.5m。\n"
             "3.2.1 路内停车泊位应设置缓冲区，缓冲区宽度不宜小于 0.5m。\n"
             "3.2.2 自行车专用路的设计速度不应大于 20km/h。\n"
             "3.2.3 圆曲线上的红线加宽应设置在圆曲线的内侧，条件受限的，可设置在圆曲线两侧。\n"
             "3.2.4 自行车专用路的设计速度不应大于 20km/h，并应设置相应的交通安全、排水、照明等设施。\n"
             "3.2.5 进口道外侧分隔带端头的距离应为 1.0m～1.5m，出口道外侧分隔带端头的距离应为 3.0m～4.0m。\n"
             "3.2.6 各级城市道路两侧应设置人行道，宽度不应小于 2m。\n"
             "3.2.7 自行车专用路应设置排水设施，并应设置照明设施。",
             "条 文 说 明\n3.1.6 分隔带内的绿篱高度应为 1.5m。"]
    monkeypatch.setattr("agent.rag.chunks", lambda raw: (
        [dict(page=i, start=0, text=t) for i, t in enumerate(pages, 1)], []))
    pdf = tmp_path / "paraphrase.pdf"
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


@pytest.mark.parametrize("query,clause", [
    ("第 3.1.2 条分隔带内绿篱高度不宜小于多少？", "3.1.2"),
    ("第 3.1.3 条阻车桩要设置夜间反光标记吗？", "3.1.3"),
    ("第 3.1.4 条路口通行空间的分配应按照什么优先顺序？", "3.1.4"),
    ("第 3.1.5 条树池边框内距不宜小于多少？", "3.1.5"),
])
def test_paraphrase_keeps_body(paraphrase, query, clause):
    result = ask(paraphrase, Turn(question=query))
    ref, = result["events"][0]["data"]["citations"]
    assert result["status"] == "ok" and ref["page"] == 1 and ref["quote"].startswith(clause)


@pytest.mark.parametrize("query", [
    "第 3.1.2 条分隔带内的绿篱高度不宜大于多少？",
    "第 3.1.6 条分隔带内的绿篱高度应是多少？",
])
def test_paraphrase_does_not_widen_evidence(paraphrase, query):
    result = ask(paraphrase, Turn(question=query))
    assert result["status"] == "no_evidence"
    assert result["events"][0]["data"]["citations"] == []
    if "3.1.6" in query:
        assert "说明" in result["answer"]


@pytest.mark.parametrize("query", [
    "第 3.1.7 条平面交叉口要设置右转渠化岛。",
    "第 3.1.8 条应取消城市道路两侧非机动车道。",
])
def test_opposite_premise_not_cited(paraphrase, query):
    result = ask(paraphrase, Turn(question=query))
    assert result["status"] == "no_evidence"
    assert result["events"][0]["data"]["citations"] == []


def test_neutral_question_cites_negated_clause(paraphrase):
    result = ask(paraphrase, Turn(question="第 3.1.7 条平面交叉口能否设置右转渠化岛？"))
    ref, = result["events"][0]["data"]["citations"]
    assert result["status"] == "ok" and "不应设置" in ref["quote"]


@pytest.mark.parametrize("query,clause", [
    ("符合透水要求的人行道应采用什么路面？", "3.1.9"),
    ("非机动车道路面宜采用什么路面？", "3.1.10"),
])
def test_later_sentence_and_comma_clause(paraphrase, query, clause):
    result = ask(paraphrase, Turn(question=query))
    ref, = result["events"][0]["data"]["citations"]
    assert result["status"] == "ok" and ref["quote"].startswith(clause)


def test_condition_not_borrowed_across_sentences(paraphrase):
    result = ask(paraphrase, Turn(question="设计速度大于 40km/h 时非机动车道宽度不应小于多少？"))
    assert result["status"] == "no_evidence"
    assert result["events"][0]["data"]["citations"] == []


@pytest.mark.parametrize("query", [
    "第 3.2.1 条路内停车泊位的宽度不宜小于 0.5m 吗？",
    "第 3.2.2 条自行车专用路的设计速度不应大于 20km 吗？",
    "第 3.2.3 条条件受限时，圆曲线的红线加宽应设置在圆曲线的内侧。",
])
def test_scattered_or_prefix_evidence_rejected(paraphrase, query):
    result = ask(paraphrase, Turn(question=query))
    assert result["status"] == "no_evidence"
    assert result["events"][0]["data"]["citations"] == []


@pytest.mark.parametrize("query,clause,needle", [
    ("第 3.2.1 条缓冲区宽度不宜小于多少？", "3.2.1", "0.5m"),
    ("第 3.2.2 条自行车专用路的设计速度不应大于 20km/h 吗？", "3.2.2", "km/h"),
    ("第 3.2.3 条圆曲线的红线加宽应设置在圆曲线的哪一侧？", "3.2.3", "内侧"),
    ("第 3.2.3 条条件受限时可设置在圆曲线两侧吗？", "3.2.3", "两侧"),
])
def test_coherent_requirement_and_full_unit(paraphrase, query, clause, needle):
    result = ask(paraphrase, Turn(question=query))
    ref, = result["events"][0]["data"]["citations"]
    assert result["status"] == "ok" and ref["quote"].startswith(clause) and needle in ref["quote"]


def test_conjunct_does_not_lend_its_object(paraphrase):
    counter = ask(paraphrase, Turn(question="第 3.2.4 条照明设施的设计速度不应大于 20km/h 吗？"))
    assert counter["status"] == "no_evidence"
    assert counter["events"][0]["data"]["citations"] == []
    control = ask(paraphrase, Turn(question="第 3.2.4 条自行车专用路的设计速度不应大于 20km/h 吗？"))
    ref, = control["events"][0]["data"]["citations"]
    assert control["status"] == "ok" and ref["quote"].startswith("3.2.4")


def test_shared_subject_still_inherits(paraphrase):
    result = ask(paraphrase, Turn(question="第 3.2.7 条自行车专用路要设置什么照明？"))
    ref, = result["events"][0]["data"]["citations"]
    assert result["status"] == "ok" and "照明" in ref["quote"]


def test_swapped_object_and_missing_subject_refuse(paraphrase):
    swapped = ask(paraphrase, Turn(question="第 3.2.5 条出口道外侧分隔带端头的距离应为 1.0m～1.5m 吗？"))
    assert swapped["status"] == "no_evidence"
    assert swapped["events"][0]["data"]["citations"] == []
    control = ask(paraphrase, Turn(question="第 3.2.5 条出口道外侧分隔带端头的距离应为 3.0m～4.0m 吗？"))
    ref, = control["events"][0]["data"]["citations"]
    assert control["status"] == "ok" and ref["quote"].startswith("3.2.5")
    unclear = ask(paraphrase, Turn(question="第 3.2.6 条人行道的宽度不应小于 2m 吗？"))
    assert unclear["status"] == "no_evidence"
    assert unclear["events"][0]["data"]["citations"] == []


def test_contains_bounds():
    assert contains("路面标识", "路面自行车标识")
    assert contains("绿篱高度不宜小于", "绿篱高度不宜小于 0.8m")
    assert not contains("绿篱高度不宜大于", "绿篱高度不宜小于")
    assert not contains("应取消城市道路两侧非机动车道", "不应取消城市道路两侧非机动车道")
    assert contains("设置右转渠化岛", "不应设置右转渠化岛")
    assert contains("中断", "不得中断")  # a neutral predicate may sit in a prohibition
    assert not contains("应中断", "不得中断")
    assert contains("绿篱高度", "绿篱高度")  # short terms still match exactly
    assert not contains("甲乙丙", "甲乙一丙")
    assert not contains("甲乙丙丁", "甲乙一二三四丙丁")
