"""Adjacent-frame associations are review candidates, not unique physical defects.

Lane-class detections (bike_lane, lane_divider) are not defects. They never get a track
or a review candidate. Their only consumer is lane.py.
"""
from .lane import LaneClasses

_CLASSES = LaneClasses()
LANE_LABELS = frozenset((_CLASSES.lane, _CLASSES.divider))


def is_lane(item):
    """True for a detection whose label is a lane class."""
    return item.get("label") in LANE_LABELS


def iou(a, b):
    def area(rect):
        return (rect[2] - rect[0]) * (rect[3] - rect[1])

    w = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return w * h / (area(a) + area(b) - w * h)


class Candidates:
    def __init__(self):
        self.tracks = {}
        self.previous = []

    def append(self, frame, items):
        # Lane-class items are dropped here, so they never get an id or a track.
        items = [item for item in items if not is_lane(item)]
        # Match one-to-one by decreasing overlap. No extrapolation across gaps.
        pairs = [(iou(old["box"], item["box"]), i, j)
                 for i, old in enumerate(self.previous) for j, item in enumerate(items)
                 if old["class_id"] == item["class_id"]]
        used = set()
        for overlap, i, j in sorted(pairs, reverse=True):
            if overlap < .35:
                break
            if i not in used and "id" not in items[j]:
                items[j]["id"] = self.previous[i]["id"]
                used.add(i)
        for item in items:
            if "id" not in item:
                key = f"D{len(self.tracks) + 1:04d}"
                item["id"] = key
                self.tracks[key] = dict(id=key, label=item["label"], class_id=item["class_id"],
                                        first=frame, best=frame, confidence=item["confidence"],
                                        review="pending")
            track = self.tracks[item["id"]]
            track["last"] = frame
            if item["confidence"] > track["confidence"]:
                track.update(best=frame, confidence=item["confidence"])
        self.previous = items
