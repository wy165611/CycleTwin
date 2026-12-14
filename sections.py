"""Compute independent static road sections from a versioned JSON file."""
import argparse
import json
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError
from shapely.errors import GEOSException

from contracts import Contract, Distress, Nonnegative, Ref, Road
from cross_section import cross_section


class Request(Contract):
    schema_version: Literal["0.1"]
    scenario_id: Ref | None = None
    road: Road
    distresses: tuple[Distress, ...]
    stations_m: tuple[Nonnegative, ...] = Field(min_length=1)


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def provenance(record):
    return dict(source=record.source, source_id=record.source_id,
                grade=record.scale.grade, error_bound_m=record.scale.error_bound_m)


def measure(request: Request) -> dict:
    rows = []
    for station in request.stations_m:
        section = cross_section(request.road, request.distresses, station,
                                scenario_id=request.scenario_id)
        rows.append(dict(s_m=section.s_m, total_free_m=section.total_free_m,
                         max_clear_m=section.max_clear_m, loss_ratio=section.loss_ratio))
    return dict(
        schema_version=request.schema_version, scope="independent_static_sections",
        scenario_id=request.scenario_id,
        road=dict(road_id=request.road.road_id, frame_id=request.road.frame_id,
                  **provenance(request.road)),
        distresses=[dict(distress_id=item.distress_id, **provenance(item),
                         shape="bbox_proxy" if item.bbox_proxy else "contour")
                    for item in request.distresses],
        sections=rows,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="UTF-8 JSON request")
    args = parser.parse_args()
    try:
        data = json.loads(args.input.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
        output = measure(Request.model_validate(data))
        encoded = json.dumps(output, sort_keys=True, allow_nan=False, separators=(",", ":"))
    except OSError as exc:
        parser.error(f"cannot read input ({exc.strerror})")
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        parser.error("expected valid UTF-8 JSON")
    except ValidationError as exc:
        issue = exc.errors(include_input=False)[0]
        path = ".".join(map(str, issue["loc"])) or "request"
        parser.error(f"{path}: {issue['msg']}")
    except GEOSException:
        parser.error("geometry operation failed")
    except ValueError as exc:
        parser.error(str(exc))
    print(encoded)


if __name__ == "__main__":
    main()
