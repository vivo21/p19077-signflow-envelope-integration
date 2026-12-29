#!/usr/bin/env python
"""核对 MANIFEST.sha256 与工作树文件。"""
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    checked = bad = 0
    for line in (ROOT / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, name = line.split("  ", 1)
        path = ROOT / name
        checked += 1
        if not path.is_file():
            print(f"MISSING {name}")
            bad += 1
            continue
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != digest:
            print(f"MISMATCH {name}")
            bad += 1
    print(f"checked={checked} bad={bad}")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
