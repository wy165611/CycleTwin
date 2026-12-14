"""Inspect a local MP4 or export a private, inspection-only 2 FPS sample."""
import argparse
import ctypes
import hashlib
import json
import math
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

# Supply a seekable, read-only descriptor. No network, playlists or external tracks.
INPUT = ["-protocol_whitelist", "fd", "-f", "mov", "-enable_drefs", "0",
         "-use_absolute_path", "0", "-i", "fd:"]
FILTER = "setpts=PTS-STARTPTS,fps=2:round=up"


def media(tool, args, video, cwd=None):
    video.seek(0)
    env = os.environ.copy()
    env.pop("FFREPORT", None)
    try:
        result = subprocess.run([tool, "-v", "error", *args], stdin=video,
                                cwd=cwd, env=env, capture_output=True)
    except FileNotFoundError:
        raise ValueError(f"{tool} missing: install FFmpeg 7.1 with fd support") from None
    if result.returncode:
        raise ValueError(f"{tool} failed: check MP4 integrity, fd support and disk space")
    return result.stdout


def duration(stream, container):
    for source, record in (("stream", stream), ("container", container)):
        raw = record.get("duration")
        if raw is None or raw == "N/A":
            continue
        try:
            seconds = float(raw)
        except (ValueError, TypeError, OverflowError):
            raise ValueError(f"invalid {source} duration") from None
        if isinstance(raw, bool) or not math.isfinite(seconds) or seconds <= 0:
            raise ValueError(f"invalid {source} duration")
        return seconds, source
    return None, None


def open_input(path, flags):
    return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)


def inspect(video, source):
    digest = hashlib.file_digest(video, "sha256").hexdigest()
    fields = "index,width,height,avg_frame_rate,r_frame_rate,duration"
    data = json.loads(media("ffprobe", [
        *INPUT, "-select_streams", "V:0", "-show_entries",
        f"stream={fields}:format=duration", "-of", "json",
    ], video))
    if not data.get("streams"):
        raise ValueError("MP4 has no regular video stream")
    stream = data["streams"][0]
    if not stream.get("width") or not stream.get("height"):
        raise ValueError("video dimensions unavailable")
    seconds, origin = duration(stream, data.get("format", {}))
    return dict(schema_version="0.1", purpose="inspection_only", source=source,
                video_sha256=digest, stream_index=stream["index"],
                width_px=stream["width"], height_px=stream["height"],
                avg_frame_rate=stream.get("avg_frame_rate"),
                r_frame_rate=stream.get("r_frame_rate"), duration_s=seconds,
                duration_source=origin)


def publish(stage, target):
    # Ordinary POSIX rename may replace an empty directory created during decoding.
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if not sys.platform.startswith("linux") or rename is None:
        raise ValueError("atomic export requires Linux renameat2")
    at_fdcwd, noreplace = -100, 1
    if rename(at_fdcwd, os.fsencode(stage), at_fdcwd, os.fsencode(target), noreplace):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def export(video, info, target):
    if os.path.lexists(target):
        raise FileExistsError
    if not target.parent.is_dir():
        raise ValueError("output parent directory must exist")
    with tempfile.TemporaryDirectory(prefix=".inspection-", dir=target.parent) as tmp:
        stage = Path(tmp)
        media("ffmpeg", [
            "-nostdin", "-n", "-xerror", "-noautorotate", *INPUT,
            "-map", f"0:{info['stream_index']}", "-map_metadata", "-1",
            "-vf", FILTER, "-fps_mode", "passthrough", "-q:v", "2",
            "-start_number", "1", "frame-%08d.jpg",
        ], video, cwd=stage)
        frames = []
        for i, path in enumerate(sorted(stage.iterdir()), 1):
            if path.name != f"frame-{i:08d}.jpg" or not path.stat().st_size:
                raise ValueError("invalid frame sequence")
            frames.append(dict(sequence=i, file=path.name, sample_time_s=(i - 1) / 2,
                               source_pts_s=None))
        if not frames:
            raise ValueError("no frames decoded")
        video.seek(0)
        if hashlib.file_digest(video, "sha256").hexdigest() != info["video_sha256"]:
            raise ValueError("input changed during extraction")
        summary = dict(info, sample_fps=2, filter=FILTER, frame_count=len(frames))
        with (stage / "manifest.json").open("x", encoding="utf-8") as out:
            json.dump(dict(summary, frames=frames), out, indent=2, sort_keys=True)
            out.write("\n")
        publish(stage, target)
        return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--source", required=True, choices=("real", "synthetic", "unknown"))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--probe-only", action="store_true")
    mode.add_argument("--output", type=Path, help="new directory with an existing parent")
    args = parser.parse_args()
    try:
        if args.input.suffix.lower() != ".mp4":
            raise ValueError("expected a local MP4")
        with open(args.input, "rb", buffering=0, opener=open_input) as video:
            if not stat.S_ISREG(os.fstat(video.fileno()).st_mode):
                raise ValueError("expected a regular file")
            result = inspect(video, args.source)
            if args.output is not None:
                result = export(video, result, args.output)
    except FileExistsError:
        parser.error("output already exists, choose a new directory")
    except OSError as exc:
        parser.error(f"local file operation failed: {exc.strerror}")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
