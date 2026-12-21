"""The local bike-lane model is optional; reviewed outlines are not distress records."""
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

pytest.importorskip("qdrant_client", reason="optional workbench dependencies")

from workbench.video.detectors import VideoError
from workbench.video.jobs import Job, Jobs
from workbench.video.outlines import OutlineModel, checked_polygon


def test_optional_model_and_demo(monkeypatch, tmp_path):
    monkeypatch.delenv("CT_LANE_WEIGHTS", raising=False)
    model = OutlineModel(False)
    assert model.status == "unconfigured"
    with pytest.raises(VideoError, match="lane_model_unavailable"):
        model.propose(None, (20, 10))
    monkeypatch.setenv("CT_LANE_WEIGHTS", str(tmp_path / "missing.pt"))
    assert OutlineModel(False).status == "unavailable"
    assert OutlineModel(True).status == "unconfigured"


class Dummy:
    task = "segment"
    sha256 = "a"*64
    items = []
    def predict(self, img):
        assert img.shape == (60, 100, 3)
        return self.items
    def close(self):
        pass


def test_model_uses_only_lane_masks_and_original_pixel_coordinates():
    m = OutlineModel(True)
    m.settings, m.worker, m.status = object(), Dummy(), "configured"
    m.worker.items = [
        dict(label=label, confidence=.9, contour=points)
        for label, points in [
            ("pothole", [(0,0),(5,0),(5,5)]), ("bike_lane", None),
            ("bike_lane", [(10,10),(80,10),(80,30),(10,30)])
        ]]
    b = BytesIO()
    Image.fromarray(np.zeros((60,100,3), dtype='uint8')).save(b, "JPEG")
    b.seek(0)
    _, [c] = m.propose(b, (200, 180))
    assert c["points"] == [[20,30],[160,30],[160,90],[20,90]]
    assert c["area_px2"] == 8400 and c["fraction"] == pytest.approx(8400/36000)
    m.worker.items = []
    b.seek(0)
    assert m.propose(b, (200,180))[1] == []


@pytest.mark.parametrize("raw", [
    [[0,0],[15,15],[0,15],[15,0]], [[0,0],[1,1],[15,15]], [[0,0],[1,1],[51,3]],
    [[False,0],[20,0],[20,8]], [[0,0],[float("nan"),0],[20,8]], [],
])
def test_reject_bad_edits(raw):
    with pytest.raises(VideoError, match="invalid_outline"):
        checked_polygon(raw, (50,50))


def test_preview_does_not_mutate_and_review_is_frame_bound(monkeypatch):
    jobs = Jobs(False)
    try:
        key = "video-test"
        folder = Path(jobs.storage.name)
        (folder/"0.jpg").write_bytes(b"jpeg")
        original = dict(index=0,time_s=0,detections=[],lane_detections=[])
        job = Job(dict(id=key,stage="complete",width=100,height=60),folder,
                  result=dict(frames=[original, original.copy()],candidates=[]))
        jobs.jobs[key] = job
        pts = [[10,10],[80,10],[80,30],[10,30]]
        monkeypatch.setattr(jobs.lane_model, 'propose', lambda b,size: ('d'*64,[dict(points=pts,confidence=.95)]))
        def run(name, **fields): return jobs.action(name, dict(id=key,**fields), None)
        p = run('outline',frame=0)
        assert job.v0 is None and 'reviewed_outline' not in original and not original['lane_detections']
        payload = dict(frame=0,token=p['token'],choice=0,points=[[12,10],*pts[1:]])
        for bad in [dict(frame=1),dict(choice=-1),dict(token='expired')]:
            with pytest.raises(VideoError, match="stale_outline"):
                run('confirm-outline', **(payload|bad))
        got = run('confirm-outline', **payload)['reviewed_outline']
        assert got['edited'] and got['fraction'] == pytest.approx(1380/6000)
        assert not job.result['candidates'] and not job.result['frames'][0]['detections']
        assert job.result['frames'][0]['reviewed_outline']['points'] == payload['points']
        assert not job.result['frames'][1]['lane_detections']
        assert job.v0['geometry_v0']['status'] == 'hold'  # no metric scale
        with pytest.raises(VideoError, match="stale_outline"):
            run('confirm-outline', **payload)
        run('clear-outline', frame=0)
        assert 'reviewed_outline' not in job.result['frames'][0]
        assert not job.result['frames'][0]['lane_detections']
    finally:
        jobs.close()
