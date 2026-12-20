"""Read-only projections of the existing CycleTwin computations for the UI."""
from dataclasses import replace
import json
from pathlib import Path
import shutil
import tempfile

from shapely.errors import GEOSException

from agent.core import Turn, cycling
from cross_section import cross_section
import repair_priority
import sections
import workflow

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def demo_context(ctx):
    """Make the second scenario available to both the UI and the Agent.

    The anonymous pilot example is independent of the geometry in both cases.
    These copies live only in the Agent demo's disposable directory.
    """
    shutil.copyfile(EXAMPLES / "curb.json", ctx.root / "curb.road.json")
    shutil.copyfile(EXAMPLES / "pilot-synthetic.jsonl", ctx.root / "curb.pilot.jsonl")
    return replace(ctx, allowed=(*ctx.allowed, "curb"))


def _outline(item):
    if item.contour is not None:
        return item.contour
    x0, y0, x1, y1 = item.bbox_proxy
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _section(request, station):
    section = cross_section(request.road, request.distresses, station,
                            scenario_id=request.scenario_id)
    return dict(s_m=section.s_m, occupied_m=section.occupied_m, free_m=section.free_m,
                total_free_m=section.total_free_m, max_clear_m=section.max_clear_m,
                loss_ratio=section.loss_ratio)


def geometry(ctx, dataset, demo):
    raw, digest = ctx.read(dataset, ".road.json")
    request = sections.Request.model_validate(json.loads(raw, object_pairs_hook=sections.unique_keys))
    return project_geometry(request, digest, demo)


def project_geometry(request, digest, demo):
    road, records = request.road, request.distresses
    if demo and any(item.source != "synthetic" for item in (road, *records)):
        raise ValueError("unexpected demo source")
    # Restrict interactive work per request. The independent CLI remains unbounded.
    vertices = sum(len(item.contour or ()) or 4 for item in records)
    if (len(request.stations_m) > 500 or vertices > 10000
            or len(request.stations_m) * vertices > 100000):
        return dict(status="too_large")
    rows = [_section(request, s) for s in request.stations_m]
    # Only the built-in demos offer a finer sweep. Every point is recomputed,
    # never interpolated between the original independent measurements.
    sweep = [_section(request, round(road.length * i / 60, 8)) for i in range(61)] if demo else []
    return dict(
        status="ok", sha256=digest, scenario_id=request.scenario_id,
        road=dict(id=road.road_id, length_m=road.length, width_m=road.width,
                  source=road.source, grade=road.scale.grade,
                  error_bound_m=road.scale.error_bound_m),
        distresses=[dict(id=item.distress_id, kind=item.kind, source=item.source,
                         grade=item.scale.grade, depth_m=item.depth_m,
                         shape="bbox_proxy" if item.bbox_proxy else "contour",
                         points=_outline(item)) for item in records],
        sections=rows, sweep=sweep,
    )


def _cycling(ctx, dataset):
    # Reuse manual-threshold validation and the independent valid denominators.
    result = cycling(ctx, Turn(question="骑行统计", dataset=dataset, intent="cycling"))
    return dict(status=result.status, **result.data)


def _read_part(function, *args):
    try:
        return function(*args)
    except FileNotFoundError:
        return dict(status="missing")
    except (ValueError, OSError, RecursionError, ArithmeticError, GEOSException):
        return dict(status="invalid")


def overview(ctx, dataset, demo):
    if dataset not in ctx.allowed:
        raise ValueError("unavailable dataset")
    return dict(dataset=dataset, demo=demo,
                geometry=_read_part(geometry, ctx, dataset, demo),
                cycling=_read_part(_cycling, ctx, dataset))


def priority(weights=None):
    raw = (EXAMPLES / "repair-priority-synthetic.json").read_text(encoding="utf-8")
    data = json.loads(raw, object_pairs_hook=sections.unique_keys)
    if weights is not None:
        data["weights"] = weights
    return repair_priority.evaluate(repair_priority.BatchInput.model_validate(data))


def inspection():
    with tempfile.TemporaryDirectory() as folder:
        steps = workflow.demo(Path(folder))
    status = "failed" if any(s["status"] == "failed" for s in steps.values()) else "passed"
    return dict(mode="synthetic", status=status, steps=steps)
