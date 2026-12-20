"""Lane path end to end: generated MP4, synthetic SRT and synthetic model output, run through
the real job pipeline (media, tracking, gsd, projection, lane.py). The HTTP test binds an
ephemeral port. No weights, network or fixed port.
"""
from http.client import HTTPConnection
from io import BytesIO
import json
from threading import Thread
import time

import pytest

pytest.importorskip("qdrant_client", reason="jobs import the agent core")
pytest.importorskip("av", reason="Install workbench/requirements-video.txt")

from sections import Request
from workbench.video import jobs, media
from workbench.video.gsd import nadir_gsd
from workbench.video.projection import EXAMPLE_CALIBRATION, geometry
from workbench.video.tracking import Candidates, is_lane

LANE_LABELS = {"bike_lane", "lane_divider"}
ASSUMED = dict(configurable=False, travel_direction="image_up", traffic="right_hand")
SRT = "".join(f"{i}\n00:00:0{i - 1},000 --> 00:00:0{i},000\n[rel_alt: 30.0 m]\n\n"
              for i in range(1, 7)).encode("utf-8")
MANUAL_A = [[300, 20], [300, 420]]
MANUAL_B = [[367, 20], [367, 420]]


def synthetic_detections():
    """One frame of model output, as fresh dicts: a bike_lane 67 px wide, a divider on its
    motor-side edge, and one crack inside the lane."""
    return [
        dict(class_id=2, label="bike_lane", confidence=0.9, box=[380, 20, 447, 420],
             contour=[[380, 20], [447, 20], [447, 420], [380, 420]]),
        dict(class_id=3, label="lane_divider", confidence=0.8, box=[376, 20, 384, 420], contour=None),
        dict(class_id=0, label="crack", confidence=0.7, box=[400, 150, 430, 180],
             contour=[[400, 150], [430, 150], [430, 180], [400, 180]]),
    ]


class SyntheticModel:
    """Stands in for a detector. Every sampled frame gets the same synthetic detections."""

    def predict(self, image):
        return synthetic_detections()


@pytest.fixture
def synthetic_model(monkeypatch):
    real_inspect = media.inspect

    def inspect_with_model(stream, folder, detector, sample_rate, update, cancelled):
        return real_inspect(stream, folder, SyntheticModel(), sample_rate, update, cancelled)

    monkeypatch.setattr(jobs, "inspect", inspect_with_model)


@pytest.fixture(scope="module")
def mp4():
    stream = BytesIO()
    media.example(stream)
    return stream.getvalue()


def wait_complete(store, key):
    deadline = time.monotonic() + 30
    while store.get(key).info["stage"] not in jobs.TERMINAL:
        assert time.monotonic() < deadline, "job did not finish"
        time.sleep(0.02)
    assert store.get(key).info["stage"] == "complete", store.get(key).info


def test_lane_path_end_to_end(mp4, synthetic_model):
    store = jobs.Jobs(demo=True)
    try:
        key = store.submit(source=BytesIO(mp4), size=len(mp4), rate=1, mode="preview", srt=SRT)["id"]
        wait_complete(store, key)
        out = store.action("result", {"id": key}, None)

        assert out["gsd"]["status"] == "ok" and out["lane"]["status"] == "ok", out["lane"]
        request = Request.model_validate(out["geometry_v0"])
        assert [item.kind for item in request.distresses] == ["cls-0"]
        assert out["lane"]["width_m"] == pytest.approx(67 * nadir_gsd(30, 800), rel=1e-3)
        assert out["lane"]["divider_d_m"] == pytest.approx(0.0, abs=1e-9)
        reference = out["gsd"]["reference"]["frame"]
        gsd_m = out["gsd"]["frames"][reference]["gsd_m"]
        expected = gsd_m * (2 + 1.0 / 30) + out["lane"]["width_m"] / 30
        assert out["lane"]["error_m"] == pytest.approx(expected, rel=1e-6)
        assert out["assumptions"] == dict(ASSUMED, motor_side="lane_divider")

        # Lane classes are not defects: no candidates, no detection count, no distress records.
        assert [item["label"] for item in out["video"]["candidates"]] == ["crack"]
        assert out["video"]["count"] == 1 and out["video"]["detections"] == 5
        frames = out["video"]["frames"]
        assert all(not is_lane(item) for frame in frames for item in frame["detections"])
        assert all({item["label"] for item in frame["lane_detections"]} == LANE_LABELS
                   for frame in frames)

        manual = store.action("lane", {"id": key, "frame": 0, "line_a_px": MANUAL_A,
                                       "line_b_px": MANUAL_B}, None)
        assert manual == dict(lane="ok", assumptions=dict(ASSUMED, motor_side="image_left"))
    finally:
        store.close()


def test_lane_endpoint_over_http_returns_lane_and_assumptions(mp4, synthetic_model):
    from agent.server import make_server, session
    from workbench import api

    boundary = "ct-lane-test"
    body = b""
    for name, data in (("srt", SRT), ("video", mp4)):
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
        body += data + b"\r\n"
    body += f"--{boundary}--\r\n".encode()

    with session(True) as ctx, make_server(ctx, 0, True, workbench=api) as server:
        thread = Thread(target=server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        try:
            origin = {"Origin": f"http://127.0.0.1:{server.server_port}"}

            def call(path, payload=None, headers=None):
                conn = HTTPConnection("127.0.0.1", server.server_port, timeout=10)
                try:
                    data = body if payload is None else json.dumps(payload).encode()
                    conn.request("POST", "/api/video/" + path, data,
                                 headers or {"Content-Type": "application/json", **origin})
                    response = conn.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    conn.close()

            status, info = call("upload", headers={
                "Content-Type": f'multipart/form-data; boundary="{boundary}"',
                "X-Video-Mode": "preview", "X-Sample-Rate": "1", **origin})
            assert status == 202 and info["srt"] is True, info
            deadline = time.monotonic() + 30
            while True:
                _, job = call("status", {"id": info["id"]})
                if job["stage"] in jobs.TERMINAL:
                    break
                assert time.monotonic() < deadline, "job did not finish"
                time.sleep(0.02)
            assert job["stage"] == "complete", job

            status, out = call("lane", {"id": info["id"], "frame": 0, "line_a_px": MANUAL_A,
                                        "line_b_px": MANUAL_B})
            assert status == 200
            assert out == dict(lane="ok", assumptions=dict(ASSUMED, motor_side="image_left"))
        finally:
            server.shutdown()
            thread.join()


def test_lane_classes_never_get_a_track_or_candidate():
    tracks = Candidates()
    lane_item = dict(class_id=2, label="bike_lane", confidence=0.9, box=[0, 0, 50, 400])
    crack = dict(class_id=0, label="crack", confidence=0.6, box=[10, 10, 20, 20])
    tracks.append(0, [lane_item, crack])
    assert "id" not in lane_item and crack["id"] == "D0001"
    assert list(tracks.tracks) == ["D0001"]


def test_four_point_projection_skips_lane_classes():
    crack = dict(id="D0001", class_id=0, label="crack", confidence=0.6, box=[200, 160, 400, 240],
                 contour=[[200, 160], [400, 160], [400, 240], [200, 240]])
    lane_item = dict(id="D0002", class_id=2, label="bike_lane", confidence=0.9, box=[0, 0, 800, 450],
                     contour=[[0, 0], [800, 0], [800, 450], [0, 450]])
    job = dict(id="synthetic-test", mode="preview", width=800, height=450, sha256="b" * 64)
    result = dict(candidates=[dict(id="D0001", review="pending")],
                  frames=[dict(index=0, time_s=0.0, detections=[crack, lane_item])])
    out = geometry(job, result, EXAMPLE_CALIBRATION.model_copy(update={"frame": 0}))
    assert out["status"] == "ok"
    assert len(out["distresses"]) == 1
