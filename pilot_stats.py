"""Aggregate anonymous, pre-coded observations locally. No media processing."""
import argparse
from collections import Counter
from fractions import Fraction
import json
import math
import os
from statistics import median
import stat
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

State = Literal["yes", "no", "unknown"]
Speed = Annotated[float, Field(ge=0)]
DEMO = dict(offset_m=0.25, slowdown=0.15, crossing_rate=0.05, missing_warn=0.10)


class StrictRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Frames(StrictRecord):
    method: Literal["frames"]
    speeds_mps: list[Speed] = Field(min_length=1)


class Gates(StrictRecord):
    method: Literal["gates"]
    distance_m: float = Field(gt=0)
    elapsed_s: float = Field(gt=0)


class Observation(StrictRecord):
    source: Literal["synthetic", "manual"]
    upstream_free: State
    offset_m: float | None
    crossing: State
    response: Literal["riding", "distress_stop", "distress_push",
                      "distress_stop_and_push", "unknown"]
    upstream: Annotated[Frames | Gates, Field(discriminator="method")] | None
    min_speed_mps: Speed | None


def exact(value):
    # Compare decimal inputs without rounding the measured ratio to a percentage.
    return Fraction(str(value))


def slowdown(row, counts):
    if row.response.startswith("distress_"):
        counts["coded_full_reduction"] += 1
        counts["stops"] += int(row.response != "distress_push")
        counts["pushes"] += int(row.response != "distress_stop")
        return Fraction(1)
    if row.response == "unknown" or row.upstream is None or row.min_speed_mps is None:
        counts["missing_or_unknown"] += 1
        return None
    base = row.upstream
    if isinstance(base, Frames):
        speed = median([exact(v) for v in base.speeds_mps])
    else:
        speed = exact(base.distance_m) / exact(base.elapsed_s)
    if speed == 0:
        counts["zero_baseline"] += 1
        return None
    counts[base.method] += 1
    return (speed - exact(row.min_speed_mps)) / speed


def summarize(events, n, warning):
    yes, no, unknown = events[True], events[False], events[None]
    known = yes + no
    return dict(yes=yes, no=no, unknown=unknown, denominator=known,
                rate=yes / known if known else None,
                missing_rate=unknown / n if n else None,
                lower=yes / n if n else None, upper=(yes + unknown) / n if n else None,
                missing_warning=unknown > n * exact(warning) if n else None)


def aggregate(rows, thresholds):
    cohort = Counter(included=0, excluded_nonfree=0, unknown_free_flow=0)
    speeds = Counter(frames=0, gates=0, zero_baseline=0, missing_or_unknown=0,
                     coded_full_reduction=0, stops=0, pushes=0)
    events = {key: Counter() for key in ("offset", "slowdown", "crossing")}
    source = None
    for row in rows:
        if source is not None and source != row.source:
            raise ValueError("cannot combine manual and synthetic observations")
        source = row.source
        if row.upstream_free != "yes":
            cohort["excluded_nonfree" if row.upstream_free == "no" else "unknown_free_flow"] += 1
            continue
        cohort["included"] += 1
        lateral = None if row.offset_m is None else abs(row.offset_m) >= thresholds["offset_m"]
        reduction = slowdown(row, speeds)
        braking = None if reduction is None else reduction >= exact(thresholds["slowdown"])
        events["offset"][lateral] += 1
        events["slowdown"][braking] += 1
        events["crossing"][{"yes": True, "no": False, "unknown": None}[row.crossing]] += 1

    n = cohort["included"]
    metrics = {k: summarize(v, n, thresholds["missing_warn"]) for k, v in events.items()}
    crossing = metrics["crossing"]
    limit = exact(thresholds["crossing_rate"]) * n
    comparison = None
    if n:
        if crossing["yes"] >= limit:
            comparison = "at_or_above"
        elif crossing["yes"] + crossing["unknown"] < limit:
            comparison = "below"
        else:
            comparison = "uncertain"
    crossing["threshold_comparison"] = comparison
    warnings = []
    if speeds["zero_baseline"]:
        warnings.append("zero_baseline_slowdown_unknown")
    if cohort["unknown_free_flow"]:
        warnings.append("unknown_free_flow_not_included")
    if not n:
        warnings.append("no_included_observations")
    return dict(source=source, thresholds=thresholds, total=cohort.total(), warnings=warnings,
                cohort=cohort, speed_counts=speeds, metrics=metrics)


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def observations(stream):
    for index, line in enumerate(stream, 1):
        try:
            data = json.loads(line, object_pairs_hook=unique)
            yield Observation.model_validate(data)
        except ValidationError as exc:
            issue = exc.errors(include_input=False)[0]
            field = issue["loc"][0] if issue["loc"] else None
            if field not in Observation.model_fields:
                field = "record"
            raise ValueError(f"line {index}: invalid {field} ({issue['type']})") from None
        except (ValueError, OverflowError, RecursionError):
            raise ValueError(f"line {index}: invalid JSON or duplicate key") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("input", help="UTF-8 JSON Lines, one anonymous observation per line")
    for key in DEMO:
        parser.add_argument("--" + key.replace("_", "-"), type=float)
    args = parser.parse_args()
    supplied = {k: getattr(args, k) for k in DEMO if getattr(args, k) is not None}
    for key, value in supplied.items():
        if not math.isfinite(value) or value <= 0 or (key != "offset_m" and value > 1):
            parser.error(f"invalid threshold: {key}")
    try:
        fd = os.open(args.input, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, encoding="utf-8-sig") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError("expected a regular local file")
            result = aggregate(observations(stream), DEMO | supplied)
        if result["source"] == "manual" and supplied.keys() != DEMO.keys():
            raise ValueError("manual observations require all four explicit thresholds")
    except (OSError, UnicodeError):
        parser.error("cannot read local UTF-8 input")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, allow_nan=False, sort_keys=True))


if __name__ == "__main__":
    main()
