"""Offline synthetic-only repair-priority prototype. No media, real data, or LLM."""
import argparse
from fractions import Fraction
import json
import os
import stat
from typing import Literal

from pydantic import Field, ValidationError, model_validator

from contracts import Contract, Distress, Nonnegative, Ref, Road, Source, require_metric
from cross_section import cross_section
from pilot_stats import DEMO, Observation, aggregate, unique

THRESHOLDS = dict(DEMO)
METRICS = ("crossing", "offset", "slowdown")
HOLD_LABEL = "暂不能排序"


class Weights(Contract):
    crossing: Nonnegative
    offset: Nonnegative
    slowdown: Nonnegative

    @model_validator(mode="after")
    def check_total(self):
        if self.crossing + self.offset + self.slowdown <= 0:
            raise ValueError("at least one weight must be positive")
        return self


class CandidateInput(Contract):
    candidate_id: Ref
    source: Literal["synthetic"]
    scenario_id: Ref
    road: Road
    distresses: tuple[Distress, ...]
    station_m: Nonnegative
    observations: tuple[Observation, ...]


class BatchInput(Contract):
    schema_version: Literal["0.1"]
    source: Literal["synthetic"]
    weights: Weights
    candidates: tuple[CandidateInput, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def check_ids(self):
        ids = [candidate.candidate_id for candidate in self.candidates]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate candidate_id")
        return self


def _literal(value):
    return None if value is None else float(value)


def _ratio(numerator, denominator):
    return None if denominator == 0 else Fraction(numerator, denominator)


def _weights_fraction(weights):
    raw = {key: Fraction(str(getattr(weights, key))) for key in METRICS}
    total = sum(raw.values())
    return raw, {key: raw[key] / total for key in METRICS}


def _check_synthetic(candidate):
    if candidate.road.source != Source.SYNTHETIC:
        raise ValueError("synthetic geometry required for road")
    if any(item.source != Source.SYNTHETIC for item in candidate.distresses):
        raise ValueError("synthetic geometry required for distresses")
    if any(observation.source != "synthetic" for observation in candidate.observations):
        raise ValueError("synthetic observations required")


def _metric_output(key, counts, included, raw_weight, normalized_weight):
    numerator = counts["yes"]
    no = counts["no"]
    unknown = counts["unknown"]
    denominator = counts["denominator"]
    rate = _ratio(numerator, denominator)
    lower = _ratio(numerator, included) if included else None
    upper = _ratio(numerator + unknown, included) if included else None
    contribution = None if rate is None else normalized_weight * rate
    contribution_lower = None if lower is None else normalized_weight * lower
    contribution_upper = None if upper is None else normalized_weight * upper
    output = {
        "numerator": numerator,
        "no": no,
        "unknown": unknown,
        "denominator": denominator,
        "included": included,
        "rate": _literal(rate),
        "missing_rate": _literal(None if not included else Fraction(unknown, included)),
        "lower": _literal(lower),
        "upper": _literal(upper),
        "missing_warning": counts["missing_warning"],
        "weight": float(raw_weight),
        "normalized_weight": float(normalized_weight),
        "score_contribution": _literal(contribution),
        "score_contribution_lower": _literal(contribution_lower),
        "score_contribution_upper": _literal(contribution_upper),
    }
    if key == "crossing":
        limit = Fraction(str(THRESHOLDS["crossing_rate"])) * included
        comparison = None
        if included:
            if numerator >= limit:
                comparison = "at_or_above"
            elif numerator + unknown < limit:
                comparison = "below"
            else:
                comparison = "uncertain"
        output.update(
            criterion=THRESHOLDS["crossing_rate"],
            criterion_scope="group_crossing_rate",
            threshold_comparison=comparison,
        )
    elif key == "offset":
        output.update(
            criterion_m=THRESHOLDS["offset_m"],
            criterion_scope="individual_absolute_offset_m",
        )
    else:
        output.update(
            criterion=THRESHOLDS["slowdown"],
            criterion_scope="individual_relative_slowdown",
        )
    return output, rate, lower, upper


def _evaluate_candidate(candidate, raw_weights, normalized_weights):
    _check_synthetic(candidate)
    require_metric(candidate.road, candidate.distresses, scenario_id=candidate.scenario_id)
    section = cross_section(
        candidate.road, candidate.distresses, candidate.station_m,
        scenario_id=candidate.scenario_id,
    )
    width_loss = {
        "station_m": section.s_m,
        "road_width_m": section.road.width,
        "max_clear_m": section.max_clear_m,
        "loss_m": section.road.width - section.max_clear_m,
        "loss_ratio": section.loss_ratio,
        "ranking_value": section.loss_ratio,
    }

    summary = aggregate(candidate.observations, THRESHOLDS)
    included = summary["cohort"]["included"]
    counts = {key: summary["metrics"][key] for key in METRICS}
    metric_outputs = {}
    exact_metrics = {}
    for key in METRICS:
        output, rate, lower, upper = _metric_output(
            key, counts[key], included, raw_weights[key], normalized_weights[key],
        )
        metric_outputs[key] = output
        exact_metrics[key] = (output["denominator"], rate, lower, upper)

    reasons = []
    zero_denominator = [key for key in METRICS if exact_metrics[key][0] == 0]
    if not candidate.observations:
        reasons.append("no_observations")
    elif included == 0:
        reasons.append("no_included_observations")
    elif len(zero_denominator) == len(METRICS):
        reasons.append("all_undeterminable")
    else:
        for key in zero_denominator:
            if raw_weights[key] > 0:
                reasons.append(f"insufficient_evidence_{key}")
    if summary["metrics"]["crossing"]["threshold_comparison"] == "uncertain":
        reasons.append("crossing_rate_sensitivity_straddles_5pct")

    weighted_keys = [key for key in METRICS if raw_weights[key] > 0]
    if any(exact_metrics[key][1] is None for key in weighted_keys):
        score = None
        score_lower = None
        score_upper = None
    else:
        score = sum(normalized_weights[key] * exact_metrics[key][1] for key in weighted_keys)
        score_lower = sum(normalized_weights[key] * exact_metrics[key][2] for key in weighted_keys)
        score_upper = sum(normalized_weights[key] * exact_metrics[key][3] for key in weighted_keys)

    behavior = {
        "total": summary["total"],
        "included": included,
        "cohort": dict(summary["cohort"]),
        "speed_counts": {**{name: 0 for name in (
            "frames", "gates", "zero_baseline", "missing_or_unknown",
            "coded_full_reduction", "stops", "pushes")}, **summary["speed_counts"]},
        "warnings": summary["warnings"],
        "metrics": metric_outputs,
        "score": _literal(score),
        "score_sensitivity": {
            "lower": _literal(score_lower),
            "upper": _literal(score_upper),
        },
        "rankable": not reasons,
        "hold_reasons": reasons,
    }
    public = {
        "candidate_id": candidate.candidate_id,
        "source": candidate.source,
        "scenario_id": candidate.scenario_id,
        "width_loss": width_loss,
        "behavior": behavior,
    }
    exact = {
        "candidate_id": candidate.candidate_id,
        "loss_ratio": section.loss_ratio,
        "score": score,
        "score_lower": score_lower,
        "score_upper": score_upper,
        "hold_reasons": reasons,
    }
    return public, exact


def _groups(entries, value_key):
    ordered = sorted(entries, key=lambda item: (-item[value_key], item["candidate_id"]))
    groups = []
    index = 0
    while index < len(ordered):
        current = ordered[index][value_key]
        ids = []
        while index < len(ordered) and ordered[index][value_key] == current:
            ids.append(ordered[index]["candidate_id"])
            index += 1
        ids.sort()
        groups.append({
            "rank": len(groups) + 1,
            "value": float(current),
            "tied": len(ids) > 1,
            "candidate_ids": ids,
        })
    return groups


def evaluate(request: BatchInput) -> dict:
    raw_weights, normalized_weights = _weights_fraction(request.weights)
    candidates = []
    exact = []
    for candidate in sorted(request.candidates, key=lambda item: item.candidate_id):
        public, internal = _evaluate_candidate(candidate, raw_weights, normalized_weights)
        candidates.append(public)
        exact.append(internal)

    width_groups = _groups(exact, "loss_ratio")
    width_ranking = {
        "status": "ranked",
        "metric": "loss_ratio",
        "direction": "descending",
        "groups": width_groups,
        "note": "ties are ordered by candidate_id only and imply no real superiority",
    }

    hold_reasons = []
    for item in exact:
        for reason in item["hold_reasons"]:
            hold_reasons.append(f"{item['candidate_id']}:{reason}")
    rankable = [item for item in exact if not item["hold_reasons"]]
    for first_index, first in enumerate(rankable):
        for second in rankable[first_index + 1:]:
            certain_tie = (
                first["score"] == second["score"]
                and first["score_lower"] == first["score"] == first["score_upper"]
                and second["score_lower"] == second["score"] == second["score_upper"]
            )
            if certain_tie:
                continue
            separated = (
                first["score_upper"] < second["score_lower"]
                or second["score_upper"] < first["score_lower"]
            )
            if not separated:
                pair = sorted((first["candidate_id"], second["candidate_id"]))
                hold_reasons.append(f"{pair[0]}/{pair[1]}:score_sensitivity_interval_overlap")
    hold_reasons = sorted(hold_reasons)

    if hold_reasons:
        behavior_ranking = {
            "status": "hold",
            "label": HOLD_LABEL,
            "metric": "weighted_behavior_score",
            "direction": "descending",
            "groups": [],
            "hold_reasons": hold_reasons,
            "note": "ties are ordered by candidate_id only and imply no real superiority",
        }
    else:
        behavior_groups = _groups(rankable, "score")
        behavior_ranking = {
            "status": "ranked",
            "label": "可排序",
            "metric": "weighted_behavior_score",
            "direction": "descending",
            "groups": behavior_groups,
            "hold_reasons": [],
            "note": "ties are ordered by candidate_id only and imply no real superiority",
        }

    return {
        "schema_version": request.schema_version,
        "source": request.source,
        "experimental": True,
        "notice": "synthetic experimental prototype only; not research evidence",
        "thresholds": THRESHOLDS,
        "weights": {
            **{key: float(raw_weights[key]) for key in METRICS},
            "normalized": {key: float(normalized_weights[key]) for key in METRICS},
        },
        "candidates": candidates,
        "rankings": {
            "width_loss": width_ranking,
            "behavior_risk": behavior_ranking,
        },
        "limitations": [
            "synthetic_fixture_only",
            "experimental_weights_not_research_conclusion",
            "net_width_loss_ranking_and_behavior_ranking_are_separate_controls",
            "sensitivity_bounds_are_unknown_extremes_not_confidence_intervals",
            "no_real_data_or_research_validation",
        ],
    }


def agent_read_only_view(report: dict) -> dict:
    """Unwired read-only projection for a future Agent; returns no raw input rows."""
    behavior = report["rankings"]["behavior_risk"]
    width = report["rankings"]["width_loss"]
    return {
        "source": report["source"],
        "experimental": report["experimental"],
        "width_loss_groups": width["groups"],
        "behavior_risk_status": behavior["status"],
        "behavior_risk_label": behavior["label"],
        "behavior_risk_groups": behavior["groups"],
        "behavior_hold_reasons": behavior["hold_reasons"],
        "candidate_status": [
            {
                "candidate_id": candidate["candidate_id"],
                "rankable": candidate["behavior"]["rankable"],
                "hold_reasons": candidate["behavior"]["hold_reasons"],
            }
            for candidate in report["candidates"]
        ],
    }


def _read_json(path):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, encoding="utf-8-sig") as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("expected a regular local file")
        return json.load(stream, object_pairs_hook=unique)


def _weight_overrides(parser, args, base):
    values = base.model_dump()
    changed = False
    for key in METRICS:
        value = getattr(args, f"weight_{key}")
        if value is not None:
            values[key] = value
            changed = True
    if not changed:
        return base
    try:
        return Weights.model_validate(values)
    except ValidationError:
        parser.error("invalid weights")
    return base


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("input", help="UTF-8 JSON synthetic candidates")
    for key in METRICS:
        parser.add_argument("--weight-" + key, type=float)
    args = parser.parse_args()
    try:
        request = BatchInput.model_validate(_read_json(args.input))
        weights = _weight_overrides(parser, args, request.weights)
        output = evaluate(request.model_copy(update={"weights": weights}))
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
