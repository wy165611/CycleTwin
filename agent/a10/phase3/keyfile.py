#!/usr/bin/env python3
"""Validate a service key file before use. Standard library only; never prints key material."""
import argparse
import os
import re
import stat
import sys

KEY_PATTERN = re.compile(r"[0-9A-Za-z_-]{32,256}")


class KeyFileError(ValueError):
    pass


def load_key(path):
    if not path:
        raise KeyFileError("key file path is empty")
    try:
        info = os.lstat(path)
    except OSError as exc:
        raise KeyFileError(f"key file unavailable: {exc.strerror}") from None
    if stat.S_ISLNK(info.st_mode):
        raise KeyFileError("key file must not be a symlink")
    if not stat.S_ISREG(info.st_mode):
        raise KeyFileError("key file must be a regular file")
    if info.st_mode & 0o077:
        raise KeyFileError("key file permissions must be 0600")
    if os.geteuid() != 0 and info.st_uid != os.geteuid():
        raise KeyFileError("key file owner mismatch")
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        raise KeyFileError(f"key file unreadable: {exc.strerror}") from None
    with os.fdopen(fd, "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode):
            raise KeyFileError("key file must be a regular file")
        if opened.st_mode & 0o077:
            raise KeyFileError("key file permissions must be 0600")
        if os.geteuid() != 0 and opened.st_uid != os.geteuid():
            raise KeyFileError("key file owner mismatch")
        raw = stream.read(260)
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError:
        raise KeyFileError("key file must be ASCII") from None
    key = text.rstrip("\r\n")
    if not key:
        raise KeyFileError("key file is empty or whitespace only")
    if not KEY_PATTERN.fullmatch(key):
        raise KeyFileError("key format invalid")
    return key


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path")
    parser.add_argument("--check", action="store_true", help="validate only and print nothing")
    args = parser.parse_args(argv)
    try:
        key = load_key(args.path)
    except KeyFileError as exc:
        print(f"key file rejected: {exc}", file=sys.stderr)
        return 2
    if not args.check:
        sys.stdout.write(key)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
