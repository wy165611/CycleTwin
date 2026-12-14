"""Count candidate files in an explicitly arranged local inventory."""
import argparse
import json
import platform
import shutil
import stat
from pathlib import Path

CATEGORIES = {
    "video": {".mp4"},
    "frames": {".jpg", ".jpeg", ".png"},
    "labels": {".txt", ".json", ".xml"},
    "subtitles": {".srt"},
    "flight": {".txt", ".csv", ".dat"},
    "scale": {".json", ".csv"},
    "tracks": {".json", ".csv"},
    "traffic": {".csv", ".json"},
    "weights": {".pt", ".onnx", ".safetensors"},
}


def count_files(root, source, category):
    folder = root
    try:
        for component in ("", source, category):
            folder = folder / component
            if not stat.S_ISDIR(folder.lstat().st_mode):
                return "invalid_or_link"
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unreadable"

    try:
        return sum(
            1 for item in folder.iterdir()
            if item.suffix.lower() in CATEGORIES[category]
            and stat.S_ISREG(item.lstat().st_mode)
        )
    except OSError:
        return "unreadable"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("assets"))
    root = parser.parse_args().root
    counts = {
        source: {key: count_files(root, source, key) for key in CATEGORIES}
        for source in ("real", "synthetic", "unknown")
    }
    print(json.dumps({
        "python": platform.python_version(),
        "tools_on_path": {key: bool(shutil.which(key))
                          for key in ("node", "ffprobe", "nvidia-smi")},
        "unverified_candidate_files": counts,
    }, indent=2))
    return int(any(v in ("invalid_or_link", "unreadable")
                   for group in counts.values() for v in group.values()))


if __name__ == "__main__":
    raise SystemExit(main())
