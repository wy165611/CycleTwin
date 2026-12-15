from http.client import HTTPConnection
import json
from threading import Thread

import pytest

pytest.importorskip("qdrant_client", reason="Install agent/requirements.txt for Agent tests")

from agent.server import make_server, session


@pytest.fixture
def local(monkeypatch):
    monkeypatch.setenv("CT_ENABLE_MODEL", "1")
    monkeypatch.setenv("CT_API_KEY", "fixture-only")
    with session(True) as ctx, make_server(ctx, 0, True) as server:
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        host, port = server.server_address

        def request(path, body=None, **headers):
            conn = HTTPConnection(host, port, timeout=5)
            try:
                default = {"Origin": f"http://{host}:{port}", "Content-Type": "application/json"}
                conn.request("POST" if body else "GET", path, body, default | headers)
                response = conn.getresponse()
                return response.status, response.read()
            finally:
                conn.close()

        try:
            yield request
        finally:
            server.shutdown()
            thread.join()


def test_page_and_quote(local):
    assert b"CycleTwin" in local("/")[1]
    status, raw = local("/status")
    assert status == 200 and not json.loads(raw)["model_enabled"] and b"fixture-only" not in raw
    status, raw = local("/ask", json.dumps({"question": "巡检照片能用于骑行测速吗？"}))
    result = json.loads(raw)
    assert status == 200 and result["plan"] == ["knowledge"]
    ref = result["events"][0]["data"]["citations"][0]
    assert ref["page"] == 2 and "连续视频" in ref["quote"]


def test_http_boundary(local):
    assert local("/status", Host="example.invalid")[0] == 403
    assert local("/../server.py")[0] == 404
    assert local("/ask", "{}", Origin="null")[0] == 403
    for body in ('{"question":"q","dataset":"../x"}', '{"question":"x","question":"y"}',
                 '{"question":"x","intent":"exec"}', "x" * 8193):
        assert local("/ask", body)[0] == 400
