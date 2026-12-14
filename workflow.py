"""Run local P0 checks. Synthetic examples never fill missing operator inputs."""
import argparse
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile

from shapely.errors import GEOSException

import flight_preflight
import inspection
import label_audit
import sections


def skipped(reason="not_supplied"):
    return dict(status="skipped", reason=reason)


def failed(reason):
    return dict(status="failed", reason=reason)


def video_steps(args):
    frames = skipped("probe_failed" if args.frames else "not_requested")
    if args.mp4 is None:
        return skipped(), frames
    status = flight_preflight.check(args.mp4, "mp4")["status"]
    if status != "present":
        return failed(status), frames
    try:
        with open(args.mp4, "rb", buffering=0, opener=inspection.open_input) as video:
            if not stat.S_ISREG(os.fstat(video.fileno()).st_mode):
                return failed("not_regular"), frames
            info = inspection.inspect(video, args.source)
            if args.frames:
                try:
                    result = inspection.export(video, info, Path(args.frames))
                    frames = dict(status="passed", frame_count=result["frame_count"],
                                  sample_fps=result["sample_fps"])
                except FileExistsError:
                    frames = failed("output_exists")
                except (OSError, ValueError):
                    frames = failed("check_output_or_ffmpeg")
            return dict(status="passed", **info), frames
    except (OSError, ValueError):
        return failed("check_input_or_ffprobe"), frames


def audit(root, classes):
    try:
        report = label_audit.scan(Path(root), classes)
    except (OSError, ValueError, RecursionError):
        return failed("cannot_scan_dataset")
    status = "failed" if report["issues"] else "passed"
    return dict(status=status, counts=report["counts"], by_code=report["by_code"])


def companion(path, kind):
    result = flight_preflight.check(path, kind)
    state = result.pop("status")
    if state in {"not_supplied", "missing"}:
        return skipped(state)
    if state not in {"parsed", "present"}:
        return dict(**failed(state), **result)
    return dict(status="passed", check=state, **result)


def geometry_demo():
    examples = {}
    for name in ("central", "curb"):
        path = Path(__file__).parent / "examples" / f"{name}.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=sections.unique_keys)
            request = sections.Request.model_validate(data)
            if any(item.source != "synthetic" for item in (request.road, *request.distresses)):
                return failed("unexpected_example_source")
            examples[name] = sections.measure(request)["sections"]
        except (OSError, ValueError, GEOSException):
            return failed("invalid_geometry_example")
    return dict(status="passed", source="synthetic", examples=examples)


def run(args):
    probe, frames = video_steps(args)
    return dict(probe=probe, frames=frames,
                labels=audit(args.dataset, args.classes) if args.dataset else skipped(),
                srt=companion(args.srt, "srt"), log=companion(args.log, "log"),
                geometry_demo=geometry_demo() if args.geometry_demo else skipped("not_requested"))


def demo(root):
    clip = root / "synthetic.mp4"
    srt = root / "synthetic.srt"
    log = root / "placeholder.log"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\n[rel_alt: 1 m]\n", encoding="utf-8")
    log.touch()  # Presence only.
    try:
        env = os.environ.copy()
        env.pop("FFREPORT", None)
        subprocess.run(["ffmpeg", "-nostdin", "-n", "-v", "error", "-f", "lavfi",
                        "-i", "testsrc2=size=96x64:rate=10:duration=2", "-c:v", "mpeg4",
                        clip], capture_output=True, env=env, check=True)
    except (OSError, subprocess.CalledProcessError):
        return dict(setup=failed("synthetic_video_generation"), probe=skipped("setup_failed"),
                    frames=skipped("setup_failed"), labels=skipped("setup_failed"),
                    srt=companion(str(srt), "srt"), log=companion(str(log), "log"),
                    geometry_demo=geometry_demo())
    images = root / "images"
    steps = run(argparse.Namespace(mp4=str(clip), source="synthetic", frames=images,
                                   dataset=None, srt=str(srt), log=str(log), geometry_demo=True))
    if steps["frames"]["status"] != "passed":
        steps["labels"] = skipped("extraction_failed")
        return steps
    labels = root / "labels"
    labels.mkdir()
    for image in images.glob("*.jpg"):
        (labels / f"{image.stem}.txt").write_text("0 .5 .5 .2 .2\n", encoding="ascii")
    steps["labels"] = audit(root, 1)
    return steps


def local_path(value):
    if not value.strip():
        raise argparse.ArgumentTypeError("empty path: omit the option if unavailable")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--demo", action="store_true", help="isolated synthetic workflow")
    parser.add_argument("--mp4", type=local_path)
    parser.add_argument("--source", choices=("real", "synthetic", "unknown"))
    parser.add_argument("--frames", type=local_path, help="new directory for 2 FPS export")
    parser.add_argument("--dataset", type=local_path, help="existing images/ and labels/ root")
    parser.add_argument("--classes", type=int)
    parser.add_argument("--srt", type=local_path)
    parser.add_argument("--log", type=local_path)
    parser.add_argument("--geometry-demo", action="store_true")
    args = parser.parse_args()
    if args.demo and any(v is not None for k, v in vars(args).items()
                         if k not in ("demo", "geometry_demo")):
        parser.error("--demo cannot be combined with operator inputs")
    if (args.mp4 is None) != (args.source is None) or (args.frames and not args.mp4):
        parser.error("--mp4 and --source are required together for video operations")
    if (args.dataset is None) != (args.classes is None) or (args.classes is not None and args.classes < 1):
        parser.error("--dataset requires a positive --classes count and vice versa")
    if args.demo:
        try:
            with tempfile.TemporaryDirectory() as tmp:
                steps = demo(Path(tmp))
        except OSError:
            steps = dict(setup=failed("temporary_io"))
    else:
        steps = run(args)
    states = {step["status"] for step in steps.values()}
    status = "failed" if "failed" in states else "passed" if "passed" in states else "skipped"
    print(json.dumps(dict(mode="synthetic" if args.demo else "operator",
                          status=status, steps=steps), sort_keys=True))
    return int(status == "failed")


if __name__ == "__main__":
    raise SystemExit(main())
