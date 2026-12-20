"""Synthetic SRT text, frame dicts and generated MP4 only. No recordings, network or ports."""
from email.message import Message
from io import BytesIO
import json
import math
import time

from pydantic import ValidationError
import pytest

from contracts import Scale
from sections import Request
from workbench.video import gsd, lane
from workbench.video.gsd import assess, nadir_gsd, read_srt
from workbench.video.media import example, probe_size

REFERENCE_GSD = 0.010885  # 30 m relative altitude, 3840 px width, DJI Flip HFOV
SRT_LINES = """1
00:00:00,000 --> 00:00:01,000
[rel_alt: 30.0 m] [dzoom_ratio: 1.0]

2
00:00:01,000 --> 00:00:02,000
[rel_alt: 30.0 m]
""".splitlines()
# Exact DJI line: unitless values, several pairs in one bracket.
DJI_SAMPLE = ("[iso : 100] [shutter : 1/1000.0] [fnum : 1.7] [focal_len : 24.00] [dzoom_ratio: 1.00] "
              "[latitude: 22.5] [longitude: 113.9] [rel_alt: 30.000 abs_alt: 120.000] [ct : 5500]")
# Same altitude with a <font> wrapper and the dzoom spelling used by other firmwares.
FONT_SAMPLE = ('<font size="28">[iso : 100] [focal_len : 24.00] [dzoom: 1.0] '
               '[rel_alt: 30.000 abs_alt: 120.000]</font>')
RECT = [(0, 0), (100, 0), (100, 50), (0, 50)]


def test_nadir_gsd_matches_reference_and_dzoom_divides():
    assert nadir_gsd(30, 3840) == pytest.approx(REFERENCE_GSD, rel=1e-3)
    assert nadir_gsd(30, 3840, dzoom=2) == pytest.approx(REFERENCE_GSD / 2, rel=1e-3)


@pytest.mark.parametrize("args", [(0, 3840), (30, 0), (30, 3840.0), (30, 3840, 180),
                                  (30, 3840, 69.7, 0.5), (float("nan"), 3840)])
def test_nadir_gsd_rejects_invalid_inputs(args):
    with pytest.raises(ValueError):
        nadir_gsd(*args)


def test_srt_reads_units_and_marks_missing_dzoom():
    srt = read_srt(SRT_LINES)
    assert srt["status"] == "parsed"
    assert [cue["altitude_m"] for cue in srt["cues"]] == [30.0, 30.0]
    assert [(cue["dzoom"], cue["dzoom_missing"]) for cue in srt["cues"]] == [(1.0, False), (1.0, True)]
    feet = read_srt(["1", "00:00:00,000 --> 00:00:01,000", "rel_alt: 100 ft", "",
                     "2", "00:00:01,000 --> 00:00:02,000", "rel_alt: 30", ""])
    assert feet["cues"][0]["altitude_m"] == pytest.approx(30.48)
    assert feet["cues"][1]["altitude_m"] == 30.0  # unitless rel_alt is metres
    assert [cue["altitude_unit_assumed"] for cue in feet["cues"]] == [False, True]


def test_unit_applies_only_to_its_own_pair_in_a_bracket():
    srt = read_srt(["1", "00:00:00,000 --> 00:00:01,000", "[rel_alt: 100 ft abs_alt: 150 ft]", "",
                    "2", "00:00:01,000 --> 00:00:02,000", "[rel_alt: 30 yd]", ""])
    assert srt["cues"][0]["altitude_m"] == pytest.approx(30.48)
    assert srt["cues"][0]["altitude_unit_assumed"] is False
    assert srt["cues"][1]["altitude_m"] is None


@pytest.mark.parametrize("line", [DJI_SAMPLE, FONT_SAMPLE], ids=["dji_sample", "font_tags"])
def test_dji_line_reads_unitless_altitude_as_metres_with_warning(line):
    lines = ["1", "00:00:00,000 --> 00:00:01,000", line, ""]
    srt = read_srt(lines)
    assert srt["status"] == "parsed"
    cue = srt["cues"][0]
    assert (cue["altitude_m"], cue["altitude_unit_assumed"]) == (30.0, True)
    assert (cue["dzoom"], cue["dzoom_missing"]) == (1.0, False)
    frame = assess([dict(time_s=0.5, detections=[])], lines, 3840, 2160)["frames"][0]
    assert frame["status"] == "ok" and frame["altitude_m"] == 30.0
    assert frame["warnings"] == ["rel_alt_unit_assumed_m"]
    assert frame["gsd_m"] == pytest.approx(REFERENCE_GSD, rel=1e-3)


def test_nearest_cue_is_used_only_within_tolerance():
    frames = [dict(time_s=t, detections=[]) for t in (0.5, 2.3, 2.6, 5.0)]
    inside, near, far, last = assess(frames, SRT_LINES, 3840, 2160)["frames"]
    assert inside["status"] == "ok"
    assert inside["gsd_m"] == pytest.approx(REFERENCE_GSD, rel=1e-3)
    assert near["status"] == "ok" and near["cue_distance_ms"] == pytest.approx(300)
    assert far["status"] == "uncalibrated" and far["reason"] == "no_cue_within_tolerance"
    assert far["cue_distance_ms"] == pytest.approx(600)
    assert last["reason"] == "no_cue_within_tolerance" and last["cue_distance_ms"] == pytest.approx(3000)


def test_missing_dzoom_defaults_to_one_with_warning():
    frame = assess([dict(time_s=1.5, detections=[])], SRT_LINES, 3840, 2160)["frames"][0]
    assert frame["dzoom"] == 1.0
    assert frame["warnings"] == ["dzoom_missing_default_1"]


def test_contour_uses_area_and_min_rect_while_box_is_proxy():
    c, s = math.cos(math.pi / 6), math.sin(math.pi / 6)
    rotated = [(x * c - y * s, x * s + y * c) for x, y in RECT]
    detections = [
        dict(id="D1", class_id=0, confidence=0.9, box=[0, 0, 100, 50], contour=rotated),
        dict(id="D2", class_id=0, confidence=0.5, box=[200, 10, 240, 30], contour=None),
    ]
    frame = assess([dict(time_s=0.5, detections=detections)], SRT_LINES, 3840, 2160)["frames"][0]
    gsd_m = frame["gsd_m"]
    contour, box = frame["detections"]
    assert contour["bbox_proxy"] is False
    assert contour["long_px"] == pytest.approx(100) and contour["short_px"] == pytest.approx(50)
    assert contour["area_px2"] == pytest.approx(5000)
    assert contour["area_m2"] == pytest.approx(5000 * gsd_m ** 2)
    assert contour["long_m"] == pytest.approx(100 * gsd_m)
    assert box["bbox_proxy"] is True and box["area_px2"] == pytest.approx(800)


def test_error_bound_uses_placeholder_until_altitude_error_is_measured():
    detections = [dict(id="D1", class_id=0, confidence=0.9, box=[0, 0, 100, 50], contour=None)]
    frames = [dict(time_s=0.5, detections=detections)]
    pending = assess(frames, SRT_LINES, 3840, 2160)
    frame = pending["frames"][0]
    assert gsd.ALTITUDE_ERROR_DEFAULT_M == 1.0
    assert pending["altitude_error_m"] == 1.0
    assert pending["altitude_error_status"] == "待实测标定"
    assert frame["scale"]["error_bound_m"] == pytest.approx(frame["gsd_m"] * (2 * gsd.EDGE_PX + 1.0 / 30))
    assert frame["scale"]["calibration_id"] == "dji-flip-nadir-gsd-v0"
    assert frame["scale"]["basis"] == gsd.BASIS
    assert frame["detections"][0]["long_error_bound_m"] == pytest.approx(
        frame["gsd_m"] * (2 * gsd.EDGE_PX + 100 * 1.0 / 30))
    measured = assess(frames, SRT_LINES, 3840, 2160, altitude_error_m=0.5)
    scaled = measured["frames"][0]
    assert measured["altitude_error_status"] == "supplied"
    assert scaled["scale"]["error_bound_m"] == pytest.approx(frame["gsd_m"] * (2 * gsd.EDGE_PX + 0.5 / 30))
    assert scaled["detections"][0]["long_error_bound_m"] == pytest.approx(
        frame["gsd_m"] * (2 * gsd.EDGE_PX + 100 * 0.5 / 30))


def test_scale_dict_validates_against_contracts_scale():
    frame = assess([dict(time_s=0.5, detections=[])], SRT_LINES, 3840, 2160)["frames"][0]
    assert frame["scale"]["calibration_id"] == gsd.CALIBRATION_ID == "dji-flip-nadir-gsd-v0"
    scale = Scale.model_validate(frame["scale"])
    assert scale.grade == "B" and scale.unit == "m"
    with pytest.raises(ValidationError):
        Scale.model_validate({**frame["scale"], "calibration_id": None})


def test_missing_or_malformed_srt_keeps_pixel_measures_only():
    detections = [dict(id="D1", class_id=0, confidence=0.9, box=[0, 0, 100, 50], contour=None)]
    frames = [dict(time_s=0.5, detections=detections)]
    absent = assess(frames, None, 3840, 2160)
    assert absent["status"] == "uncalibrated" and absent["srt_status"] == "not_supplied"
    assert absent["frames"][0]["reason"] == "srt_not_supplied"
    assert absent["frames"][0]["detections"][0]["area_px2"] == pytest.approx(5000)
    assert absent["frames"][0]["detections"][0]["area_m2"] is None
    bad = assess(frames, ["2", "00:00:00,000 --> 00:00:01,000", "rel_alt: 30 m"], 3840, 2160)
    assert bad["srt_status"] == "unsupported_structure"
    overlap = read_srt(["1", "00:00:00,000 --> 00:00:02,000", "x", "",
                        "2", "00:00:01,000 --> 00:00:03,000", "y"])
    assert overlap["status"] == "invalid_range_or_order"


def test_assess_mp4_reads_size_through_probe_size(tmp_path):
    pytest.importorskip("av")
    buffer = BytesIO()
    example(buffer)
    path = tmp_path / "clip.mp4"
    path.write_bytes(buffer.getvalue())
    assert probe_size(path) == (800, 450)
    out = gsd.assess_mp4(path, [dict(time_s=0.5, detections=[])], SRT_LINES)
    assert (out["width_px"], out["height_px"]) == (800, 450)
    assert out["frames"][0]["gsd_m"] == pytest.approx(nadir_gsd(30, 800))


SRT_BYTES = "\n".join(SRT_LINES).encode("utf-8") + b"\n"
INFO = dict(id="video-" + "a" * 24, sha256="b" * 64, width=800, height=450)
FRAMES = [
    dict(index=3, time_s=0.5, detections=[
        dict(id="D1", class_id=0, confidence=0.9, box=[100, 100, 300, 200],
             contour=[(100, 100), (300, 100), (300, 200), (100, 200)]),
        dict(id="D2", class_id=1, confidence=0.5, box=[400, 50, 440, 90], contour=None),
    ]),
    dict(index=9, time_s=1.5, detections=[]),
]


@pytest.fixture(scope="module")
def mp4():
    pytest.importorskip("av")
    stream = BytesIO()
    example(stream)
    return stream.getvalue()


def projection():
    pytest.importorskip("qdrant_client", reason="projection imports the agent core")
    from workbench.video import projection as module
    return module


def http_module():
    pytest.importorskip("qdrant_client", reason="the HTTP layer imports the agent core")
    from workbench.video import http as module
    return module


LANE_ITEMS = [
    # Lane 67 px wide (380 to 447) and 400 px long: 3.5 m at 800 px and 30 m altitude.
    dict(class_id=2, label="bike_lane", confidence=0.9, box=[380, 20, 447, 420],
         contour=[(380, 20), (447, 20), (447, 420), (380, 420)]),
    dict(class_id=3, label="lane_divider", confidence=0.8, box=[376, 20, 384, 420], contour=None),
]


def result_with(dismissed=(), lane_items=LANE_ITEMS):
    frames = [dict(FRAMES[0], lane_detections=lane_items), FRAMES[1]]
    return dict(frames=frames, candidates=[
        dict(id=item, review="dismissed" if item in dismissed else "pending") for item in ("D1", "D2")])


def measured(srt=SRT_LINES):
    return assess(FRAMES, srt, 800, 450)


def test_geometry_v0_ok_validates_as_request():
    out = projection().geometry_v0(INFO, result_with(), measured())
    request = Request.model_validate(out["geometry_v0"])
    assert [item.distress_id for item in request.distresses] == ["D1", "D2"]
    assert request.road.width == pytest.approx(67 * nadir_gsd(30, 800), rel=1e-3)
    assert request.road.source == "inferred"
    assert all(item.source == "inferred" for item in request.distresses)
    assert request.distresses[0].contour is not None
    assert request.distresses[1].bbox_proxy is not None
    assert request.distresses[0].scale.calibration_id == gsd.CALIBRATION_ID
    assert [item["id"] for item in out["gsd"]["reference"]["detections"]] == ["D1", "D2"]
    assert out["lane"]["status"] == "ok" and out["gsd"]["status"] == "ok"
    assert out["assumptions"] == dict(configurable=True, travel_direction="travel_up",
                                      traffic="right_hand", motor_side="lane_divider")


def test_lane_error_is_two_edges_plus_width_spread_plus_width_altitude_term():
    out = projection().geometry_v0(INFO, result_with(), measured())
    width, error = out["lane"]["width_m"], out["lane"]["error_m"]
    gsd_m = nadir_gsd(30, 800)
    # Both edges at EDGE_PX each, summed linearly. The rectangular test lane has zero width spread.
    # No scale bound term: its edge and altitude parts would repeat the two terms above.
    assert error == pytest.approx(2 * gsd.EDGE_PX * gsd_m + width * 1.0 / 30, rel=1e-6)
    assert Request.model_validate(out["geometry_v0"]).road.scale.error_bound_m == pytest.approx(error)


def test_lane_altitude_term_is_added_once():
    row = assess([dict(time_s=0.5, detections=[])], SRT_LINES, 800, 450)["frames"][0]
    items = [dict(label="bike_lane", contour=[[100, 0], [167, 0], [167, 400], [100, 400]])]
    edges_only = gsd.measure_lane(items, row, 0.0, (800, 450))
    with_altitude = gsd.measure_lane(items, row, 1.0, (800, 450))
    assert edges_only.error_m == pytest.approx(2 * gsd.EDGE_PX * row["gsd_m"], rel=1e-6)
    assert with_altitude.error_m - edges_only.error_m == pytest.approx(with_altitude.width_m / 30, rel=1e-6)


def test_lane_hold_is_reported_with_its_reason():
    square = [dict(class_id=2, label="bike_lane", confidence=0.9, box=[380, 20, 480, 120],
                   contour=[(380, 20), (480, 20), (480, 120), (380, 120)])]
    out = projection().geometry_v0(INFO, result_with(lane_items=square), measured())
    assert out["geometry_v0"] == {"status": "hold", "reasons": ["lane_not_elongated"]}
    assert out["lane"]["status"] == "hold" and out["lane"]["reasons"] == ["lane_not_elongated"]
    assert out["gsd"]["status"] == "ok" and out["assumptions"]["motor_side"] == "image_left"


def test_no_lane_detection_holds_as_unavailable():
    out = projection().geometry_v0(INFO, result_with(lane_items=[]), measured())
    assert out["geometry_v0"] == {"status": "hold", "reasons": ["lane_not_detected"]}
    assert out["lane"]["status"] == "unavailable" and out["lane"]["length_m"] is None
    assert out["gsd"]["status"] == "ok"
    assert out["assumptions"]["motor_side"] == "image_left"


def test_lane_exception_holds_instead_of_failing_the_job(monkeypatch):
    def broken(detections, gsd_m_per_px, image_size):
        raise ValueError("degenerate line")

    monkeypatch.setattr(lane, "from_detections", broken)
    out = projection().geometry_v0(INFO, result_with(), measured())
    assert out["geometry_v0"] == {"status": "hold", "reasons": ["lane_failed"]}
    assert out["assumptions"]["configurable"] is True


def test_without_gsd_scale_the_scenario_holds():
    out = projection().geometry_v0(INFO, result_with(), measured(srt=None))
    assert out["geometry_v0"] == {"status": "hold", "reasons": ["gsd_uncalibrated", "srt_not_supplied"]}
    assert out["gsd"]["status"] == "uncalibrated" and out["lane"]["status"] == "unavailable"
    out = projection().geometry_v0(INFO, result_with(), None)
    assert out["geometry_v0"] == {"status": "hold", "reasons": ["gsd_not_run"]}
    assert out["gsd"]["status"] == "not_run"


def test_dismissed_candidates_leave_the_scenario():
    out = projection().geometry_v0(INFO, result_with(dismissed=("D1",)), measured())
    assert [item["distress_id"] for item in out["geometry_v0"]["distresses"]] == ["D2"]
    out = projection().geometry_v0(INFO, result_with(dismissed=("D1", "D2")), measured())
    assert out["geometry_v0"] == {"status": "hold", "reasons": ["no_projected_candidates"]}


def test_manual_lines_use_the_requested_metric_frame():
    manual = dict(frame=0, line_a_px=((380, 20), (380, 420)), line_b_px=((447, 20), (447, 420)))
    out = projection().geometry_v0(INFO, result_with(), measured(), manual)
    request = Request.model_validate(out["geometry_v0"])
    assert request.scenario_id == f'{INFO["id"]}-f3'
    assert out["lane"]["width_m"] == pytest.approx(67 * nadir_gsd(30, 800), rel=1e-3)
    assert out["assumptions"]["motor_side"] == "image_left"


def multipart_body(boundary, parts):
    body = b""
    for name, data in parts:
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
        body += data + b"\r\n"
    return body + f"--{boundary}--\r\n".encode()


def multipart_headers(boundary):
    message = Message()
    message["Content-Type"] = f'multipart/form-data; boundary="{boundary}"'
    return message


def read_exact(reader, size):
    data = b""
    while len(data) < size:
        chunk = reader.read(size - len(data))
        if not chunk:
            break
        data += chunk
    return data


def test_multipart_upload_yields_srt_then_exact_video_bytes():
    http = http_module()
    video = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 20
    body = multipart_body("ct-Boundary_1", [("srt", SRT_BYTES), ("video", video)])
    srt, reader, size, tail = http._multipart(BytesIO(body), multipart_headers("ct-Boundary_1"), len(body))
    assert srt == SRT_BYTES
    assert size == len(video) and read_exact(reader, size) == video
    assert reader.read(len(tail)) == tail


@pytest.mark.parametrize("parts", [
    [("video", b"v"), ("srt", b"1")],
    [("srt", b"1")],
    [("srt", b"1"), ("srt", b"2"), ("video", b"v")],
    [("srt", b"x" * (1024 * 1024 + 1)), ("video", b"v")],
], ids=["video_first", "no_video", "two_srt", "srt_over_limit"])
def test_multipart_rejects_bad_layouts(parts):
    http = http_module()
    body = multipart_body("B1", parts)
    with pytest.raises(ValueError):
        http._multipart(BytesIO(body), multipart_headers("B1"), len(body))


def run_job(store, **options):
    from workbench.video.jobs import TERMINAL
    key = store.submit(**options)["id"]
    deadline = time.monotonic() + 30
    while store.get(key).info["stage"] not in TERMINAL:
        assert time.monotonic() < deadline, "job did not finish"
        time.sleep(0.02)
    assert store.get(key).info["stage"] == "complete", store.get(key).info
    return store.action("result", {"id": key}, None)


def test_gsd_jobs_use_real_scale_assessment(mp4):
    pytest.importorskip("qdrant_client", reason="jobs import the agent core")
    from workbench.video import jobs as video_jobs
    store = video_jobs.Jobs(demo=True)
    try:
        out = run_job(store, source=BytesIO(mp4), size=len(mp4), rate=1, mode="gsd")
        assert out["gsd"]["status"] == "uncalibrated" and out["gsd"]["srt_status"] == "not_supplied"
        assert out["geometry_v0"] == {"status": "hold", "reasons": ["gsd_uncalibrated", "srt_not_supplied"]}
        out = run_job(store, source=BytesIO(mp4), size=len(mp4), rate=1, mode="preview", srt=SRT_BYTES)
        # The clip width comes from the MP4 header read through probe_size on the uploaded stream.
        assert out["gsd"]["status"] == "ok" and out["gsd"]["hfov_deg"] == gsd.HFOV_DEG
        assert out["gsd"]["frames"][0]["gsd_m"] == pytest.approx(nadir_gsd(30, 800))
        assert out["geometry_v0"] == {"status": "hold", "reasons": ["lane_not_detected"]}
        assert out["lane"]["status"] == "unavailable"
        assert out["assumptions"]["motor_side"] == "image_left"
    finally:
        store.close()


def test_multipart_upload_over_http_attaches_srt(mp4):
    pytest.importorskip("qdrant_client", reason="the workspace server imports the agent")
    from http.client import HTTPConnection
    from threading import Thread
    from agent.server import make_server, session
    from workbench import api
    boundary = "ct-srt-test"
    body = multipart_body(boundary, [("srt", SRT_BYTES), ("video", mp4)])
    with session(True) as ctx, make_server(ctx, 0, True, workbench=api) as server:
        thread = Thread(target=server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        try:
            origin = {"Origin": f"http://127.0.0.1:{server.server_port}"}

            def call(path, payload=None, headers=None):
                conn = HTTPConnection("127.0.0.1", server.server_port, timeout=10)
                try:
                    body_bytes = json.dumps(payload).encode() if payload is not None else None
                    conn.request("POST", "/api/video/" + path, body_bytes or body,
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
                if job["stage"] in ("complete", "failed", "cancelled"):
                    break
                assert time.monotonic() < deadline, "job did not finish"
                time.sleep(0.02)
            assert job["stage"] == "complete", job
            status, out = call("result", {"id": info["id"]})
            assert status == 200
            assert out["gsd"]["status"] == "ok"
            assert out["gsd"]["frames"][0]["gsd_m"] == pytest.approx(nadir_gsd(30, 800))
            assert out["geometry_v0"] == {"status": "hold", "reasons": ["lane_not_detected"]}
        finally:
            server.shutdown()
            thread.join()
