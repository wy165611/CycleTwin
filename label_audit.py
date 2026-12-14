"""Read-only YOLO detection audit for mirrored images/ and labels/ trees."""
import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import re
import stat

IMAGES = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


@contextmanager
def directory(path, parent=None):
    """Anchor every component separately, including ancestors of the supplied root."""
    if ".." in path.parts:
        raise ValueError("use a root without '..' components")
    fd = os.open(path.anchor or ".", DIRECTORY, dir_fd=parent)
    parts = path.parts[1:] if path.anchor else path.parts
    try:
        for part in parts:
            child = os.open(part, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def validate_row(fields, classes):
    if len(fields) != 5:
        return ["field_count"], None
    errors = []
    category = fields[0]
    class_id = Decimal(category) if re.fullmatch(r"[0-9]+", category) else None
    if class_id is None or class_id >= classes:
        errors.append("invalid_class")
    try:
        if any("_" in value for value in fields[1:]):
            raise InvalidOperation
        x, y, w, h = map(Decimal, fields[1:])
    except InvalidOperation:
        return errors + ["invalid_number"], None
    if not all(v.is_finite() for v in (x, y, w, h)):
        return errors + ["non_finite"], None
    if w == 0 or h == 0:
        errors.append("zero_size")
    if (not all(0 <= v <= 1 for v in (x, y, w, h))
            or w > 2 * min(x, 1 - x) or h > 2 * min(y, 1 - y)):
        errors.append("out_of_bounds")
    return errors, (class_id, x, y, w, h) if not errors else None


def check_label(parent, name, path, classes, counts, issues):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=parent), "rb") as file:
        meta = os.fstat(file.fileno())
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
            raise ValueError("unsafe label file")
        seen = {}
        if meta.st_size == 0:
            return True
        initial_issues = len(issues)
        for line, raw in enumerate(file, 1):
            try:
                fields = raw.decode("utf-8").split()
            except UnicodeDecodeError:
                counts["rows"] += 1
                issues.append(dict(path=path, line=line, code="invalid_utf8"))
                continue
            if not fields:
                continue
            counts["rows"] += 1
            errors, box = validate_row(fields, classes)
            for code in errors:
                issues.append(dict(path=path, line=line, code=code))
            if box is not None:
                if box in seen:
                    issues.append(dict(path=path, line=line, code="duplicate_box",
                                       first_line=seen[box]))
                else:
                    seen[box] = line
                    counts["unique_valid_boxes"] += 1
        if not seen and len(issues) == initial_issues:
            issues.append(dict(path=path, code="whitespace_only"))
    return False


def scan(root, classes):
    counts = Counter(images=0, labels=0, pairs=0, negatives=0, rows=0, unique_valid_boxes=0)
    issues, negatives = [], []
    images, labels = defaultdict(list), defaultdict(list)
    empty = set()

    def visit(fd, folder, relative, index, extensions):
        for name in sorted(os.listdir(fd)):
            rel = relative / name
            path = f"{folder}/{rel}"
            meta = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if stat.S_ISDIR(meta.st_mode):
                with directory(Path(name), fd) as child:
                    visit(child, folder, rel, index, extensions)
            elif not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                issues.append(dict(path=path, code="unsafe_entry"))
            elif rel.suffix.lower() in extensions:
                index[str(rel.with_suffix(""))].append(path)
                counts[folder] += 1
                if folder == "labels" and check_label(fd, name, path, classes, counts, issues):
                    empty.add(path)

    with directory(root) as base:
        for folder, index, extensions in (("images", images, IMAGES), ("labels", labels, {".txt"})):
            with directory(Path(folder), base) as fd:
                visit(fd, folder, Path(), index, extensions)

    if not images:
        issues.append(dict(path="images", code="no_images"))
    for key in sorted(images.keys() | labels.keys()):
        pics, texts = images[key], labels[key]
        if len(pics) > 1 or len(texts) > 1:
            issues.append(dict(path=key, code="ambiguous_pair", candidates=pics + texts))
        elif not texts:
            issues.append(dict(path=pics[0], code="missing_label"))
        elif not pics:
            issues.append(dict(path=texts[0], code="orphan_label"))
        else:
            counts["pairs"] += 1
            if texts[0] in empty:
                negatives.append(pics[0])
    counts["negatives"] = len(negatives)
    counts["issues"] = len(issues)
    return dict(classes=classes, counts=counts, negatives=negatives,
                by_code=Counter(i["code"] for i in issues),
                issues=sorted(issues, key=lambda i: (i["path"], i.get("line", 0), i["code"])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--classes", required=True, type=int, help="number of classes (IDs 0..N-1)")
    args = parser.parse_args()
    if args.classes < 1:
        parser.error("--classes must be positive")
    try:
        report = scan(args.root, args.classes)
    except OSError as exc:
        parser.error(f"cannot safely read dataset: {exc.strerror}")
    except (ValueError, RecursionError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, sort_keys=True))
    return int(bool(report["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
