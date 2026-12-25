#!/usr/bin/env python3
"""Compute a deterministic SHA-256 digest over repo-relative paths and optional files."""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path


def iter_files(root: Path, rel: str):
    target = root / rel
    if not target.exists():
        return
    if target.is_file():
        yield target
        return
    if target.is_dir():
        for path in sorted(target.rglob("*")):
            if not path.is_file():
                continue
            if "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
                continue
            yield path


def main() -> int:
    args = sys.argv[1:]
    if not args:
        print("Usage: chezmoi-hash.py <path> [<path> ...] [--optional-file <abs-path> ...]", file=sys.stderr)
        return 2
    root = Path(__file__).resolve().parents[1]
    hasher = hashlib.sha256()
    idx = 0
    while idx < len(args):
        token = args[idx]
        if token == "--optional-file":
            if idx + 1 >= len(args):
                print("Missing path after --optional-file", file=sys.stderr)
                return 2
            opt_path = Path(args[idx + 1])
            idx += 2
            hasher.update(f"opt:{opt_path.as_posix()}\0".encode("utf-8"))
            if opt_path.is_file() and not opt_path.is_symlink():
                hasher.update(opt_path.read_bytes())
            else:
                hasher.update(b"absent")
            hasher.update(b"\0")
            continue
        hasher.update(f"entry:{token}\0".encode("utf-8"))
        for path in iter_files(root, token):
            rel_path = path.relative_to(root).as_posix()
            hasher.update(f"file:{rel_path}\0".encode("utf-8"))
            hasher.update(path.read_bytes())
            hasher.update(b"\0")
        idx += 1
    print(hasher.hexdigest())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
