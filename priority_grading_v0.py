"""CycleTwin V0 pilot frozen priority grading rules (offline synthetic CLI).

Implements the five V0 pilot freeze revisions without altering existing frozen
thresholds from the literature audit:

1. Parallel primary display of Method A (geometry initial grade) and Method B
   (cycling behavior + motor-vehicle exposure grade) without forcing a single
   combined grade; explicit pre-registered M1 (A+E) vs M2 (A+E+B) fusion rules.
2. Site-level field coding contract with unique anonymous ``rider_pass_id`` per
   site, explicit ``CrossingBoundary`` specification (crack crossings are NOT
   lane crossings), and four-valued ``crossing`` enum separating ``yes``,
   ``no``, ``unknown``, and ``not_applicable``.
3. ``N_min = 30`` treated strictly as a pilot gate (not a statistical
   reliability guarantee); every metric reports ``yes/denominator`` and
   ``unknown`` counts plus Rule-of-Three 95% upper bound when ``yes == 0``;
   row-level consistency check between ``stop_push`` and ``slowdown`` so
   confirmed non-slowdown rows can never flip into stop/push worst cases.
4. Default ``HOLD`` when geometric measurement error straddles grade cutoffs,
   explicitly propagating road-width measurement error ``error_bound_m`` into
   the exact 2D box ``(c', W')``.
5. Controlled ablation strictly shares an identical ``ExposureInput`` between
   M1 (geometry + same traffic exposure) and M2 (geometry + same traffic
   exposure + cycling behavior) so the marginal effect of cycling behavior is
   isolated.

All arithmetic runs in exact rational numbers (``fractions.Fraction``).
No real media, private data, LLM, or remote GPU is accessed.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
import itertools
import json
import math
import os
import stat
from statistics import median
from typing import Annotated, Literal, Sequence

from pydantic import Field, ValidationError, ValidationInfo, field_validator, model_validator

from contracts import Contract, Distress, Grade, Nonnegative, Ref, Road, Source, require_metric
from cross_section import Section, cross_section
from pilot_stats import Frames, Gates, Speed, State, exact, unique
from repair_priority import HOLD_LABEL

# =============================================================================
# 1. Frozen V0 Pilot Thresholds (Exact Rational Constants)
# =============================================================================

SCHEMA_VERSION = "v0"

# Step 0: Gates
ALLOWED_GRADES = frozenset({Grade.A, Grade.B})
ERROR_BOUND_MAX_M = Fraction(1, 10)       # 0.10 m hard gate
ERROR_BOUND_TARGET_A_M = Fraction(1, 20)  # 0.05 m recommended for Grade A
N_MIN = 30                                # pilot gate only (NOT reliability guarantee)
M_MIN = 20                                # minimum motor-vehicle speed samples
T_MIN_S = Fraction(900, 1)                # 900 s (15 min) minimum volume window
MISSING_WARN = Fraction(1, 10)            # 0.10 missing-rate warning threshold

# Step 1A: Method A (Static Geometric Net Clear Width)
BODY_WIDTH_M = Fraction(1, 1)             # 1.00 m single-file dynamic width
BUFFER_M = Fraction(1, 4)                 # 0.25 m lateral shy distance per side
W_CRIT_M = Fraction(3, 2)                 # 1.50 m HIGH/MEDIUM threshold (< 1.50 => HIGH)
W_COMF_M = Fraction(2, 1)                 # 2.00 m MEDIUM/LOW threshold (< 2.00 => MEDIUM)
RHO_HIGH = Fraction(1, 2)                 # 0.50 loss_ratio HIGH threshold (>= 0.50 => HIGH)
RHO_MED = Fraction(1, 4)                  # 0.25 loss_ratio MEDIUM threshold (>= 0.25 => MEDIUM)

# Optional measured depth advisory references (never overrides main grade)
DEPTH_POTHOLE_MOD_M = Fraction(1, 40)     # 0.025 m
DEPTH_POTHOLE_HIGH_M = Fraction(1, 20)    # 0.050 m

# Step 1B: Method B Individual Event Thresholds (matches pilot_stats.DEMO)
INDIV_OFFSET_M = Fraction(1, 4)           # 0.25 m
INDIV_SLOWDOWN = Fraction(3, 20)          # 0.15
CROSSING_REDLINE = Fraction(1, 20)        # 0.05

# Step 1B: Group Disturbance Rate Thresholds -> sublevels {0, 1, 2}
TH_CROSS_D2 = Fraction(0, 1)              # c=0: ==0; c=1: (0, 1/20); c=2: >= 1/20
TH_CROSS_D3 = Fraction(1, 20)             # 5%
TH_SP_D2 = Fraction(1, 20)                # 5%
TH_SP_D3 = Fraction(3, 20)                # 15%
TH_OFF_D2 = Fraction(1, 4)                # 25%
TH_OFF_D3 = Fraction(1, 2)                # 50%
TH_SLOW_D2 = Fraction(3, 20)              # 15%
TH_SLOW_D3 = Fraction(3, 10)              # 30%

# Step 2: Adjacent Motor-Vehicle Exposure Thresholds -> {1(E1), 2(E2), 3(E3)}
TH_V_E2_KMH = Fraction(30, 1)             # <= 30 => E1; (30, 40] => E2; > 40 => E3
TH_V_E3_KMH = Fraction(40, 1)
TH_Q_E2_VPH = Fraction(150, 1)            # <= 150 => E1; (150, 300] => E2; > 300 => E3
TH_Q_E3_VPH = Fraction(300, 1)

# Step 3: Within-Tier Safety-Oriented Default Weights
DEFAULT_TIEBREAK_WEIGHTS: dict[str, Fraction] = {
    "crossing": Fraction(1, 2),           # 0.50
    "offset": Fraction(1, 5),             # 0.20
    "slowdown": Fraction(3, 10),          # 0.30
}

LEVEL_TO_LABEL: dict[int, str] = {1: "LOW", 2: "MEDIUM", 3: "HIGH"}
DISTURBANCE_LABEL: dict[int, str] = {1: "D1", 2: "D2", 3: "D3"}
EXPOSURE_LABEL: dict[int, str] = {1: "E1", 2: "E2", 3: "E3"}
BEHAVIOR_KEYS = ("crossing", "stop_push", "offset", "slowdown")
ENDPOINT_SNAP_TOL = Fraction(1, 10**12)

CrossingState = Literal["yes", "no", "unknown", "not_applicable"]
ResponseState = Literal["riding", "distress_stop", "distress_push",
                        "distress_stop_and_push", "unknown"]
BoundaryType = Literal[
    "paint_line",
    "curb_edge",
    "soft_bollard_line",
    "unmarked_lane_edge",
    "none_hard_barrier",
    "none_no_adjacent_motor_lane",
]
SeparationType = Literal["hard_physical", "non_physical_or_crossable", "unknown"]

V0_LIMITATIONS: tuple[str, ...] = (
    "v0_pilot_freeze_synthetic_cli_only",
    "proxy_indicators_never_convert_to_crash_probability",
    "monocular_imagery_never_infers_distress_depth",
    "n_min_30_is_pilot_gate_not_statistical_reliability_guarantee",
    "zero_of_30_crossing_has_9.50pct_exact_95pct_upper_bound_not_below_5pct",
    "crack_crossing_is_not_lane_crossing_requires_explicit_motor_bike_boundary",
    "primary_view_keeps_method_a_and_method_b_parallel_without_forced_single_grade",
    "controlled_ablation_shares_identical_exposure_between_m1_and_m2",
    "sensitivity_bounds_are_unknown_extremes_not_confidence_intervals",
)


# =============================================================================
# 2. Field Coding & Input Contracts (Revision 2)
# =============================================================================

def _require_inferred_opt_in(value: str, info: ValidationInfo) -> str:
    """Accept ``inferred`` provenance only when validated with ``allow_inferred=True`` context."""
    if value == "inferred":
        context = info.context if isinstance(info.context, dict) else {}
        if context.get("allow_inferred") is not True:
            raise ValueError("inferred source requires validation context allow_inferred=True")
    return value


class CrossingBoundary(Contract):
    """Explicit definition of the bike/motor-vehicle boundary at a distress site.

    Crossing a pavement crack is NOT a lane crossing. ``boundary_description``
    must name the exact motor-vehicle/bicycle boundary line being coded (or
    explain why no crossable boundary exists).
    """

    has_crossable_boundary: bool
    boundary_type: BoundaryType
    boundary_description: Annotated[str, Field(pattern=r"\S")]

    @model_validator(mode="after")
    def check_boundary_consistency(self) -> "CrossingBoundary":
        is_none_type = self.boundary_type.startswith("none_")
        if self.has_crossable_boundary and is_none_type:
            raise ValueError("has_crossable_boundary=True cannot use a 'none_*' boundary_type")
        if not self.has_crossable_boundary and not is_none_type:
            raise ValueError("has_crossable_boundary=False requires a 'none_*' boundary_type")
        return self


class V0Observation(Contract):
    """Site-level anonymous rider pass record for V0 field coding.

    One record represents exactly one rider pass at one distress site
    (enforced by unique ``rider_pass_id`` within each candidate).
    """

    rider_pass_id: Ref
    source: Literal["synthetic", "manual", "inferred"]
    upstream_free: State
    offset_m: Annotated[float, Field(strict=True, allow_inf_nan=False)] | None
    crossing: CrossingState
    response: ResponseState
    upstream: Annotated[Frames | Gates, Field(discriminator="method")] | None
    min_speed_mps: Speed | None
    note: str | None = None

    @field_validator("source")
    @classmethod
    def _gate_inferred_source(cls, value: str, info: ValidationInfo) -> str:
        return _require_inferred_opt_in(value, info)


class ExposureInputModel(Contract):
    """Pydantic input model for Item 17 adjacent motor-vehicle exposure."""

    separation: SeparationType
    speed_samples_kmh: tuple[Nonnegative, ...] | None = None
    v85_kmh: Nonnegative | None = None
    speed_sample_count: Annotated[int, Field(strict=True, ge=0)] | None = None
    vehicle_count: Annotated[int, Field(strict=True, ge=0)] | None = None
    duration_s: Annotated[float, Field(strict=True, allow_inf_nan=False, gt=0)] | None = None
    q_lane_vph: Nonnegative | None = None

    def to_dataclass(self) -> "ExposureInput":
        return ExposureInput(
            separation=self.separation,
            speed_samples_kmh=self.speed_samples_kmh,
            v85_kmh=self.v85_kmh,
            speed_sample_count=self.speed_sample_count,
            vehicle_count=self.vehicle_count,
            duration_s=self.duration_s,
            q_lane_vph=self.q_lane_vph,
        )


@dataclass(frozen=True)
class ExposureInput:
    """Item 17 adjacent motor-vehicle exposure input."""

    separation: SeparationType
    speed_samples_kmh: tuple[float | int | Fraction, ...] | None = None
    v85_kmh: float | int | Fraction | None = None
    speed_sample_count: int | None = None
    vehicle_count: int | None = None
    duration_s: float | int | Fraction | None = None
    q_lane_vph: float | int | Fraction | None = None


class CandidateV0Input(Contract):
    """One synthetic distress-site candidate for the V0 offline CLI."""

    candidate_id: Ref
    source: Literal["synthetic", "inferred"]
    scenario_id: Ref
    road: Road
    road_width_measured: bool = True
    distresses: tuple[Distress, ...]
    station_m: Nonnegative
    crossing_boundary: CrossingBoundary
    exposure: ExposureInputModel
    observations: tuple[V0Observation, ...]
    baseline_observations: tuple[V0Observation, ...] | None = None

    @field_validator("source")
    @classmethod
    def _gate_inferred_source(cls, value: str, info: ValidationInfo) -> str:
        return _require_inferred_opt_in(value, info)


class BatchV0Input(Contract):
    """Batch synthetic input for the V0 CLI."""

    schema_version: Literal["v0"]
    source: Literal["synthetic", "inferred"]
    candidates: tuple[CandidateV0Input, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def check_ids(self) -> "BatchV0Input":
        ids = [c.candidate_id for c in self.candidates]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate candidate_id")
        return self

    @field_validator("source")
    @classmethod
    def _gate_inferred_source(cls, value: str, info: ValidationInfo) -> str:
        return _require_inferred_opt_in(value, info)


# =============================================================================
# 3. Formatting & Exact Rational Helpers
# =============================================================================

def _exact_finite(value: float | int | Fraction, name: str) -> Fraction:
    """Convert non-bool finite numeric value to exact Fraction."""
    if isinstance(value, bool):
        raise ValueError(f"{name} must not be bool")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    if isinstance(value, Fraction):
        return value
    return exact(value)


def _fmt_frac(value: Fraction | None) -> str | None:
    return None if value is None else f"{value.numerator}/{value.denominator}"


def _to_float(value: Fraction | None) -> float | None:
    return None if value is None else float(value)


def zero_event_upper_bound_95(denominator: int) -> float:
    """Exact one-sided 95% upper bound for 0/denominator (Hanley & Lippman-Hand 1983)."""
    if denominator <= 0:
        raise ValueError("denominator must be positive")
    return 1.0 - (0.05 ** (1.0 / denominator))


def _check_synthetic_candidate(candidate: CandidateV0Input, *, allow_inferred: bool = False) -> None:
    """Synthetic-only by default; ``allow_inferred=True`` also admits inferred records."""
    allowed = {"synthetic", "inferred"} if allow_inferred else {"synthetic"}
    if candidate.source not in allowed:
        raise ValueError("synthetic candidate source required")
    if candidate.road.source not in allowed:
        raise ValueError("synthetic geometry required for road")
    if any(item.source not in allowed for item in candidate.distresses):
        raise ValueError("synthetic geometry required for distresses")
    if any(obs.source not in allowed for obs in candidate.observations):
        raise ValueError("synthetic observations required")
    if candidate.baseline_observations is not None:
        if any(obs.source not in allowed for obs in candidate.baseline_observations):
            raise ValueError("synthetic baseline_observations required")


# =============================================================================
# 4. Step 1A: Method A (Geometric Initial Grade + 2D Error Box, Revision 4)
# =============================================================================

def method_a_point_grade(
    max_clear_m: Fraction,
    road_width_m: Fraction,
    has_occupancy: bool,
) -> int:
    """Weakest-link grade g_A(c; W) in {1(LOW), 2(MEDIUM), 3(HIGH)}.

    Monotone non-increasing in ``max_clear_m`` and monotone non-decreasing in
    ``road_width_m`` (when ``has_occupancy=True`` and ``c`` is fixed).
    """
    if road_width_m <= 0:
        raise ValueError("road_width_m must be positive")
    if max_clear_m < 0 or max_clear_m > road_width_m:
        raise ValueError("max_clear_m must lie in [0, road_width_m]")
    if not has_occupancy or max_clear_m == road_width_m:
        return 1
    loss_ratio = Fraction(1, 1) - max_clear_m / road_width_m
    if max_clear_m < W_CRIT_M or loss_ratio >= RHO_HIGH:
        return 3
    if max_clear_m < W_COMF_M or loss_ratio >= RHO_MED:
        return 2
    return 1


def _exact_max_clear_from_section(section: Section) -> tuple[Fraction, Fraction, Fraction]:
    """Compute exact Fraction width W, max_clear_m c, and loss_ratio = 1 - c/W."""
    w_exact = exact(section.road.width)
    if not section.free_m:
        c_exact = Fraction(0, 1)
    else:
        c_exact = max(exact(high) - exact(low) for low, high in section.free_m)
    if c_exact > w_exact:
        c_exact = w_exact
    if c_exact < 0:
        c_exact = Fraction(0, 1)
    rho_exact = Fraction(1, 1) - c_exact / w_exact
    return w_exact, c_exact, rho_exact


def _max_clear_bounds(
    free_m: tuple[tuple[float, float], ...],
    w_exact: Fraction,
    delta_w: Fraction,
    eps_d: Fraction,
) -> tuple[Fraction, Fraction, list[str]]:
    """Bound the maximum width over all nominal free spans, not just today's widest.

    Each span gets its own endpoint uncertainty: delta_w on a road edge, eps_d
    on a distress edge. The extrema of their maximum are bounded by the maximum
    of their lower bounds and the maximum of their upper bounds, even when the
    two maxima come from different spans.
    """
    if not free_m:
        # Preserve the existing conservative allowance for a fully blocked section.
        return Fraction(0), 2 * eps_d, ["no_positive_free_span_used_2eps_d"]
    bounds = []
    for low, high in free_m:
        lo_ex, hi_ex = exact(low), exact(high)
        span = hi_ex - lo_ex
        touches_zero = abs(lo_ex) <= ENDPOINT_SNAP_TOL
        touches_w = abs(w_exact - hi_ex) <= ENDPOINT_SNAP_TOL
        error = (delta_w if touches_zero else eps_d) + (delta_w if touches_w else eps_d)
        tag = ("road0" if touches_zero else "distress") + "_" + ("roadW" if touches_w else "distress")
        bounds.append((max(Fraction(0), span - error), span + error, tag))

    c_lo = max(lo for lo, _, _ in bounds)
    c_hi = max(hi for _, hi, _ in bounds)
    contributors = sorted({tag for lo, hi, tag in bounds if lo == c_lo or hi == c_hi})
    return c_lo, c_hi, contributors


def _depth_advisory(distresses: tuple[Distress, ...]) -> list[dict]:
    """Optional measured depth annotations (never overrides main grade)."""
    notes = []
    for d in distresses:
        if d.depth_m is None:
            continue
        dm = exact(d.depth_m)
        if dm > DEPTH_POTHOLE_HIGH_M:
            band = "high_depth_gt_50mm"
        elif dm >= DEPTH_POTHOLE_MOD_M:
            band = "moderate_depth_25_to_50mm"
        else:
            band = "low_depth_lt_25mm"
        notes.append({
            "distress_id": d.distress_id,
            "depth_m": float(dm),
            "depth_measurement_id": d.depth_measurement_id,
            "advisory_band": band,
        })
    return notes


def evaluate_method_a(
    road: Road,
    distresses: tuple[Distress, ...],
    station_m: float,
    *,
    scenario_id: str | None = None,
    road_width_measured: bool = True,
    hold_on_geometry_error: bool = True,
) -> dict:
    """Step 0 metric gate + Step 1A geometric initial grade with 2D (c', W') error box."""
    hold_reasons: list[str] = []
    warnings: list[str] = []

    try:
        require_metric(road, distresses, scenario_id=scenario_id)
    except ValueError as exc:
        return {
            "grade": "HOLD",
            "grade_interval": None,
            "nominal_grade": None,
            "hold_reasons": [f"metric_contract_rejected:{exc}"],
            "warnings": [],
        }

    if exact(station_m) < 0 or exact(station_m) > exact(road.length):
        return {
            "grade": "HOLD",
            "grade_interval": None,
            "nominal_grade": None,
            "hold_reasons": ["station_outside_road"],
            "warnings": [],
        }

    records = (road, *distresses)
    if any(rec.scale.grade not in ALLOWED_GRADES for rec in records):
        hold_reasons.append("nonmetric_grade_C")

    if road.scale.error_bound_m is None:
        hold_reasons.append("road_error_bound_missing")
    if any(d.scale.error_bound_m is None for d in distresses):
        hold_reasons.append("distress_error_bound_missing")

    eps_road = None if road.scale.error_bound_m is None else exact(road.scale.error_bound_m)
    eps_d = max((exact(d.scale.error_bound_m) for d in distresses if d.scale.error_bound_m is not None), default=Fraction(0, 1))
    eps_max = None if eps_road is None else max(eps_road, eps_d)

    if eps_max is None or eps_max > ERROR_BOUND_MAX_M:
        hold_reasons.append("calibration_error_bound_exceeds_0.10m")

    if hold_reasons:
        return {
            "grade": "HOLD",
            "grade_interval": None,
            "nominal_grade": None,
            "error_bound_max_m": _to_float(eps_max),
            "hold_reasons": sorted(set(hold_reasons)),
            "warnings": [],
        }

    assert eps_road is not None and eps_max is not None
    if all(rec.scale.grade == Grade.A for rec in records) and eps_max > ERROR_BOUND_TARGET_A_M:
        warnings.append("grade_A_error_bound_exceeds_recommended_0.05m")

    section = cross_section(
        road, distresses, station_m,
        scenario_id=scenario_id,
        buffer_m=float(BUFFER_M),
        body_width_m=float(BODY_WIDTH_M),
    )
    w_exact, c_exact, rho_exact = _exact_max_clear_from_section(section)
    delta_w = eps_road if road_width_measured else Fraction(0, 1)
    w_lo = w_exact - delta_w
    w_hi = w_exact + delta_w

    if w_lo <= 0:
        return {
            "grade": "HOLD",
            "grade_interval": None,
            "nominal_grade": None,
            "road_width_m": float(w_exact),
            "road_width_error_m": float(delta_w),
            "hold_reasons": ["road_width_minus_error_nonpositive"],
            "warnings": sorted(set(warnings)),
        }

    has_occ = len(section.occupied_m) > 0 and c_exact < w_exact
    g_nom = method_a_point_grade(c_exact, w_exact, has_occ)

    if not has_occ:
        delta_c = Fraction(0, 1)
        endpoint_basis = ["no_occupancy"]
        c_lo = c_exact
        c_hi = c_exact
        g_min = 1
        g_max = 1
    else:
        c_lo, c_hi, endpoint_basis = _max_clear_bounds(section.free_m, w_exact, delta_w, eps_d)
        # A single diagnostic radius still bounds both sides; use the actual,
        # potentially asymmetric c_interval_m for the grade corners below.
        delta_c = max(c_exact - c_lo, c_hi - c_exact)
        # Worst corner: minimum clear width c_lo, maximum road width w_hi
        g_max = method_a_point_grade(c_lo, w_hi, has_occupancy=True)
        # Best corner: maximum clear width c_hi, minimum road width w_lo
        if c_hi >= w_lo:
            g_min = 1
        else:
            g_min = method_a_point_grade(c_hi, w_lo, has_occupancy=True)

    assert g_min <= g_nom <= g_max
    if g_min < g_max:
        warnings.append("geometry_error_straddles_grade")
        if hold_on_geometry_error:
            final_grade = "HOLD"
            hold_reasons.append("geometry_error_straddles_grade")
        else:
            final_grade = LEVEL_TO_LABEL[g_nom]
    else:
        final_grade = LEVEL_TO_LABEL[g_nom]

    return {
        "grade": final_grade,
        "grade_interval": (LEVEL_TO_LABEL[g_min], LEVEL_TO_LABEL[g_max]),
        "grade_interval_numeric": (g_min, g_max),
        "nominal_grade": LEVEL_TO_LABEL[g_nom],
        "station_m": float(exact(station_m)),
        "road_width_m": float(w_exact),
        "road_width_measured": road_width_measured,
        "road_width_error_m": float(delta_w),
        "distress_error_bound_m": float(eps_d),
        "error_bound_max_m": float(eps_max),
        "max_clear_m": float(c_exact),
        "loss_ratio": float(rho_exact),
        "loss_ratio_exact": _fmt_frac(rho_exact),
        "buffered_max_clear_m": section.buffered_max_clear_m,
        "centers_m": section.centers_m,
        "error_box_2d": {
            "delta_w_m": float(delta_w),
            "delta_c_m": float(delta_c),
            "endpoint_basis": endpoint_basis,
            "w_interval_m": [float(w_lo), float(w_hi)],
            "c_interval_m": [float(c_lo), float(c_hi)],
            "worst_corner_grade": LEVEL_TO_LABEL[g_max],
            "best_corner_grade": LEVEL_TO_LABEL[g_min],
        },
        "hold_reasons": sorted(set(hold_reasons)),
        "warnings": sorted(set(warnings)),
        "depth_advisory": _depth_advisory(distresses),
    }


# =============================================================================
# 5. Step 2: Adjacent Motor-Vehicle Exposure Interval [E_min, E_max]
# =============================================================================

def percentile_85_exact(speeds_kmh: Sequence[float | int | Fraction]) -> Fraction:
    """Exact rational 85th percentile using Hyndman-Fan Type 7 linear interpolation."""
    if not speeds_kmh:
        raise ValueError("empty speed sample")
    ordered = sorted(_exact_finite(v, f"speed[{i}]") for i, v in enumerate(speeds_kmh))
    if ordered[0] < 0:
        raise ValueError("negative speed")
    m = len(ordered)
    if m == 1:
        return ordered[0]
    h = Fraction(17, 20) * (m - 1)
    idx = int(h)
    frac = h - idx
    if idx >= m - 1:
        return ordered[-1]
    return ordered[idx] + frac * (ordered[idx + 1] - ordered[idx])


def speed_level(v85_kmh: Fraction) -> int:
    if v85_kmh <= TH_V_E2_KMH:
        return 1
    if v85_kmh <= TH_V_E3_KMH:
        return 2
    return 3


def volume_level(q_lane_vph: Fraction) -> int:
    if q_lane_vph <= TH_Q_E2_VPH:
        return 1
    if q_lane_vph <= TH_Q_E3_VPH:
        return 2
    return 3


def _validate_exposure_inputs(exp: ExposureInput) -> None:
    if exp.separation not in ("hard_physical", "non_physical_or_crossable", "unknown"):
        raise ValueError(f"invalid separation: {exp.separation}")
    if exp.speed_samples_kmh is not None:
        for idx, v in enumerate(exp.speed_samples_kmh):
            if _exact_finite(v, f"speed_samples_kmh[{idx}]") < 0:
                raise ValueError(f"negative speed in speed_samples_kmh[{idx}]: {v}")
    if exp.v85_kmh is not None:
        if _exact_finite(exp.v85_kmh, "v85_kmh") < 0:
            raise ValueError(f"negative v85_kmh: {exp.v85_kmh}")
    if exp.speed_sample_count is not None:
        if isinstance(exp.speed_sample_count, bool) or not isinstance(exp.speed_sample_count, int) or exp.speed_sample_count < 0:
            raise ValueError(f"invalid speed_sample_count: {exp.speed_sample_count}")
    if exp.vehicle_count is not None:
        if isinstance(exp.vehicle_count, bool) or not isinstance(exp.vehicle_count, int) or exp.vehicle_count < 0:
            raise ValueError(f"invalid vehicle_count: {exp.vehicle_count}")
    if exp.duration_s is not None:
        if _exact_finite(exp.duration_s, "duration_s") <= 0:
            raise ValueError(f"duration_s must be positive: {exp.duration_s}")
    if exp.q_lane_vph is not None:
        if _exact_finite(exp.q_lane_vph, "q_lane_vph") < 0:
            raise ValueError(f"negative q_lane_vph: {exp.q_lane_vph}")


def evaluate_exposure_interval(exp: ExposureInput) -> dict:
    """Compute exact tight interval [E_min, E_max] and reachable set e_values."""
    _validate_exposure_inputs(exp)
    reasons: list[str] = []

    if exp.separation == "hard_physical":
        return {
            "separation": exp.separation,
            "e_min": 1,
            "e_max": 1,
            "e_values": [1],
            "e_v_interval": None,
            "e_q_interval": None,
            "v85_kmh": None,
            "speed_sample_count": 0,
            "q_lane_vph": None,
            "duration_s": None,
            "missing_reasons": [],
        }

    v85_exact: Fraction | None = None
    m_count = 0
    if exp.speed_samples_kmh is not None:
        m_count = len(exp.speed_samples_kmh)
        if m_count >= M_MIN:
            v85_exact = percentile_85_exact(exp.speed_samples_kmh)
    elif exp.v85_kmh is not None and exp.speed_sample_count is not None:
        m_count = exp.speed_sample_count
        if m_count >= M_MIN:
            v85_exact = _exact_finite(exp.v85_kmh, "v85_kmh")

    if v85_exact is not None:
        ev = speed_level(v85_exact)
        ev_min, ev_max = ev, ev
    else:
        ev_min, ev_max = 1, 3
        reasons.append("exposure_speed_missing_or_insufficient")

    q_exact: Fraction | None = None
    dur_exact = None if exp.duration_s is None else _exact_finite(exp.duration_s, "duration_s")
    if exp.vehicle_count is not None and dur_exact is not None:
        if dur_exact >= T_MIN_S:
            q_exact = Fraction(3600 * exp.vehicle_count, 1) / dur_exact
    elif exp.q_lane_vph is not None and dur_exact is not None:
        if dur_exact >= T_MIN_S:
            q_exact = _exact_finite(exp.q_lane_vph, "q_lane_vph")

    if q_exact is not None:
        eq = volume_level(q_exact)
        eq_min, eq_max = eq, eq
    else:
        eq_min, eq_max = 1, 3
        reasons.append("exposure_volume_missing_or_insufficient")

    if exp.separation == "non_physical_or_crossable":
        e_min = max(ev_min, eq_min)
        e_max = max(ev_max, eq_max)
        e_values = list(range(e_min, e_max + 1))
    else:  # unknown separation
        reasons.insert(0, "exposure_separation_unknown")
        non_phys_lo = max(ev_min, eq_min)
        non_phys_hi = max(ev_max, eq_max)
        e_values = sorted({1} | set(range(non_phys_lo, non_phys_hi + 1)))
        e_min = e_values[0]
        e_max = e_values[-1]

    return {
        "separation": exp.separation,
        "e_min": e_min,
        "e_max": e_max,
        "e_values": e_values,
        "e_v_interval": [ev_min, ev_max],
        "e_q_interval": [eq_min, eq_max],
        "v85_kmh": _to_float(v85_exact),
        "v85_exact": _fmt_frac(v85_exact),
        "speed_sample_count": m_count,
        "q_lane_vph": _to_float(q_exact),
        "q_lane_exact": _fmt_frac(q_exact),
        "duration_s": _to_float(dur_exact),
        "missing_reasons": reasons,
    }


# =============================================================================
# 6. Step 1B + Step 2: Row Reconciliation & Monotone Method B (Revisions 2 & 3)
# =============================================================================

def _compute_relative_slowdown(row: V0Observation) -> tuple[Fraction | None, str]:
    """Compute exact relative slowdown from speed fields (or tag why unavailable)."""
    if row.upstream is None or row.min_speed_mps is None:
        return None, "missing"
    base = row.upstream
    if isinstance(base, Frames):
        speed = median([exact(v) for v in base.speeds_mps])
    else:
        speed = exact(base.distance_m) / exact(base.elapsed_s)
    if speed == 0:
        return None, "zero_baseline"
    return (speed - exact(row.min_speed_mps)) / speed, base.method


def validate_site_observations(
    observations: Sequence[V0Observation],
    boundary: CrossingBoundary,
) -> None:
    """Enforce per-site unique ``rider_pass_id``, single source, and boundary consistency."""
    seen_riders: set[str] = set()
    source: str | None = None
    for idx, row in enumerate(observations, 1):
        if source is not None and source != row.source:
            raise ValueError("cannot combine manual and synthetic observations")
        source = row.source
        if row.rider_pass_id in seen_riders:
            raise ValueError(f"duplicate rider_pass_id at same site: {row.rider_pass_id}")
        seen_riders.add(row.rider_pass_id)
        if not boundary.has_crossable_boundary and row.crossing != "not_applicable":
            raise ValueError(
                f"row {idx} ({row.rider_pass_id}): site has no crossable boundary, "
                f"crossing must be 'not_applicable', got '{row.crossing}'"
            )
        if boundary.has_crossable_boundary and row.crossing == "not_applicable":
            raise ValueError(
                f"row {idx} ({row.rider_pass_id}): site has a crossable boundary, "
                "crossing cannot be 'not_applicable'"
            )


def aggregate_v0_observations(
    observations: Sequence[V0Observation],
    boundary: CrossingBoundary,
) -> dict:
    """Aggregate V0 observations with row-level ``stop_push``/``slowdown`` reconciliation."""
    validate_site_observations(observations, boundary)

    cohort = Counter(included=0, excluded_nonfree=0, unknown_free_flow=0)
    speed_counts = Counter(
        frames=0, gates=0, zero_baseline=0, missing_or_unknown=0,
        coded_full_reduction=0, stops=0, pushes=0,
    )
    consistency_counts = Counter(
        reconciled_no_slowdown_excludes_stop_push=0,
        unknown_response_with_observed_slowdown=0,
        both_stop_push_and_slowdown_unknown=0,
        distress_with_consistent_speed=0,
    )
    events: dict[str, Counter] = {key: Counter() for key in BEHAVIOR_KEYS}
    source: str | None = None

    for row in observations:
        source = row.source
        if row.upstream_free != "yes":
            cohort["excluded_nonfree" if row.upstream_free == "no" else "unknown_free_flow"] += 1
            continue
        cohort["included"] += 1

        # Lateral offset
        lateral: bool | None = None if row.offset_m is None else (abs(exact(row.offset_m)) >= INDIV_OFFSET_M)
        events["offset"][lateral] += 1

        # Four-valued crossing
        cross_map = {"yes": True, "no": False, "unknown": None, "not_applicable": "na"}
        events["crossing"][cross_map[row.crossing]] += 1

        # Reconciled stop_push and slowdown (Revision 3)
        reduction, speed_tag = _compute_relative_slowdown(row)
        if row.response.startswith("distress_"):
            if reduction is not None and reduction < INDIV_SLOWDOWN:
                raise ValueError(
                    f"contradictory observation {row.rider_pass_id}: response='{row.response}' "
                    f"cannot coexist with observed slowdown {float(reduction):.4f} < 0.15"
                )
            speed_counts["coded_full_reduction"] += 1
            speed_counts["stops"] += int(row.response != "distress_push")
            speed_counts["pushes"] += int(row.response != "distress_stop")
            if reduction is not None:
                consistency_counts["distress_with_consistent_speed"] += 1
            sp_val: bool | None = True
            slow_val: bool | None = True
        elif row.response == "riding":
            sp_val = False
            if reduction is None:
                slow_val = None
                speed_counts["zero_baseline" if speed_tag == "zero_baseline" else "missing_or_unknown"] += 1
            else:
                slow_val = reduction >= INDIV_SLOWDOWN
                speed_counts[speed_tag] += 1
        else:  # row.response == "unknown"
            if reduction is not None and reduction < INDIV_SLOWDOWN:
                # Confirmed NO slowdown -> cannot be a distress stop/push even in worst case!
                sp_val = False
                slow_val = False
                speed_counts[speed_tag] += 1
                consistency_counts["reconciled_no_slowdown_excludes_stop_push"] += 1
            elif reduction is not None and reduction >= INDIV_SLOWDOWN:
                # Observed slowdown >= 15%, unknown whether it was stop/push or riding braking
                sp_val = None
                slow_val = True
                speed_counts[speed_tag] += 1
                consistency_counts["unknown_response_with_observed_slowdown"] += 1
            else:
                sp_val = None
                slow_val = None
                speed_counts["zero_baseline" if speed_tag == "zero_baseline" else "missing_or_unknown"] += 1
                consistency_counts["both_stop_push_and_slowdown_unknown"] += 1

        events["stop_push"][sp_val] += 1
        events["slowdown"][slow_val] += 1

    n = cohort["included"]
    metrics_exact: dict[str, dict] = {}
    for k in BEHAVIOR_KEYS:
        ev = events[k]
        yes = ev[True]
        no = ev[False]
        unk = ev[None]
        na = ev["na"]
        denom = yes + no
        assert yes + no + unk + na == n

        if k == "crossing" and not boundary.has_crossable_boundary:
            rate = None
            lower = Fraction(0, 1) if n > 0 else None
            upper = Fraction(0, 1) if n > 0 else None
            missing_rate = Fraction(0, 1) if n > 0 else None
            missing_warning = False if n > 0 else None
            reported_fraction = "N/A (no crossable boundary)"
            zero_ub = None
        else:
            rate = Fraction(yes, denom) if denom > 0 else None
            lower = Fraction(yes, n) if n > 0 else None
            upper = Fraction(yes + unk, n) if n > 0 else None
            missing_rate = Fraction(unk, n) if n > 0 else None
            missing_warning = (unk > n * MISSING_WARN) if n > 0 else None
            reported_fraction = f"{yes}/{denom}"
            zero_ub = zero_event_upper_bound_95(denom) if (yes == 0 and denom > 0) else None

        metrics_exact[k] = {
            "yes": yes,
            "no": no,
            "unknown": unk,
            "not_applicable": na,
            "denominator": denom,
            "included": n,
            "reported_fraction": reported_fraction,
            "rate": rate,
            "lower": lower,
            "upper": upper,
            "missing_rate": missing_rate,
            "missing_warning": missing_warning,
            "zero_event_95_upper_bound": zero_ub,
        }

    # Verify structural coupling invariant (I_sp <= I_slow per row)
    if n > 0:
        assert metrics_exact["stop_push"]["yes"] <= metrics_exact["slowdown"]["yes"]
        assert metrics_exact["stop_push"]["lower"] <= metrics_exact["slowdown"]["lower"]
        assert metrics_exact["stop_push"]["upper"] <= metrics_exact["slowdown"]["upper"]

    # Crossing threshold comparison (5% group criterion)
    cr = metrics_exact["crossing"]
    if not boundary.has_crossable_boundary:
        comparison: str | None = "not_applicable"
    elif n == 0:
        comparison = None
    else:
        limit = CROSSING_REDLINE * n
        if cr["yes"] >= limit:
            comparison = "at_or_above"
        elif cr["yes"] + cr["unknown"] < limit:
            comparison = "below"
        else:
            comparison = "uncertain"

    warnings: list[str] = []
    if speed_counts["zero_baseline"]:
        warnings.append("zero_baseline_slowdown_unknown")
    if cohort["unknown_free_flow"]:
        warnings.append("unknown_free_flow_not_included")
    if n == 0:
        warnings.append("no_included_observations")

    return {
        "source": source,
        "total": cohort.total(),
        "included": n,
        "cohort": dict(cohort),
        "speed_counts": dict(speed_counts),
        "consistency_counts": dict(consistency_counts),
        "crossing_threshold_comparison": comparison,
        "warnings": warnings,
        "metrics_exact": metrics_exact,
    }


def _serialize_metrics(metrics_exact: dict[str, dict]) -> dict[str, dict]:
    out = {}
    for k, m in metrics_exact.items():
        out[k] = {
            "yes": m["yes"],
            "no": m["no"],
            "unknown": m["unknown"],
            "not_applicable": m["not_applicable"],
            "denominator": m["denominator"],
            "included": m["included"],
            "reported_fraction": m["reported_fraction"],
            "rate": _to_float(m["rate"]),
            "rate_exact": _fmt_frac(m["rate"]),
            "lower": _to_float(m["lower"]),
            "lower_exact": _fmt_frac(m["lower"]),
            "upper": _to_float(m["upper"]),
            "upper_exact": _fmt_frac(m["upper"]),
            "missing_rate": _to_float(m["missing_rate"]),
            "missing_warning": m["missing_warning"],
            "zero_event_95_upper_bound": (
                None if m["zero_event_95_upper_bound"] is None
                else round(m["zero_event_95_upper_bound"], 6)
            ),
        }
    return out


def discretize_rates(
    r_cross: Fraction,
    r_sp: Fraction,
    r_off: Fraction,
    r_slow: Fraction,
) -> tuple[int, int, int, int]:
    """Map exact rational rates in [0, 1] to monotone sublevels (c, p, o, s) in {0, 1, 2}^4."""
    for name, val in (("cross", r_cross), ("sp", r_sp), ("off", r_off), ("slow", r_slow)):
        if val < 0 or val > 1:
            raise ValueError(f"rate {name}={val} out of [0, 1]")
    c = 0 if r_cross == TH_CROSS_D2 else (1 if r_cross < TH_CROSS_D3 else 2)
    p = 0 if r_sp < TH_SP_D2 else (1 if r_sp < TH_SP_D3 else 2)
    o = 0 if r_off < TH_OFF_D2 else (1 if r_off < TH_OFF_D3 else 2)
    s = 0 if r_slow < TH_SLOW_D2 else (1 if r_slow < TH_SLOW_D3 else 2)
    return c, p, o, s


def base_disturbance_level(c: int, p: int, o: int, s: int) -> int:
    return 1 + max(c, p, o, s)


def phi_discrete(c: int, p: int, o: int, s: int, e: int) -> int:
    """Negation-free monotone operator Phi = 1 + M + H in {1(LOW), 2(MEDIUM), 3(HIGH)}."""
    if c not in (0, 1, 2) or p not in (0, 1, 2) or o not in (0, 1, 2) or s not in (0, 1, 2):
        raise ValueError("sublevels must be in {0, 1, 2}")
    if e not in (1, 2, 3):
        raise ValueError("exposure e must be in {1, 2, 3}")
    m_flag = 1 if max(c, p, o, s) >= 1 else 0
    h_flag = 1 if (
        (p >= 2)
        or (c >= 2)
        or (c >= 1 and e >= 3)
        or (max(o, s) >= 2 and e >= 2)
    ) else 0
    return 1 + m_flag + h_flag


def _essential_straddle_dims(
    lo_behav: tuple[int, int, int, int],
    hi_behav: tuple[int, int, int, int],
    e_values: Sequence[int],
) -> set[int]:
    essential: set[int] = set()
    domains: list[tuple[int, ...]] = [
        tuple(range(lo_behav[m], hi_behav[m] + 1)) for m in range(4)
    ] + [tuple(e_values)]
    for j in range(5):
        dom_j = domains[j]
        if len(dom_j) <= 1:
            continue
        other_domains = [domains[m] for m in range(5) if m != j]
        for combo in itertools.product(*other_domains):
            vec_lo = list(combo)
            vec_lo.insert(j, dom_j[0])
            vec_hi = list(combo)
            vec_hi.insert(j, dom_j[-1])
            if phi_discrete(*vec_lo) < phi_discrete(*vec_hi):
                essential.add(j)
                break
    return essential


def _evaluate_method_b_with_exposure(
    observations: Sequence[V0Observation],
    boundary: CrossingBoundary,
    exposure_result: dict,
    *,
    n_min: int = N_MIN,
) -> tuple[dict, dict[str, dict]]:
    """Evaluate Method B using a pre-computed exposure interval (for shared exposure)."""
    agg = aggregate_v0_observations(observations, boundary)
    n = agg["included"]
    m_ex = agg["metrics_exact"]
    hold_reasons: list[str] = []
    warnings = list(agg["warnings"])

    if not boundary.has_crossable_boundary and exposure_result["separation"] == "non_physical_or_crossable":
        warnings.append("no_crossable_boundary_with_non_physical_separation_note")

    for k in BEHAVIOR_KEYS:
        if m_ex[k]["missing_warning"]:
            warnings.append(f"missing_rate_exceeds_10pct_{k}")
        if m_ex[k]["yes"] == 0 and m_ex[k]["denominator"] > 0 and m_ex[k]["zero_event_95_upper_bound"] is not None:
            if m_ex[k]["zero_event_95_upper_bound"] > float(CROSSING_REDLINE) and k == "crossing":
                warnings.append("zero_crossing_95pct_upper_bound_exceeds_5pct")

    active_keys = (
        ("stop_push", "offset", "slowdown")
        if not boundary.has_crossable_boundary
        else BEHAVIOR_KEYS
    )

    if len(observations) == 0:
        hold_reasons.append("no_observations")
    elif n == 0:
        hold_reasons.append("no_included_observations")
    else:
        if n < n_min:
            hold_reasons.append(f"insufficient_sample_size_lt_{n_min}")
        zero_denoms = [k for k in active_keys if m_ex[k]["denominator"] == 0]
        if len(zero_denoms) == len(active_keys):
            hold_reasons.append("all_undeterminable")
        else:
            for k in zero_denoms:
                hold_reasons.append(f"insufficient_evidence_{k}")

    base_payload = {
        "crossing_boundary": boundary.model_dump(),
        "total": agg["total"],
        "included": n,
        "cohort": agg["cohort"],
        "speed_counts": agg["speed_counts"],
        "consistency_counts": agg["consistency_counts"],
        "crossing_threshold_comparison": agg["crossing_threshold_comparison"],
        "exposure": exposure_result,
        "metrics": _serialize_metrics(m_ex),
        "pilot_gate_note": (
            f"N_min={n_min} is a V0 pilot gate only, NOT a statistical reliability guarantee."
        ),
    }

    if hold_reasons:
        return (
            {
                **base_payload,
                "grade": "HOLD",
                "grade_interval": None,
                "grade_interval_numeric": None,
                "base_disturbance_interval": None,
                "hold_reasons": sorted(set(hold_reasons)),
                "warnings": sorted(set(warnings)),
            },
            m_ex,
        )

    L = tuple(m_ex[k]["lower"] for k in BEHAVIOR_KEYS)
    U = tuple(m_ex[k]["upper"] for k in BEHAVIOR_KEYS)
    c_lo, p_lo, o_lo, s_lo = discretize_rates(*L)
    c_hi, p_hi, o_hi, s_hi = discretize_rates(*U)
    d_min = base_disturbance_level(c_lo, p_lo, o_lo, s_lo)
    d_max = base_disturbance_level(c_hi, p_hi, o_hi, s_hi)

    g_min = phi_discrete(c_lo, p_lo, o_lo, s_lo, exposure_result["e_min"])
    g_max = phi_discrete(c_hi, p_hi, o_hi, s_hi, exposure_result["e_max"])
    assert g_min <= g_max

    if g_min == g_max:
        final_grade = LEVEL_TO_LABEL[g_min]
    else:
        final_grade = "HOLD"
        hold_reasons.append(
            f"uncertainty_box_straddles_{LEVEL_TO_LABEL[g_min]}_to_{LEVEL_TO_LABEL[g_max]}"
        )
        essential = _essential_straddle_dims(
            (c_lo, p_lo, o_lo, s_lo),
            (c_hi, p_hi, o_hi, s_hi),
            exposure_result["e_values"],
        )
        assert essential
        for idx, k in enumerate(BEHAVIOR_KEYS):
            if idx in essential:
                hold_reasons.append(f"rate_sensitivity_straddles_{k}")
        if 4 in essential:
            hold_reasons.extend(exposure_result["missing_reasons"])

    return (
        {
            **base_payload,
            "grade": final_grade,
            "grade_interval": (LEVEL_TO_LABEL[g_min], LEVEL_TO_LABEL[g_max]),
            "grade_interval_numeric": (g_min, g_max),
            "base_disturbance_interval": (DISTURBANCE_LABEL[d_min], DISTURBANCE_LABEL[d_max]),
            "hold_reasons": sorted(set(hold_reasons)),
            "warnings": sorted(set(warnings)),
        },
        m_ex,
    )


def evaluate_method_b(
    observations: Sequence[V0Observation],
    boundary: CrossingBoundary,
    exposure: ExposureInput,
    *,
    n_min: int = N_MIN,
) -> dict:
    """Public standalone Method B entry point."""
    exp_res = evaluate_exposure_interval(exposure)
    payload, _ = _evaluate_method_b_with_exposure(observations, boundary, exp_res, n_min=n_min)
    return payload


# =============================================================================
# 7. Pre-Registered Incremental Fusion Rules: M1 (A+E) vs M2 (A+E+B) (Revs 1 & 5)
# =============================================================================

def psi_geom_exposure(a_level: int, e_level: int) -> int:
    """Scheme M1: Geometry + Traffic Exposure baseline in {1(LOW), 2(MEDIUM), 3(HIGH)}.

    Zero new numeric thresholds; strictly monotone non-decreasing in (a_level, e_level).
    """
    if a_level not in (1, 2, 3) or e_level not in (1, 2, 3):
        raise ValueError("levels must be in {1, 2, 3}")
    if a_level == 1:
        return 1
    if (a_level == 3 and e_level >= 2) or (a_level == 2 and e_level == 3):
        return 3
    return 2


def psi_fused(m1_level: int, b_level: int) -> int:
    """Scheme M2: Geometry + Same Exposure + Behavior fusion = max(g_b, m1 - 1).

    Upward risk from observed behavior takes full precedence; downward
    adjustment from M1 is capped at 1 tier to retain preventive maintenance.
    """
    if m1_level not in (1, 2, 3) or b_level not in (1, 2, 3):
        raise ValueError("levels must be in {1, 2, 3}")
    return max(b_level, m1_level - 1)


def _evaluate_m1_and_m2(
    method_a: dict,
    method_b: dict,
    shared_exposure: dict,
) -> dict:
    """Evaluate M1 (A+E) and M2 (A+E+B) strictly sharing ``shared_exposure``."""
    a_interval = method_a.get("grade_interval_numeric")
    b_interval = method_b.get("grade_interval_numeric")
    e_min = shared_exposure["e_min"]
    e_max = shared_exposure["e_max"]

    # M1: Geometry + shared exposure
    if a_interval is None:
        m1 = {
            "grade": "HOLD",
            "grade_interval": None,
            "grade_interval_numeric": None,
            "hold_reasons": ["method_a_gate_failed"],
        }
    else:
        a_min, a_max = a_interval
        m1_min = psi_geom_exposure(a_min, e_min)
        m1_max = psi_geom_exposure(a_max, e_max)
        assert m1_min <= m1_max
        m1_holds = []
        if m1_min < m1_max:
            m1_holds.append(f"m1_uncertainty_straddles_{LEVEL_TO_LABEL[m1_min]}_to_{LEVEL_TO_LABEL[m1_max]}")
            if a_min < a_max:
                m1_holds.append("geometry_error_straddles_grade")
            if e_min < e_max:
                m1_holds.extend(shared_exposure["missing_reasons"])
        m1 = {
            "grade": LEVEL_TO_LABEL[m1_min] if m1_min == m1_max else "HOLD",
            "grade_interval": (LEVEL_TO_LABEL[m1_min], LEVEL_TO_LABEL[m1_max]),
            "grade_interval_numeric": (m1_min, m1_max),
            "hold_reasons": sorted(set(m1_holds)),
        }

    # M2: Geometry + SAME exposure + cycling behavior (never silently falls back to A/M1!)
    if a_interval is None or b_interval is None:
        reasons = []
        if a_interval is None:
            reasons.append("method_a_gate_failed")
        if b_interval is None:
            reasons.append("method_b_gate_failed")
        m2 = {
            "grade": "HOLD",
            "grade_interval": None,
            "grade_interval_numeric": None,
            "hold_reasons": reasons,
        }
    else:
        a_min, a_max = a_interval
        b_min, b_max = b_interval
        # Monotone box corners evaluated at shared e_min and shared e_max
        m2_min = psi_fused(psi_geom_exposure(a_min, e_min), b_min)
        m2_max = psi_fused(psi_geom_exposure(a_max, e_max), b_max)
        assert m2_min <= m2_max
        m2_holds = []
        if m2_min < m2_max:
            m2_holds.append(f"m2_uncertainty_straddles_{LEVEL_TO_LABEL[m2_min]}_to_{LEVEL_TO_LABEL[m2_max]}")
            if a_min < a_max:
                m2_holds.append("geometry_error_straddles_grade")
            if b_min < b_max:
                m2_holds.append("method_b_uncertainty_straddles_grade")
            if e_min < e_max:
                m2_holds.extend(shared_exposure["missing_reasons"])
        m2 = {
            "grade": LEVEL_TO_LABEL[m2_min] if m2_min == m2_max else "HOLD",
            "grade_interval": (LEVEL_TO_LABEL[m2_min], LEVEL_TO_LABEL[m2_max]),
            "grade_interval_numeric": (m2_min, m2_max),
            "hold_reasons": sorted(set(m2_holds)),
        }

    # Marginal effect of adding cycling behavior under identical exposure
    if m1["grade"] != "HOLD" and m2["grade"] != "HOLD":
        d = m2["grade_interval_numeric"][0] - m1["grade_interval_numeric"][0]
        direction = "upgraded" if d > 0 else ("downgraded" if d < 0 else "unchanged")
        marginal = {"status": direction, "delta_tiers": d, "from": m1["grade"], "to": m2["grade"]}
    else:
        marginal = {"status": "hold", "delta_tiers": None, "from": m1["grade"], "to": m2["grade"]}

    return {
        "shared_exposure": shared_exposure,
        "exposure_identical_guaranteed": True,
        "m1_geometry_plus_exposure": m1,
        "m2_geometry_exposure_behavior_fused": m2,
        "behavior_marginal_effect": marginal,
    }


def evaluate_controlled_comparison(
    road: Road,
    distresses: tuple[Distress, ...],
    station_m: float,
    observations: Sequence[V0Observation],
    crossing_boundary: CrossingBoundary,
    exposure: ExposureInput,
    *,
    scenario_id: str | None = None,
    road_width_measured: bool = True,
    hold_on_geometry_error: bool = True,
    n_min: int = N_MIN,
) -> dict:
    """Evaluate primary parallel A/B view and identical-exposure M1 vs M2 ablation."""
    shared_exposure = evaluate_exposure_interval(exposure)
    method_a = evaluate_method_a(
        road, distresses, station_m,
        scenario_id=scenario_id,
        road_width_measured=road_width_measured,
        hold_on_geometry_error=hold_on_geometry_error,
    )
    method_b, _ = _evaluate_method_b_with_exposure(
        observations, crossing_boundary, shared_exposure, n_min=n_min,
    )
    ablation = _evaluate_m1_and_m2(method_a, method_b, shared_exposure)
    return {
        "schema_version": SCHEMA_VERSION,
        "primary_parallel_view": {
            "method_a": method_a,
            "method_b": method_b,
        },
        "controlled_ablation_view": ablation,
        "limitations": list(V0_LIMITATIONS),
    }


# =============================================================================
# 8. Within-Tier Tie-Break Ranking (Aligned with repair_priority.py)
# =============================================================================

def weighted_behavior_score(
    metrics_exact: dict[str, dict],
    has_crossable_boundary: bool,
    weights: dict[str, Fraction] | None = None,
) -> tuple[Fraction, Fraction, Fraction]:
    """Exact rational (score, score_lower, score_upper) over crossing/offset/slowdown."""
    w_raw = dict(DEFAULT_TIEBREAK_WEIGHTS if weights is None else weights)
    keys = ("crossing", "offset", "slowdown")
    total_w = sum(w_raw[k] for k in keys)
    if total_w <= 0 or any(w_raw[k] < 0 for k in keys):
        raise ValueError("invalid tie-break weights")
    w_norm = {k: w_raw[k] / total_w for k in keys}

    def _vals(k: str) -> tuple[Fraction, Fraction, Fraction]:
        if k == "crossing" and not has_crossable_boundary:
            z = Fraction(0, 1)
            return z, z, z
        m = metrics_exact[k]
        return m["rate"], m["lower"], m["upper"]

    score = Fraction(0, 1)
    score_lo = Fraction(0, 1)
    score_hi = Fraction(0, 1)
    for k in keys:
        if w_raw[k] == 0:
            continue
        r, lo, hi = _vals(k)
        score += w_norm[k] * r
        score_lo += w_norm[k] * lo
        score_hi += w_norm[k] * hi
    return score, score_lo, score_hi


# =============================================================================
# 9. Batch Evaluation & Safe Local CLI
# =============================================================================

def evaluate_batch(request: BatchV0Input, *, allow_inferred: bool = False) -> dict:
    if request.source == "inferred" and not allow_inferred:
        raise ValueError("inferred batch requires allow_inferred=True")
    results = []
    for cand in sorted(request.candidates, key=lambda c: c.candidate_id):
        _check_synthetic_candidate(cand, allow_inferred=allow_inferred)
        res = evaluate_controlled_comparison(
            cand.road,
            cand.distresses,
            cand.station_m,
            cand.observations,
            cand.crossing_boundary,
            cand.exposure.to_dataclass(),
            scenario_id=cand.scenario_id,
            road_width_measured=cand.road_width_measured,
            hold_on_geometry_error=True,
            n_min=N_MIN,
        )
        results.append({
            "candidate_id": cand.candidate_id,
            "source": cand.source,
            "scenario_id": cand.scenario_id,
            **res,
        })
    return {
        "schema_version": request.schema_version,
        "source": request.source,
        "experimental": True,
        "notice": "V0 pilot frozen synthetic verification only; not research evidence",
        "candidates": results,
        "limitations": list(V0_LIMITATIONS),
    }


def _read_json(path: str):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, encoding="utf-8-sig") as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("expected a regular local file")
        return json.load(stream, object_pairs_hook=unique)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("input", help="UTF-8 JSON synthetic V0 grading batch")
    args = parser.parse_args()
    try:
        request = BatchV0Input.model_validate(_read_json(args.input))
        output = evaluate_batch(request)
    except (OSError, UnicodeError):
        parser.error("cannot read local UTF-8 input")
    except (json.JSONDecodeError, RecursionError):
        parser.error("expected valid UTF-8 JSON")
    except ValidationError as exc:
        issue = exc.errors(include_input=False)[0]
        path = ".".join(map(str, issue["loc"])) or "request"
        parser.error(f"invalid input: {path} ({issue['type']})")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(output, allow_nan=False, sort_keys=True, ensure_ascii=False))


if __name__ == "__main__":
    main()
