"""Read-only SRT structure and optional companion file presence check (Linux)."""
import argparse
import json
import os
from pathlib import Path
import re
import stat

CLOCK = r"[0-9]{2}:[0-5][0-9]:[0-5][0-9],[0-9]{3}"
TIMING = re.compile(rf"({CLOCK})[ \t]+-->[ \t]+({CLOCK})")
KEYS = {
    "relative_altitude": "relative_altitude", "rel_alt": "relative_altitude",
    "relative_height": "relative_altitude", "相对高度": "relative_altitude",
    "focal_length": "focal_length", "焦距": "focal_length",
}
UNITS = {"relative_altitude": {"m", "ft", "米"}, "focal_length": {"mm", "毫米"}}
FIELD = re.compile(r"([^:=：]+?)\s*[:=：]\s*(.*)")
VALUE = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?\s*([a-zA-Z米毫]*)")


def milliseconds(clock):
    return (((int(clock[:2]) * 60 + int(clock[3:5])) * 60
             + int(clock[6:8])) * 1000 + int(clock[9:]))


def blocks(lines):
    block = []
    for line in lines:
        if line.strip():
            block.append(line.strip())
        elif block:
            yield block
            block = []
    if block:
        yield block


def check_fields(lines, fields):
    for line in lines:
        # Only complete key/value lines or explicit bracketed pairs.
        parts = re.findall(r"\[([^\[\]]+)\]", line) or [line]
        for part in parts:
            pair = FIELD.fullmatch(part.strip())
            if not pair:
                continue
            name = KEYS.get(pair[1].strip().lower().replace(" ", "_"))
            if not name:
                continue
            entry = fields[name]
            entry["occurrences"] += 1
            match = VALUE.fullmatch(pair[2])
            if match and match[1] in UNITS[name]:
                entry["explicit_units"].add(match[1])
            elif match and not match[1]:
                entry["unit_missing"] += 1
            else:
                entry["unsupported"] += 1


def parse_srt(lines):
    fields = {key: dict(occurrences=0, explicit_units=set(), unit_missing=0, unsupported=0)
              for key in UNITS}
    count = 0
    first = previous_end = None
    for count, block in enumerate(blocks(lines), 1):
        if len(block) < 3 or not re.fullmatch(r"[0-9]{1,9}", block[0]):
            return dict(status="unsupported_structure", block=count)
        if int(block[0]) != count:
            return dict(status="invalid_sequence", block=count)
        timing = TIMING.fullmatch(block[1])
        if not timing:
            return dict(status="unsupported_timing", block=count)
        start, end = map(milliseconds, timing.groups())
        if start >= end:
            return dict(status="invalid_range", block=count)
        if previous_end is not None and start < previous_end:
            return dict(status="overlap_or_out_of_order", block=count)
        if any(TIMING.fullmatch(line) for line in block[2:]):
            return dict(status="missing_separator", block=count)
        if first is None:
            first = start
        previous_end = end
        check_fields(block[2:], fields)
    if not count:
        return dict(status="empty")
    for entry in fields.values():
        entry["explicit_units"] = sorted(entry["explicit_units"])
        entry["status"] = "recognized_key" if entry["occurrences"] else "not_recognized"
    return dict(status="parsed", cue_count=count, first_start_ms=first,
                last_end_ms=previous_end, fields=fields)


def check(path, kind):
    if path is None:
        return dict(status="not_supplied")
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", path):
        return dict(status="unsupported_path")
    path = Path(path)
    if kind in ("mp4", "srt") and path.suffix.lower() != "." + kind:
        return dict(status="unsupported_extension")
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return dict(status="not_regular")
        if kind != "srt":
            return dict(status="present")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, encoding="utf-8-sig") as lines:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return dict(status="not_regular")
            return parse_srt(lines)
    except FileNotFoundError:
        return dict(status="missing")
    except UnicodeDecodeError:
        return dict(status="unsupported_encoding")
    except OSError:
        return dict(status="unreadable")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--mp4", help="optional video, presence only")
    parser.add_argument("--srt", help="explicit UTF-8 subtitle file")
    parser.add_argument("--log", help="optional flight log, presence only")
    args = parser.parse_args()
    results = {key: check(path, key) for key, path in vars(args).items()}
    print(json.dumps(results, sort_keys=True))
    normal = {"not_supplied", "missing", "present", "parsed"}
    return int(any(item["status"] not in normal for item in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
