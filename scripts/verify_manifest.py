#!/usr/bin/env python
"""校验 MANIFEST.sha256：逐项核对当前工作树文件的 SHA-256。"""
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "MANIFEST.sha256"


def main():
    checked = 0
    bad = 0
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, rel = line.split("  ", 1)
        path = ROOT / rel
        checked += 1
        if not path.exists():
            bad += 1
            print("MISSING", rel)
            continue
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != digest:
            bad += 1
            print("MISMATCH", rel)
    print("checked=%d bad=%d" % (checked, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
