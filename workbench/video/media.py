"""Decode MP4 locally on a single worker. Sample by presentation time, not frame index."""
from math import floor, isfinite
from pathlib import Path

from PIL import Image, ImageDraw

from .detectors import VideoError
from .tracking import Candidates, is_lane

MAX_SECONDS = 1800
MAX_PIXELS = 4096 * 2304
MAX_SAMPLES = 3600
MAX_FRAMES = 216000
MAX_PREVIEW_BYTES = 512 * 1024 * 1024
MAX_DETECTIONS = 15000
MAX_POINTS = 160000


def example(stream):
    """Generate an actual MP4 in memory. All scenery, colors and scale are artificial."""
    import av

    with av.open(stream, mode="w", format="mp4") as container:
        track = container.add_stream("mpeg4", rate=10)
        track.width, track.height = 800, 450
        track.pix_fmt = "yuv420p"
        track.bit_rate = 1_200_000
        for i in range(50):
            im = Image.new("RGB", (800, 450), "#849784")
            draw = ImageDraw.Draw(im)
            draw.rectangle((0, 40, 800, 400), fill="#454f5b")
            draw.rectangle((0, 57, 800, 393), fill="#515d6a")
            for y in (65, 381):
                draw.rectangle((0, y, 800, y+4), fill="#e7ecef")
            for x in range(-80, 840, 44):
                draw.rectangle((x-i%44, 401, x-i%44+42, 419), fill="#c3c7c8")
            for x in range(-160, 960, 120):
                draw.rectangle((x-i*2, 48, x-i*2+62, 51), fill="#e7ecef")
            for x in (118, 695):
                x -= i
                draw.line((x-31, 220, x+30, 220), fill="#dce5ec", width=5)
                draw.polygon([(x+31, 220), (x+10, 207), (x+10, 233)], fill="#dce5ec")
            x = 327 - 2*i
            if i < 38:
                draw.line([(x, 155), (x+24, 179), (x+21, 197), (x+50, 209),
                           (x+63, 202), (x+126, 235)], fill="#fc3a16", width=9)
            if i >= 15:
                draw.ellipse((552-i*2, 271, 638-i*2, 327), fill="#0ce0fa")
            frame = av.VideoFrame.from_image(im)
            for packet in track.encode(frame):
                container.mux(packet)
        for packet in track.encode():
            container.mux(packet)


def _preview(frame, path):
    image = frame.to_image()
    image.thumbnail((1280, 900), Image.Resampling.LANCZOS)
    image.save(path, "JPEG", quality=84)
    return path.stat().st_size


def inspect(stream, folder: Path, detector, sample_rate, update, cancelled):
    import av

    stream.seek(0)
    # Only MOV-family MP4 from the uploaded file object. Never resolve external
    # tracks, playlists, URLs or sidecar files, including via the demuxer.
    with av.open(stream, mode="r", format="mov", container_options={
        "enable_drefs": "0", "use_absolute_path": "0", "protocol_whitelist": "",
    }) as clip:
        if not clip.streams.video:
            raise VideoError("invalid_video")
        video = clip.streams.video[0]
        width, height = video.width, video.height
        rate = float(video.average_rate) if video.average_rate else None
        duration = float(video.duration * video.time_base) if video.duration else None
        if not 0 < width * height <= MAX_PIXELS or max(width, height) > 5760:
            raise VideoError("resolution")
        if duration and duration > MAX_SECONDS:
            raise VideoError("too_long")
        update(stage="detect" if detector else "sample", duration_s=duration,
               width=width, height=height, fps=rate)
        frames = []
        tracks = Candidates()
        start = None
        last_time = -1
        next_tick = total = seen = size = points = 0
        for index, frame in enumerate(clip.decode(video)):
            if cancelled.is_set():
                raise VideoError("cancelled")
            if index >= MAX_FRAMES:
                raise VideoError("too_long")
            if (frame.is_corrupt or frame.width != width or frame.height != height
                    or frame.pts is None):
                raise VideoError("invalid_video")
            if start is None:
                start = frame.pts
            seconds = float((frame.pts - start) * frame.time_base)
            if not isfinite(seconds) or seconds < last_time:
                raise VideoError("invalid_video")
            last_time = seconds
            if seconds > MAX_SECONDS:
                raise VideoError("too_long")
            tick = floor(seconds * sample_rate + 1e-7)
            if tick < next_tick:
                continue
            next_tick = tick + 1
            if len(frames) >= MAX_SAMPLES:
                raise VideoError("too_long")
            found = []
            if detector:
                try:
                    found = detector.predict(frame.to_ndarray(format="bgr24"))
                except VideoError:
                    raise
                except Exception as exc:
                    raise VideoError("inference_failed") from exc
            # Lane classes feed lane.py only. Distresses are the rest: they are counted and tracked.
            lanes = [item for item in found if is_lane(item)]
            items = [item for item in found if not is_lane(item)]
            seen += len(found)
            total += len(items)
            points += sum(len(item["contour"] or ()) for item in found)
            if seen > MAX_DETECTIONS or points > MAX_POINTS:
                raise VideoError("too_many_results")
            pos = len(frames)
            tracks.append(pos, items)
            size += _preview(frame, folder / f"{pos}.jpg")
            if size > MAX_PREVIEW_BYTES:
                raise VideoError("too_many_results")
            frames.append(dict(index=index, time_s=round(seconds, 6), detections=items,
                               lane_detections=lanes))
            update(sampled=len(frames), elapsed_s=seconds, detections=total)
        if not frames:
            raise VideoError("invalid_video")
        if video.frames and index + 1 < video.frames:
            raise VideoError("incomplete_video")
        return dict(frames=frames, candidates=list(tracks.tracks.values()), decoded=index + 1)


def probe_size(source):
    """Return (width, height) from the MP4 header only. source is a path or an open binary
    stream, which is rewound first. Both open a stream like inspect(), because a path would
    fail the empty protocol_whitelist."""
    import av

    def header(stream):
        with av.open(stream, mode="r", format="mov", container_options={
            "enable_drefs": "0", "use_absolute_path": "0", "protocol_whitelist": "",
        }) as clip:
            if not clip.streams.video:
                raise VideoError("invalid_video")
            video = clip.streams.video[0]
            return video.width, video.height

    if hasattr(source, "read"):
        source.seek(0)
        return header(source)
    with open(source, "rb") as stream:
        return header(stream)
