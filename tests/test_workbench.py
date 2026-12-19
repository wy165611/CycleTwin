"""Integration coverage of the combined system, independent of a GPU or FFmpeg."""
from contextlib import contextmanager
from dataclasses import replace
from http.client import HTTPConnection
import json
from pathlib import Path
from socket import create_connection
from threading import Thread

import pytest

pytest.importorskip("qdrant_client", reason="Install agent/requirements.txt for workbench tests")

from agent.core import Parameters
from agent.server import make_server, session
from workbench import api, reports

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@contextmanager
def running(ctx, *, demo=True, integrated=True):
    with make_server(ctx, 0, demo, workbench=api if integrated else None) as server:
        worker = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        host, port = server.server_address

        def request(path, data=None, **headers):
            conn = HTTPConnection(host, port, timeout=5)
            try:
                defaults = {"Origin": f"http://{host}:{port}", "Content-Type": "application/json"}
                body = json.dumps(data) if isinstance(data, (dict, list)) else data
                conn.request("GET" if data is None else "POST", path, body, defaults | headers)
                response = conn.getresponse()
                raw = response.read()
                assert response.getheader("Cache-Control") == "no-store"
                assert "frame-ancestors 'none'" in response.getheader("Content-Security-Policy")
                if response.getheader("Content-Type").startswith("application/json"):
                    return response.status, json.loads(raw)
                return response.status, raw.decode()
            finally:
                conn.close()

        try:
            yield request
        finally:
            server.shutdown()
            worker.join()


@pytest.fixture()
def web():
    with session(True) as ctx, running(ctx) as request:
        yield request


def test_separate_entry_points_and_no_static_directory_access(web):
    status, page = web("/")
    assert status == 200 and "研究工作台" in page and 'href="/agent"' in page
    assert 'id="composer"' not in page
    assert 'id="composer"' in web("/agent")[1]
    for path in (*api.ASSETS, "/app.js", "/style.css"):
        assert web(path)[0] == 200, path
    for path in ("/api/overview", "/workbench/", "/workbench/api.py",
                 "/workbench/../agent/server.py", "/examples/central.json", "/agent?dataset=demo"):
        assert web(path)[0] == 404, path
    assert web("/", Host="not-local.invalid")[0] == 403


def test_standalone_agent_does_not_mount_workbench():
    with session(True) as ctx, running(ctx, integrated=False) as request:
        assert 'id="composer"' in request("/")[1]
        assert request("/status")[1]["datasets"] == ["demo"]
        assert request("/api/overview", {"dataset": "demo"})[0] == 404
        assert request("/agent")[0] == 404


def test_speculative_connection_cannot_block_the_workspace():
    with session(True) as ctx, make_server(ctx, 0, True, workbench=api) as server:
        worker = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        try:
            with create_connection(server.server_address, timeout=2):
                client = HTTPConnection(*server.server_address, timeout=2)
                try:
                    client.request("GET", "/status")
                    assert client.getresponse().status == 200
                finally:
                    client.close()
        finally:
            server.shutdown()
            worker.join()


@pytest.mark.parametrize("dataset,clear,loss", [("demo", 0.9, .64), ("curb", 1.8, .28)])
def test_authoritative_geometry_and_metrics(web, dataset, clear, loss):
    status, result = web("/api/overview", {"dataset": dataset})
    assert status == 200 and result["demo"]
    g = result["geometry"]
    assert [r["s_m"] for r in g["sections"]] == [0, 3, 6]
    assert len(g["sweep"]) == 61
    assert g["sections"][1] == g["sweep"][30]
    assert g["sections"][1]["max_clear_m"] == pytest.approx(clear)
    assert g["sections"][1]["loss_ratio"] == pytest.approx(loss)
    assert g["sweep"][19]["max_clear_m"] == 2.5
    assert g["sweep"][20]["max_clear_m"] == pytest.approx(clear)
    assert g["sweep"][41]["max_clear_m"] == 2.5
    assert g["distresses"][0]["depth_m"] is None
    c = result["cycling"]
    assert c["cohort"]["included"] == 4 and c["total"] == 5
    assert c["metrics"]["crossing"]["rate"] == pytest.approx(1 / 3)
    assert c["metrics"]["crossing"]["unknown"] == 1
    assert c["metrics"]["slowdown"]["denominator"] == 4
    assert "observations" not in c
    # A real, bounded Agent session can query the same dataset from /agent.
    sid = web("/session", {})[1]["session_id"]
    code, answer = web("/ask", {"question": "查询病害记录", "dataset": dataset,
                                "intent": "distress", "session_id": sid})
    assert code == 200 and answer["events"][0]["data"]["sha256"] == g["sha256"]
    assert web("/session/" + sid)[0] == 200


@pytest.mark.parametrize("body", [
    {}, [], {"dataset": "demo", "path": "x"}, {"dataset": "../demo"}, {"dataset": 2},
    '{"dataset":"demo","dataset":"curb"}', "x" * 8193,
])
def test_reject_invalid_requests(web, body):
    assert web("/api/overview", body)[0] == 400


def test_same_origin_and_dataset_guards(web):
    for action in api.ACTIONS:
        assert web(action, {}, Origin="null")[0] == 403
        assert web(action, {}, Host="example.invalid")[0] == 403
        assert web(action, {}, **{"Content-Type": "text/plain"})[0] == 403
    assert web("/api/overview", {"dataset": "private"})[0] == 403
    assert web("/api/inspection", {"mp4": "/private"})[0] == 400
    assert web("/api/priority", {"candidates": []})[0] == 400
    assert web("/api/unknown", {})[0] == 404


def test_ranking_uses_the_actual_experiment_and_validates_weights(web):
    _, data = web("/api/priority", {})
    assert data == reports.priority()
    assert data["rankings"]["behavior_risk"]["groups"][0]["candidate_ids"] == ["synthetic-curb"]
    assert data["rankings"]["width_loss"]["groups"][0]["candidate_ids"] == ["synthetic-center"]
    weights = {"crossing": 1, "offset": 0, "slowdown": 0}
    changed = web("/api/priority", {"weights": weights})[1]
    assert changed["candidates"][0]["behavior"]["score"] == 0
    assert changed["candidates"][1]["behavior"]["score"] == .2
    assert changed["rankings"]["width_loss"] == data["rankings"]["width_loss"]
    for bad in (None, [], {"crossing": 1}, weights | {"crossing": 0},
                weights | {"offset": -1}, weights | {"extra": 1}, weights | {"offset": True}):
        assert web("/api/priority", {"weights": bad})[0] == 400
    assert web("/api/priority", {})[1] == data


def test_failed_video_step_reported_without_masking_other_results(web, monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    code, report = web("/api/inspection", {})
    assert code == 200 and report["status"] == "failed"
    assert report["steps"]["setup"]["reason"] == "synthetic_video_generation"
    assert report["steps"]["frames"]["status"] == "skipped"
    assert report["steps"]["srt"]["status"] == "passed"
    assert str(tmp_path) not in json.dumps(report)


def test_private_mode_keeps_absent_inputs_absent_and_requires_explicit_parameters(tmp_path):
    with session(True) as demo:
        ctx = replace(demo, allowed=("test",), root=tmp_path)
        with running(ctx, demo=False) as request:
            assert request("/status")[1]["datasets"] == ["test"]
            assert request("/api/priority", {})[0] == 403
            assert request("/api/inspection", {})[0] == 403
            assert request("/api/overview", {"dataset": "demo"})[0] == 403
            result = request("/api/overview", {"dataset": "test"})[1]
            assert result["geometry"]["status"] == result["cycling"]["status"] == "missing"
            raw = (EXAMPLES / "pilot-synthetic.jsonl").read_text().replace("synthetic", "manual")
            (tmp_path / "test.pilot.jsonl").write_text(raw)
            (tmp_path / "test.road.json").write_text("bad input: secret_marker")
            result = request("/api/overview", {"dataset": "test"})[1]
            assert result["geometry"]["status"] == "invalid"
            assert result["cycling"]["status"] == "unavailable"
            assert "secret_marker" not in json.dumps(result)
        cfg = Parameters(offset_m=.25, slowdown=.15, crossing_rate=.05, missing_warn=.1)
        report = reports.overview(replace(ctx, params=cfg), "test", False)
        assert report["cycling"]["status"] == "ok"
        assert report["cycling"]["source"] == "manual"


def test_workbench_can_start_without_agent_documents(monkeypatch, tmp_path):
    for name in ("CT_INDEX", "CT_BGE_DIR", "CT_ENABLE_MODEL", "CT_MODEL_MODE", "CT_PARAMS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CT_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("CT_DATASETS", "road")
    (tmp_path / "road.road.json").write_bytes((EXAMPLES / "central.json").read_bytes())
    with session(False, allow_empty_index=True) as ctx, running(ctx, demo=False) as request:
        assert request("/status")[1]["documents"] == 0
        result = request("/api/overview", {"dataset": "road"})[1]
        assert result["geometry"]["status"] == "ok"
        assert result["cycling"]["status"] == "missing"
        assert request("/ask", {"question": "巡检照片", "intent": "knowledge"})[1]["status"] == "no_evidence"
    with pytest.raises(ValueError, match="configure index"), session(False):
        pass


def test_local_geometry_preserves_duplicate_stations_and_no_interpolation(tmp_path):
    data = json.loads((EXAMPLES / "curb.json").read_text())
    data["stations_m"] = [6, 1.5, 1.5, 0]
    with session(True) as ctx:
        ctx = replace(ctx, root=tmp_path)
        road = tmp_path / "demo.road.json"
        road.write_text(json.dumps(data))
        g = reports.overview(ctx, "demo", False)["geometry"]
        assert g["sweep"] == []
        assert [row["s_m"] for row in g["sections"]] == data["stations_m"]
        data["stations_m"] = [0] * 501
        road.write_text(json.dumps(data))
        assert reports.overview(ctx, "demo", False)["geometry"]["status"] == "too_large"


def test_symbolic_link_is_not_followed_and_other_module_remains_available(tmp_path):
    with session(True) as demo:
        (tmp_path / "demo.road.json").symlink_to(EXAMPLES / "central.json")
        (tmp_path / "demo.pilot.jsonl").write_bytes((EXAMPLES / "pilot-synthetic.jsonl").read_bytes())
        data = reports.overview(replace(demo, root=tmp_path), "demo", False)
        assert data["geometry"]["status"] == "invalid"
        assert data["cycling"]["status"] == "ok"
