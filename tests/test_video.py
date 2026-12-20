"""No training data, weights, GPU, or external requests. All videos are generated here."""
from contextlib import contextmanager
from dataclasses import replace
import hashlib
from http.client import HTTPConnection
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from threading import Event, Thread
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("qdrant_client")
pytest.importorskip("av", reason="Install workbench/requirements-video.txt")

from agent.server import make_server, session
from workbench import api
from workbench.video import jobs
from workbench.video.detectors import Settings, VideoError, YoloDetector, detection
from workbench.video.gateway import RemoteDetector, make_gateway
from workbench.video.media import example
from workbench.video.projection import Calibration, geometry, EXAMPLE_CALIBRATION
from workbench.video.tracking import Candidates

TOKEN = "test-only-loopback-token"
UPLOAD = {"Content-Type": "video/mp4", "X-Video-Mode": "preview"}


@pytest.mark.parametrize("entry", ["workbench", "workbench.video.gateway"])
def test_documented_entry_points(entry):
    result = subprocess.run([sys.executable, "-m", entry, "--help"], timeout=20,
                            cwd=Path(__file__).resolve().parents[1], capture_output=True)
    assert result.returncode == 0 and b"--port" in result.stdout


@pytest.fixture(scope="module")
def mp4():
    stream = BytesIO()
    example(stream)
    return stream.getvalue()


@contextmanager
def threaded(server):
    with server:
        thread = Thread(target=server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


@contextmanager
def workspace(demo=True, integrated=True):
    with session(True) as ctx, threaded(make_server(
            ctx, 0, demo, workbench=api if integrated else None)) as port:
        def call(action, data=None, **headers):
            url = action if action.startswith("/") else "/api/video/" + action
            conn = HTTPConnection("127.0.0.1", port, timeout=10)
            defaults = {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"}
            body = json.dumps(data).encode() if isinstance(data, (dict, list)) else data
            try:
                conn.request("GET" if data is None else "POST", url, body, defaults | headers)
                response = conn.getresponse()
                raw = response.read()
                assert response.getheader("Cache-Control") == "no-store"
                if response.getheader("Content-Type").startswith("application/json"):
                    return response.status, json.loads(raw)
                return response.status, raw
            finally:
                conn.close()

        yield call


def wait(call, job, stage="complete"):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        status, info = call("status", {"id": job["id"]})
        assert status == 200
        if info["stage"] in jobs.TERMINAL:
            assert info["stage"] == stage, info
            return info
        time.sleep(.015)
    pytest.fail("Job did not terminate")


def test_demo_calibration_review_report_and_agent_share_one_source(mp4):
    with workspace() as call:
        code, info = call("example", {})
        assert code == 202
        body = {"id": info["id"]}
        assert wait(call, info)["detections"] == 15
        code, data = call("result", body)
        v = data["video"]
        assert code == 200 and data["demo"] and v["mode"] == "example"
        assert v["sampled"] == 10 and v["decoded"] == 50
        assert len(v["candidates"]) == 2 and v["calibration"]["frame"] == 3
        assert v["frames"][3]["time_s"] == 1.5
        g = data["geometry"]
        assert g["proxies"] == 2 and g["road"]["grade"] == "B"
        assert len(g["distresses"]) == 2 and g["road"]["source"] == "synthetic"
        assert data["cycling"]["status"] == "unlinked"
        image = "frame/" + info["id"] + "/3.jpg"
        assert call(image)[1].startswith(b"\xff\xd8")
        assert call(image, **{"Sec-Fetch-Site": "cross-site"})[0] == 404
        assert call(image.replace("3.jpg", "100.jpg"))[0] == 404
        assert call("frame/../1.jpg")[0] == 404
        assert call("link", body | {"dataset": "demo"})[0] == 400
        assert call("review", body | {"candidate":"D0001","review":"dismissed"})[0] == 200
        assert call("review", body | {"candidate":"D0002","review":"confirmed"})[0] == 200
        updated = call("result", body)[1]
        assert [d["id"] for d in updated["geometry"]["distresses"]] == ["D0002"]
        query = {"question":"查询病害记录", "dataset":info["id"], "intent":"distress"}
        result = call("/ask", query)[1]
        assert result["status"] == "ok"
        event = result["events"][0]["data"]
        assert event["confirmed"] == event["count"] == 1
        assert event["records"][0]["id"] == "D0002" and event["records"][0]["confidence"] is None
        assert call("calibrate", body | {"calibration":v["calibration"] | {"frame":0}})[1] == {
            "status":"no_projected_candidates"}
        assert call("calibrate", body | {"calibration":None})[0] == 200
        assert call("result", body)[1]["geometry"] == {"status":"uncalibrated"}
        assert call("delete", body)[0] == 200
        assert call(image)[0] == call("result", body)[0] == 404
        assert call("/ask", query)[1]["status"] == "unavailable"


def test_operator_preview_no_fake_detections_or_authority(mp4, monkeypatch):
    for name in ("CT_VIDEO_WEIGHTS","CT_VIDEO_ENDPOINT"):
        monkeypatch.delenv(name, raising=False)
    with workspace(demo=False) as call:
        assert call("example", {})[0] == 403
        code, info = call("upload", mp4, **UPLOAD, **{"X-Sample-Rate":"1"})
        assert code == 202
        wait(call, info)
        body = {"id": info["id"]}
        result = call("result", body)[1]
        v = result["video"]
        assert not result["demo"] and v["mode"] == "preview" and v["sample_rate"] == 1
        assert v["sha256"] == hashlib.sha256(mp4).hexdigest()
        assert v["candidates"] == [] and v["model"] is None
        assert [f["time_s"] for f in v["frames"]] == [0,1,2,3,4]
        assert result["geometry"]["status"] == "uncalibrated"
        assert call("/ask", {"question":"病害", "dataset":info["id"]})[1]["status"] == "unavailable"
        assert call("link", body | {"dataset":"unknown"})[0] == 403
        assert call("link", body | {"dataset":"demo"})[0] == 200
        result = call("result", body)[1]
        assert result["cycling"]["metrics"]["crossing"]["denominator"] == 3
        assert "observations" not in json.dumps(result)
        assert call("/ask", {"question":"骑行", "dataset":info["id"]})[1]["status"] == "ok"
        assert call("link", body | {"dataset":None})[0] == 200
        assert call("result", body)[1]["cycling"]["status"] == "unlinked"
        assert call("/api/priority", {})[0] == 403


def test_http_authorization_limits_malformed_media_and_no_filename_support(mp4, monkeypatch):
    with workspace() as call:
        for headers in ({"Host":"foreign.test"}, {"Origin":"null"}, {"Content-Type":"text/plain"}):
            assert call("upload", b"x", **(UPLOAD | headers))[0] == 403
        assert call("upload", {"path":"/secret.mp4"})[0] == 403
        assert call("upload", b"invalid", **UPLOAD)[0] == 400
        assert call("upload", b"", **UPLOAD)[0] == 413
        assert call("upload", b"x", **(UPLOAD | {"X-Video-Mode":"remote"}))[0] == 409
        assert call("upload", b"x", **(UPLOAD | {"X-Frame-Target":"bad.test"}))[0] == 409
        assert call("upload", mp4, **(UPLOAD | {"X-Sample-Rate":"20"}))[0] == 400
        assert call("list", {"path":"/secret"})[0] == 400
        assert call("status", '{"id":"a","id":"b"}')[0] == 400
        assert call("result", {"id":"../../secret"})[0] == 404
        assert call("list", {})[1]["jobs"] == []
        code, info = call("upload", b"abcdftypnot-a-video", **UPLOAD)
        assert code == 202
        assert wait(call, info, "failed")["error"] == "invalid_video"
        assert call("result", {"id":info["id"]})[0] == 409
        monkeypatch.setattr(jobs, "MAX_JOBS", 1)
        assert call("example", {})[0] == 409
        assert call("delete", {"id":info["id"]})[0] == 200
    with workspace(integrated=False) as call:
        assert call("list", {})[0] == 404
        assert call("upload", b"mp4", **UPLOAD)[0] == 403


def test_calibration_projection_and_validation():
    sample = detection(1, "crack", .9, [200, 160, 400, 240],
                       [[200,160], [400,160], [400,240], [200,240]], 800,450)
    sample["id"] = "D0001"
    result = dict(candidates=[{"id":"D0001","review":"pending"}],
                  frames=[{"index":4,"time_s":.2,"detections":[sample]}])
    job = dict(id="synthetic-test", mode="yolo", width=800,height=450,sha256="b"*64)
    cal = EXAMPLE_CALIBRATION.model_copy(update={"frame":0})
    g = geometry(job, result, cal)
    assert g["proxies"] == 0 and g["road"]["source"] == "inferred"
    assert min(row["max_clear_m"] for row in g["sections"]) == pytest.approx(1.45)
    assert g["distresses"][0]["shape"] == "contour"
    for points in ([(0,0)]*4, [(0,0),(1,2),(3,0),(0,6)],
                   [(0,0),(200,200),(0,200),(200,0)], [(0,0),(900,0),(900,200),(0,200)]):
        with pytest.raises(ValueError):
            geometry(job,result,Calibration.model_validate(cal.model_dump() | {"points":points}))
    with pytest.raises(ValueError):
        geometry(job,result,EXAMPLE_CALIBRATION)
    for change in ({"width_m":0},{"error_m":-1},{"frame":True},{"width_m":float('nan')},
                   {"reference":"a b"}, {"unknown":1}):
        with pytest.raises(ValueError):
            Calibration.model_validate(cal.model_dump() | change)


def test_tracking_one_to_one_by_class_and_consecutive_samples():
    tracks = Candidates()
    hit = dict(class_id=1,label="x",box=[0,0,20,20],confidence=.5)
    tracks.append(0,[hit.copy()])
    rows = [hit.copy(), hit | {"confidence":.9}, hit | {"class_id":2}]
    tracks.append(1,rows)
    assert len(set(x["id"] for x in rows)) == 3
    assert tracks.tracks["D0001"]["best"] == 1
    tracks.append(2,[])
    tracks.append(3,[hit.copy()])
    assert len(tracks.tracks) == 4


@pytest.mark.parametrize("score,box", [(2,[1,2,3,4]), (float("nan"),[1,2,3,4]),
                                       (.5,[1,2,0,0]), (.5,[1,2,float("inf"),4])])
def test_invalid_model_outputs(score,box):
    with pytest.raises(VideoError):
        detection(1,"test",score,box,None,640,480)


def test_yolo_array_contract_and_segmentation():
    import numpy as np
    detector = object.__new__(YoloDetector)
    detector.settings = Settings()
    boxes = SimpleNamespace(xyxy=np.array([[1,2,3,7]]),conf=np.array([.8]),cls=np.array([0.]))
    masks = SimpleNamespace(xy=[np.array([[1,2],[3,2],[3,7],[1,7]])])
    output = SimpleNamespace(orig_shape=(120,240), boxes=boxes, masks=masks, names={0:"裂缝"})
    detector.model = SimpleNamespace(predict=lambda **kw: [output])
    image = np.zeros((120,240,3))
    hit, = detector.predict(image)
    assert hit["confidence"] == .8 and hit["label"] == "裂缝" and len(hit["contour"]) == 4
    assert detection(1, "x", .9, [0,0,20,20],[[0,0],[2,2],[1,1]],120,240)["contour"] is None


def test_no_fallback_to_demo_or_remote(monkeypatch):
    monkeypatch.setenv("CT_VIDEO_WEIGHTS","missing.pt")
    monkeypatch.setenv("CT_VIDEO_ENDPOINT","http://example.test/detect")
    monkeypatch.setenv("CT_VIDEO_TOKEN",TOKEN)
    assert Settings.configured(True).mode == "preview"
    assert Settings.configured(False).mode == "invalid_config"
    monkeypatch.delenv("CT_VIDEO_WEIGHTS")
    assert Settings.configured(False).mode == "invalid_config"
    monkeypatch.setenv("CT_VIDEO_ENDPOINT","https://demo.test/v1/detect")
    cfg = Settings.configured(False)
    assert cfg.mode == "remote" and TOKEN not in repr(cfg)
    monkeypatch.setenv("CT_VIDEO_TOKEN","short")
    assert Settings.configured(False).mode == "invalid_config"


class FakeModel:
    task = "segment"
    settings = Settings()
    sha256 = "e"*64

    def close(self):
        pass

    def predict(self, image):
        h,w = image.shape[:2]
        return [detection(0,"测试类别",.91,[20,30,100,110],
                          [[20,30],[100,30],[100,110],[20,110]],w,h)]


def test_remote_inference_real_loopback_consent_and_consistency(mp4, monkeypatch):
    monkeypatch.delenv("CT_VIDEO_WEIGHTS", raising=False)
    model = FakeModel()
    with threaded(make_gateway(model,TOKEN,0)) as port:
        target = f"127.0.0.1:{port}"
        monkeypatch.setenv("CT_VIDEO_ENDPOINT",f"http://{target}/v1/detect")
        monkeypatch.setenv("CT_VIDEO_TOKEN",TOKEN)
        with workspace(demo=False) as call:
            headers = UPLOAD | {"X-Video-Mode":"remote"}
            assert call("upload",mp4,**headers)[0] == 409
            assert call("upload",mp4,**(headers | {"X-Frame-Target":"example.test"}))[0] == 409
            info = call("upload",mp4,**(headers | {"X-Frame-Target":target}))[1]
            wait(call,info)
            assert TOKEN not in json.dumps(call("list",{})[1])
            body = {"id":info["id"]}
            v = call("result",body)[1]["video"]
            assert v["model"]["task"] == "segment" and v["model"]["sha256"] == model.sha256
            assert v["count"] == 1 and v["detections"] == 10
            assert v["frames"][0]["detections"][0]["label"] == "测试类别"
            c = EXAMPLE_CALIBRATION.model_dump()
            assert call("calibrate",body | {"calibration": c})[1]["status"] == "ok"
            assert call("calibrate",body | {"calibration": c | {"frame":50}})[0] == 400
            assert call("result",body)[1]["geometry"]["frame"] == c["frame"]
        import numpy as np
        sample = np.zeros((120,240,3),dtype=np.uint8)
        cfg = Settings.configured(False)
        adapter = RemoteDetector(cfg)
        try:
            adapter.predict(sample)
            model.sha256 = "d"*64
            with pytest.raises(VideoError,match="model_changed"):
                adapter.predict(sample)
        finally:
            adapter.close()
        bad = RemoteDetector(replace(cfg,token="bad-token-that-is-long"))
        try:
            with pytest.raises(VideoError,match="remote_failed"):
                bad.predict(sample)
        finally:
            bad.close()


def test_cancel_during_inference_does_not_publish_partial_data(monkeypatch,mp4):
    started, resume = Event(), Event()

    def predict(self, image):
        started.set()
        assert resume.wait(10)
        return []

    monkeypatch.setattr(FakeModel, "predict", predict)
    monkeypatch.setattr(Settings, "configured", lambda *_: Settings(mode="yolo"))
    monkeypatch.setattr(jobs,"LocalDetector",lambda *_:FakeModel())
    headers = UPLOAD | {"X-Video-Mode":"yolo"}
    with workspace(demo=False) as call:
        job = call("upload",mp4,**headers)[1]
        body = {"id":job["id"]}
        try:
            assert started.wait(5)
            assert call("upload",mp4,**headers)[0] == 409
            assert call("delete",body)[0] == 409
            assert call("result",body)[0] == 409
            assert call("cancel",body)[0] == 200
        finally:
            resume.set()
        wait(call,job,"cancelled")
        assert call("result",body)[0] == 409
        assert call("delete",body)[0] == 200
