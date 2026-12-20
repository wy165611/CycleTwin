"""Priority grading V0 for workbench geometry (inferred, opt-in).

Reads the ``geometry_v0``, ``lane`` and ``exposure`` payloads that the workbench
produces, and grades each defect with the frozen V0 rules in
``priority_grading_v0.py``. Method A (geometry) and Method B (rider behaviour)
are reported side by side for every defect. No combined grade is produced.

Assumptions (to confirm before relying on the output):
1. One CandidateV0Input per defect. Its ``distresses`` holds only that defect, so
   its occupancy does not include other defects in the scenario.
2. Max occupancy is the station in the defect's s-range, clipped to the road, with
   the largest ``loss_ratio = 1 - max_clear / W``. ``max_occupancy_station`` finds
   it on a grid. Ties go to the lowest station.
3. One ExposureInput is shared by every defect in the scenario.
4. Crossing boundary. It is built only when ``lane.divider_d_m`` and
   ``lane.divider_type`` are both given. ``divider_type`` must be a V0
   BoundaryType, and it sets ``has_crossable_boundary`` (``none_*`` is not
   crossable). Without ``divider_d_m`` the status is ``not_applicable`` and the
   warning is ``divider_missing``. Without ``divider_type`` the status is
   ``missing_evidence`` and the warning is ``divider_type_undeclared``. In both
   cases Method B holds with ``crossing_boundary_missing``, and Method A still
   runs. ``divider_d_m`` only confirms a divider exists. It does not place riders.
5. ``scenario_id`` comes from geometry_v0 only. A scenario without one holds with
   ``scenario_id_missing``. No id is invented.
6. Rider observations are optional, keyed by distress_id, and must have
   ``source == "inferred"``. The caller can supply them. Without them, the
   trajectory extractor (``workbench/trajectory.py``) runs. Its default returns none
   and gives ``trajectory_extraction_not_implemented``, so Method B holds.
7. Inferred geometry is treated as a measured road width. Its error bound is
   ``geometry_v0.road.scale.error_bound_m``.
8. Inferred provenance passes only through the ``allow_inferred`` opt-in in
   ``priority_grading_v0.py``. The CLI still rejects it.
9. Exposure. Speed comes from ``speed_samples_kmh``, or from ``v85_kmh`` with
   ``speed_sample_count``. Volume comes from ``vehicle_count`` over ``duration_s``,
   split across ``lane_count`` lanes (default 1). Missing or insufficient evidence
   widens the exposure interval and adds a missing reason. Method B holds only when
   the wider interval changes its grade.
10. ``gsd.reference.detections`` (area, long and short sides) is passed through as
   ``gsd_reference`` for display. It does not change any grade.
11. The station search is capped at MAX_STATION_EVALUATIONS cross-section calls per
   request. A longer road or defect span raises ValueError, which the API returns as 422.
12. A scenario whose defect contours hold more than MAX_TOTAL_VERTICES vertices in total
   returns status "hold" with the reason ``vertex_limit_exceeded``. No station search runs.

Inputs are validated strictly. Malformed or inconsistent input raises ValueError
(pydantic's ValidationError is a ValueError subclass). Messages name the section
and field, for example ``exposure.separation``.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from math import floor
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, ValidationError, model_validator

from contracts import Contract, Distress, Nonnegative, Number, Road
from cross_section import cross_section
from priority_grading_v0 import (
    V0_LIMITATIONS,
    BatchV0Input,
    BoundaryType,
    CrossingBoundary,
    ExposureInputModel,
    SeparationType,
    V0Observation,
    evaluate_batch,
    evaluate_method_a,
)
from sections import Request
from workbench.trajectory import TrajectoryExtractor, TrajectoryExtractorBase

SCOPE = "workbench_inferred_geometry_v0"
NOTICE = "V0 pilot rules on inferred single-frame workbench geometry; experimental, not research evidence"
WORKBENCH_LIMITATIONS = (
    "inferred_geometry_single_frame_grade_B_not_measured",
    "per_defect_occupancy_isolated_from_other_defects",
    "station_search_is_grid_not_exact_maximum",
    "rider_observations_supplied_by_caller_not_derived_from_video",
    "crossing_boundary_declared_from_lane_not_detected",
)
_INFERRED_OPT_IN = {"allow_inferred": True}
STATION_STEP_M = 0.05  # grid spacing along s
_TIE_DIGITS = 12  # loss ratios equal to this many decimals count as a tie
# Workbench limit, not a V0 rule. One cross-section call takes about 0.21 ms on the DSW
# instance, so this cap bounds one request to a few seconds of station search.
MAX_STATION_EVALUATIONS = 20000
# Workbench limit on the vertices of all defect contours in one request, summed over defects.
MAX_TOTAL_VERTICES = 2000


class GeometryHold(Contract):
    """geometry_v0 when the scenario holds: ``{"status": "hold", "reasons": [...]}``."""

    status: Literal["hold"]
    reasons: tuple[str, ...] = Field(min_length=1)


class LaneView(Contract):
    """The workbench ``lane`` payload, with an optional declared divider type."""

    status: Literal["ok", "hold", "unavailable"]
    divider_d_m: Number | None = None
    reasons: tuple[str, ...]
    width_m: Nonnegative | None = None
    length_m: Nonnegative | None = None
    error_m: Nonnegative | None = None
    divider_type: BoundaryType | None = None


class ExposurePayload(Contract):
    """Workbench ``exposure`` payload. Converts to ExposureInputModel with q_lane_vph derived.

    Speed: ``speed_samples_kmh``, or ``v85_kmh`` with ``speed_sample_count``.
    Volume: ``vehicle_count`` over ``duration_s``, split across ``lane_count`` lanes:
    q_lane_vph = 3600 * vehicle_count / (duration_s * lane_count). Missing or
    insufficient evidence is passed on, and ExposureInputModel reports it.
    """

    separation: SeparationType
    speed_samples_kmh: tuple[Nonnegative, ...] | None = None
    v85_kmh: Nonnegative | None = None
    speed_sample_count: Annotated[int, Field(strict=True, ge=0)] | None = None
    vehicle_count: Annotated[int, Field(strict=True, ge=0)] | None = None
    duration_s: Annotated[float, Field(strict=True, allow_inf_nan=False, gt=0)] | None = None
    lane_count: Annotated[int, Field(strict=True, ge=1)] | None = None

    @model_validator(mode="after")
    def _check_consistency(self) -> "ExposurePayload":
        if self.speed_samples_kmh is not None and self.v85_kmh is not None:
            raise ValueError("give speed_samples_kmh or v85_kmh, not both")
        if self.speed_samples_kmh is not None and self.speed_sample_count is not None:
            raise ValueError("speed_sample_count is derived from speed_samples_kmh")
        if self.v85_kmh is not None and self.speed_sample_count is None:
            raise ValueError("v85_kmh requires speed_sample_count")
        if self.lane_count is not None and (self.vehicle_count is None or self.duration_s is None):
            raise ValueError("lane_count requires vehicle_count and duration_s")
        return self

    def to_model(self) -> ExposureInputModel:
        vehicles, q_lane = self.vehicle_count, None
        if vehicles is not None and self.duration_s is not None:
            q_lane = 3600 * vehicles / (self.duration_s * (self.lane_count or 1))
            vehicles = None
        return ExposureInputModel(
            separation=self.separation,
            speed_samples_kmh=self.speed_samples_kmh,
            v85_kmh=self.v85_kmh,
            speed_sample_count=self.speed_sample_count,
            vehicle_count=vehicles,
            duration_s=self.duration_s,
            q_lane_vph=q_lane,
        )


class GsdDetection(Contract):
    """One reference-frame detection measured by ``workbench/video/gsd.py``. Display only."""

    id: str | Annotated[int, Field(strict=True)] | None = None
    class_id: Annotated[int, Field(strict=True, ge=0)] | None = None
    confidence: Number | None = None
    bbox_proxy: bool | None = None
    area_px2: Nonnegative | None = None
    long_px: Nonnegative | None = None
    short_px: Nonnegative | None = None
    area_m2: Nonnegative | None = None
    long_m: Nonnegative | None = None
    short_m: Nonnegative | None = None
    long_error_bound_m: Nonnegative | None = None


class GsdReference(Contract):
    """``gsd.reference``: the frame that defines the scenario, with its measured detections."""

    frame: Annotated[int, Field(strict=True, ge=0)]
    time_s: Nonnegative
    frame_id: Annotated[str, Field(min_length=1)]
    detections: tuple[GsdDetection, ...]


class PriorityV0Request(Contract):
    """Body of POST /api/priority/v0. Rider observations are not accepted over HTTP.

    ``gsd`` is optional: the workbench gsd object. Only its reference detections are shown.
    """

    geometry_v0: dict[str, Any]
    lane: dict[str, Any]
    exposure: dict[str, Any]
    gsd: dict[str, Any] | None = None


def _checked(section: str, model: type[BaseModel], payload: object) -> Any:
    """Validate one section. A failure raises ValueError naming each field, e.g. ``lane.divider_type``."""
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        problems = [".".join([section, *map(str, item["loc"])]) + ": "
                    + item["msg"].removeprefix("Value error, ")
                    for item in exc.errors()]
        raise ValueError("; ".join(problems)) from None


def _parse_geometry(payload: Mapping) -> GeometryHold | Request:
    if isinstance(payload, dict) and "status" in payload:
        return _checked("geometry_v0", GeometryHold, payload)
    return _checked("geometry_v0", Request, payload)


def _parse_observations(
    payload: Mapping[str, Sequence[Mapping]] | None,
    known_ids: set[str],
) -> dict[str, list[dict]]:
    if not payload:
        return {}
    unknown = sorted(set(payload) - known_ids)
    if unknown:
        raise ValueError(f"observations given for unknown distress_id: {unknown}")
    parsed: dict[str, list[dict]] = {}
    for distress_id, rows in payload.items():
        checked = []
        for row in rows:
            model = V0Observation.model_validate(row, context=_INFERRED_OPT_IN)
            if model.source != "inferred":
                raise ValueError(f"observations for {distress_id} must have source 'inferred'")
            checked.append(dict(row))
        parsed[distress_id] = checked
    return parsed


def _crossing_from_lane(lane: LaneView) -> tuple[CrossingBoundary | None, str, list[str]]:
    if lane.divider_d_m is None:
        return None, "not_applicable", ["divider_missing"]
    if lane.divider_type is None:
        return None, "missing_evidence", ["divider_type_undeclared"]
    boundary = CrossingBoundary(
        has_crossable_boundary=not lane.divider_type.startswith("none_"),
        boundary_type=lane.divider_type,
        boundary_description=(
            f"lane divider at d={lane.divider_d_m:.3f} m from the motor-vehicle edge, "
            f"declared type {lane.divider_type}"
        ),
    )
    return boundary, "declared", []


def _crossing_view(status: str, boundary: CrossingBoundary | None) -> dict:
    if boundary is None:
        return dict(status=status, has_crossable_boundary=None, boundary_type=None,
                    boundary_description=None)
    return dict(status=status, has_crossable_boundary=boundary.has_crossable_boundary,
                boundary_type=boundary.boundary_type,
                boundary_description=boundary.boundary_description)


def _hold(reasons: Sequence[str]) -> dict:
    return dict(grade="HOLD", grade_interval=None, hold_reasons=sorted(set(reasons)), warnings=[])


def _scenario_hold(reasons: Sequence[str], scenario_id: str | None = None) -> dict:
    return dict(
        schema_version="v0", scope=SCOPE, experimental=True, notice=NOTICE,
        status="hold", hold_reasons=sorted(set(reasons)), scenario_id=scenario_id,
        defects=[], limitations=[*V0_LIMITATIONS, *WORKBENCH_LIMITATIONS],
    )


def _trajectory_reason(
    extractor: TrajectoryExtractorBase,
    job: Any,
    lane: Mapping,
    gsd: Mapping | None,
    *,
    needed: bool,
) -> str | None:
    """Ask the extractor when some defect has no caller observations.

    Returns the reason code when the extractor gives no observations, else None.
    """
    if not needed:
        return None
    rows = extractor.observations(job, lane, gsd)
    if rows:
        raise NotImplementedError(
            "trajectory observations cannot be attached to a distress_id yet")
    return extractor.last_reason or "trajectory_observations_empty"


def _with_hold_reason(method_b: dict, reason: str) -> dict:
    """Add a reason to a Method B view that holds because it has no observations."""
    if method_b["grade"] != "HOLD":
        raise RuntimeError("Method B without observations must hold")
    return {**method_b, "hold_reasons": sorted({*method_b["hold_reasons"], reason})}


def defect_span_m(distress: Distress) -> tuple[float, float]:
    """Along-road (s) extent of a contour or bbox_proxy defect."""
    if distress.bbox_proxy is not None:
        x0, _, x1, _ = distress.bbox_proxy
        return float(x0), float(x1)
    along = [point[0] for point in distress.contour]
    return float(min(along)), float(max(along))


def station_grid(low: float, high: float, step_m: float = STATION_STEP_M) -> list[float]:
    """Ascending stations from ``low`` to ``high``, both included, spaced at most ``step_m``."""
    if high < low or step_m <= 0:
        raise ValueError("invalid station range")
    count = floor((high - low) / step_m + 1e-9)
    stations = [min(high, low + k * step_m) for k in range(count + 1)]
    if high - stations[-1] > 1e-9:
        stations.append(high)
    return stations


def station_budget(road: Road, distresses: Sequence[Distress]) -> int:
    """Upper bound on the cross-section calls that the station search makes for these defects.

    Computed from the spans alone, so an oversized span is rejected before any list is built.
    """
    total = 0
    for distress in distresses:
        low, high = defect_span_m(distress)
        low, high = max(0.0, low), min(road.length, high)
        if low <= high:
            total += floor((high - low) / STATION_STEP_M + 1e-9) + 2
    return total


def max_occupancy_station(
    road: Road,
    distress: Distress,
    scenario_id: str,
    *,
    step_m: float = STATION_STEP_M,
) -> dict | None:
    """Station with the largest loss ratio over the defect's s-range, or None if off the road."""
    low, high = defect_span_m(distress)
    low, high = max(0.0, low), min(road.length, high)
    if low > high:
        return None
    stations = station_grid(low, high, step_m)
    best_key = best_station = best_clear = None
    for station in stations:
        section = cross_section(road, (distress,), station, scenario_id=scenario_id)
        key = round(section.loss_ratio, _TIE_DIGITS)
        if best_key is None or key > best_key:
            best_key, best_station, best_clear = key, station, section.max_clear_m
    return dict(
        station_m=best_station,
        loss_ratio=best_key,
        max_clear_m=best_clear,
        span_m=[low, high],
        step_m=step_m,
        stations_evaluated=len(stations),
    )


def _gsd_reference(gsd: Mapping | None) -> dict | None:
    """Reference-frame detections from the workbench gsd object, validated for display.

    Returns None when ``gsd`` or its ``reference`` is absent. Raises ValueError when the
    reference is malformed. The result never affects grading.
    """
    if gsd is None:
        return None
    if not isinstance(gsd, Mapping):
        raise ValueError("gsd must be an object")
    reference = gsd.get("reference")
    if reference is None:
        return None
    return _checked("gsd.reference", GsdReference, reference).model_dump(mode="json")


def evaluate_priority_v0(
    geometry_v0: Mapping,
    lane: Mapping,
    exposure: Mapping,
    observations: Mapping[str, Sequence[Mapping]] | None = None,
    *,
    extractor: TrajectoryExtractorBase | None = None,
    job: Any = None,
    gsd: Mapping | None = None,
) -> dict:
    """Grade every defect of one workbench scenario with V0 Method A and Method B side by side.

    ``geometry_v0`` is either ``{"status": "hold", "reasons": [...]}`` or a scenario
    dict (schema_version, scenario_id, road, distresses, stations_m). A hold returns
    status "hold" with the geometry reasons and no defects.

    ``observations`` maps distress_id to V0Observation dicts with source "inferred".
    A defect without them gets rider observations from ``extractor`` (default
    ``TrajectoryExtractor``, which returns none). The extractor's reason is added to
    that defect's Method B hold reasons. ``job`` and ``gsd`` are passed to the
    extractor unchanged.

    Each defect gets one entry with ``station``, ``crossing_boundary``, ``method_a``,
    ``method_b`` and ``warnings``. No merged grade is returned.

    ``gsd`` is the workbench gsd object. Its reference detections come back as
    ``gsd_reference`` for display. They do not change any grade.
    """
    geometry = _parse_geometry(geometry_v0)
    lane_view = _checked("lane", LaneView, lane)
    exposure_model = _checked("exposure", ExposurePayload, exposure).to_model()
    gsd_reference = _gsd_reference(gsd)
    if isinstance(geometry, GeometryHold):
        _parse_observations(observations, set())
        return _scenario_hold(geometry.reasons)
    observed = _parse_observations(observations, {d.distress_id for d in geometry.distresses})
    if geometry.scenario_id is None:
        return _scenario_hold(["scenario_id_missing"])
    if lane_view.status != "ok":
        raise ValueError("lane.status must be ok when geometry_v0 is a scenario")
    if not geometry.distresses:
        return _scenario_hold(["no_defects_in_scenario"], geometry.scenario_id)
    if sum(len(d.contour) for d in geometry.distresses) > MAX_TOTAL_VERTICES:
        return _scenario_hold(["vertex_limit_exceeded"], geometry.scenario_id)
    if station_budget(geometry.road, geometry.distresses) > MAX_STATION_EVALUATIONS:
        raise ValueError(
            f"station search needs more than {MAX_STATION_EVALUATIONS} cross-section "
            "evaluations; shorten the road or the defect spans")

    scenario_id = geometry.scenario_id
    boundary, boundary_status, boundary_warnings = _crossing_from_lane(lane_view)
    road_payload = geometry.road.model_dump(mode="json")
    exposure_payload = exposure_model.model_dump(mode="json")
    defects = sorted(geometry.distresses, key=lambda item: item.distress_id)
    trajectory_reason = _trajectory_reason(
        extractor or TrajectoryExtractor(), job,
        lane_view.model_dump(mode="json"), gsd,
        needed=any(not observed.get(d.distress_id) for d in defects),
    )

    stations: dict[str, dict | None] = {}
    rows: dict[str, dict] = {}
    candidates: list[dict] = []
    for distress in defects:
        distress_id = distress.distress_id
        station = max_occupancy_station(geometry.road, distress, scenario_id)
        stations[distress_id] = station
        if station is None:
            rows[distress_id] = dict(method_a=_hold(["defect_outside_road"]),
                                     method_b=_hold(["defect_outside_road"]))
        elif boundary is None:
            rows[distress_id] = dict(
                method_a=evaluate_method_a(geometry.road, (distress,), station["station_m"],
                                           scenario_id=scenario_id),
                method_b=_hold(["crossing_boundary_missing"]),
            )
        else:
            candidates.append(dict(
                candidate_id=distress_id,
                source="inferred",
                scenario_id=scenario_id,
                road=road_payload,
                distresses=[distress.model_dump(mode="json")],
                station_m=station["station_m"],
                crossing_boundary=boundary.model_dump(mode="json"),
                exposure=exposure_payload,
                observations=observed.get(distress_id, []),
            ))

    if candidates:
        batch = BatchV0Input.model_validate(
            dict(schema_version="v0", source="inferred", candidates=candidates),
            context=_INFERRED_OPT_IN,
        )
        result = evaluate_batch(batch, allow_inferred=True)
        for item in result["candidates"]:
            view = item["primary_parallel_view"]
            rows[item["candidate_id"]] = dict(method_a=view["method_a"], method_b=view["method_b"])

    if trajectory_reason is not None:
        for distress_id, row in rows.items():
            if not observed.get(distress_id):
                row["method_b"] = _with_hold_reason(row["method_b"], trajectory_reason)

    return dict(
        schema_version="v0", scope=SCOPE, experimental=True, notice=NOTICE,
        status="ok", hold_reasons=[], scenario_id=scenario_id, gsd_reference=gsd_reference,
        defects=[
            dict(
                distress_id=distress.distress_id,
                station=stations[distress.distress_id],
                crossing_boundary=_crossing_view(boundary_status, boundary),
                method_a=rows[distress.distress_id]["method_a"],
                method_b=rows[distress.distress_id]["method_b"],
                warnings=sorted(set(boundary_warnings)),
            )
            for distress in defects
        ],
        limitations=[*V0_LIMITATIONS, *WORKBENCH_LIMITATIONS],
    )
