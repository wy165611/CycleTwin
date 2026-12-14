"""One metric cross-section of a straight, constant-width road."""
from dataclasses import dataclass
from math import fsum, ulp
from typing import Annotated

from pydantic import Field, validate_call
from shapely import LineString, Polygon, box

from contracts import Distress, Nonnegative, Number, Ref, Road, require_metric

Interval = tuple[float, float]
Intervals = tuple[Interval, ...]


@dataclass(frozen=True)
class Section:
    road: Road
    distresses: tuple[Distress, ...]
    scenario_id: str | None
    s_m: float
    occupied_m: Intervals
    free_m: Intervals
    total_free_m: float
    max_clear_m: float
    loss_ratio: float
    buffer_m: float | None
    buffered_max_clear_m: float | None
    body_width_m: float | None
    centers_m: Intervals | None


def _spans(geometry):
    """The finite section line already clips the intersection to [0, W]."""
    if geometry.is_empty or geometry.geom_type == "Point":
        return
    if geometry.geom_type == "LineString":
        _, low, _, high = geometry.bounds
        if high > low:
            yield low, high
    else:
        for part in geometry.geoms:
            yield from _spans(part)


def _partition(spans: list[Interval], width: float) -> tuple[Intervals, Intervals]:
    occupied = []
    free = []
    end = 0.0
    for low, high in sorted(spans):
        if low > end:
            free.append((end, low))
        if occupied and low <= end:
            occupied[-1] = (occupied[-1][0], max(end, high))
        else:
            occupied.append((low, high))
        end = max(end, high)
    if end < width:
        free.append((end, width))
    return tuple(occupied), tuple(free)


def _inset(intervals: Intervals, margin: float) -> Intervals:
    result = []
    for low, high in intervals:
        half = (high - low) / 2
        if margin == 0:
            result.append((low, high))
        elif abs(margin - half) <= 2 * ulp(high):
            # Equality to within endpoint rounding: one admissible center.
            result.append((low + half, low + half))
        elif margin < half:
            result.append((low + margin, high - margin))
    return tuple(result)


def _widest(intervals: Intervals) -> float:
    return max((high - low for low, high in intervals), default=0.0)


@validate_call
def cross_section(road: Road, distresses: tuple[Distress, ...], s_m: Nonnegative, *,
                  scenario_id: Ref | None = None, buffer_m: Nonnegative | None = None,
                  body_width_m: Annotated[Number, Field(gt=0)] | None = None) -> Section:
    """Measure geometric coverage, without classifying obstacles or passability."""
    require_metric(road, distresses, scenario_id=scenario_id)
    if s_m > road.length:
        raise ValueError("section outside road")
    line = LineString([(s_m, 0), (s_m, road.width)])
    spans = []
    for item in distresses:
        shape = (box(*item.bbox_proxy) if item.bbox_proxy is not None
                 else Polygon(item.contour))
        spans.extend(_spans(line.intersection(shape)))

    occupied, free = _partition(spans, road.width)
    widest = _widest(free)
    buffered = None if buffer_m is None else _widest(_inset(free, buffer_m))
    centers = None
    if body_width_m is not None:
        centers = _inset(free, (buffer_m or 0.0) + body_width_m / 2)
    return Section(
        road=road, distresses=distresses, scenario_id=scenario_id, s_m=s_m,
        occupied_m=occupied, free_m=free,
        total_free_m=fsum(high - low for low, high in free),
        max_clear_m=widest, loss_ratio=1 - widest / road.width,
        buffer_m=buffer_m, buffered_max_clear_m=buffered,
        body_width_m=body_width_m, centers_m=centers,
    )
