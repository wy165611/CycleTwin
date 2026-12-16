"""Write a small isolated synthetic bundle. Never read configured research data."""
import argparse
import json
from pathlib import Path

import pilot_stats
import sections

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def generate(destination: Path):
    road = json.loads((EXAMPLES / "central.json").read_text())
    road["distresses"][0]["kind"] = "pothole"
    request = sections.Request.model_validate(road)
    sections.measure(request)
    observations = (EXAMPLES / "pilot-synthetic.jsonl").read_text().splitlines()
    rows = list(pilot_stats.observations(observations))
    if (request.road.source != "synthetic" or any(d.source != "synthetic" for d in request.distresses)
            or any(row.source != "synthetic" for row in rows)):
        raise ValueError("synthetic inputs required")
    pilot_stats.aggregate(iter(rows), pilot_stats.DEMO)

    common = dict(source="synthetic", scenario_id=request.scenario_id,
                  road_id=request.road.road_id, frame_id=request.road.frame_id)
    track = dict(common, track_id="synthetic-track", samples=[
        dict(t_s=t, s_m=3*t-0.25*t*t, d_m=0.5, speed_mps=3-0.5*t, acceleration_mps2=-0.5)
        for t in (0, 0.5, 1, 1.5, 2)
    ])
    files = {
        "synthetic.road.json": road,
        "track.json": track,
        "environment.json": dict(common, surface="dry", light="day", grade_ratio=0.01),
        "risk.json": dict(common, task="risk", track_id=track["track_id"],
                          distress_id=request.distresses[0].distress_id),
        "simulation.json": dict(common, task="simulation", step_s=0.5, duration_s=2,
                                initial_speed_mps=3, initial_d_m=0.5),
    }
    destination.mkdir(mode=0o700, exist_ok=False)
    for name, item in files.items():
        with (destination / name).open("x", encoding="utf8") as stream:
            json.dump(item, stream, sort_keys=True, allow_nan=False, indent=2)
            stream.write("\n")
    with (destination / "synthetic.pilot.jsonl").open("x", encoding="utf8") as stream:
        stream.write("\n".join(observations) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        generate(args.destination)
    except OSError:
        parser.error("use a new directory under a writable synthetic-only parent")
