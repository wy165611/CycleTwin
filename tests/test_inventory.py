"""Only temporary placeholders. No observation data."""
import json
import subprocess
import sys
from pathlib import Path

ENTRY = Path(__file__).resolve().parents[1] / "inventory.py"


def run(root, expected=0):
    proc = subprocess.run([sys.executable, str(ENTRY), "--root", str(root)],
                          capture_output=True, text=True)
    assert proc.returncode == expected, proc.stderr
    assert "private" not in proc.stdout
    return json.loads(proc.stdout)["unverified_candidate_files"]


def test_missing_does_not_create(tmp_path):
    root = tmp_path / "absent"
    result = run(root)
    assert all(v == "missing" for group in result.values() for v in group.values())
    assert not root.exists()


def test_source_isolation_and_empty(tmp_path):
    for source in ("real", "synthetic", "unknown"):
        (tmp_path / source / "video").mkdir(parents=True)
    placeholder = tmp_path / "synthetic/video/private.MP4"
    placeholder.write_bytes(b"placeholder")
    (tmp_path / "real/video/private.txt").touch()
    (tmp_path / "real/video/link.mp4").symlink_to(placeholder)
    result = run(tmp_path)
    assert result["synthetic"]["video"] == 1
    assert result["real"]["video"] == result["unknown"]["video"] == 0
    assert placeholder.read_bytes() == b"placeholder"


def test_linked_source_rejected(tmp_path):
    (tmp_path / "synthetic/weights").mkdir(parents=True)
    (tmp_path / "synthetic/weights/private.pt").touch()
    (tmp_path / "real").symlink_to(tmp_path / "synthetic", target_is_directory=True)
    result = run(tmp_path, expected=1)
    assert result["real"]["weights"] == "invalid_or_link"
    assert result["synthetic"]["weights"] == 1
