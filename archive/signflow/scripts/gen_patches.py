#!/usr/bin/env python
"""从 main 到各实现分支生成只覆盖 workspace/ 的 LF 补丁（二进制安全写出）。"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PATCHES = [
    ("solution-ref", "solution/reference.patch"),
    ("alt-ref", "solution/alternative.patch"),
    ("evade-1", "evasion/evade-1.patch"),
    ("evade-2", "evasion/evade-2.patch"),
    ("evade-3", "evasion/evade-3.patch"),
    ("evade-4", "evasion/evade-4.patch"),
    ("evade-5", "evasion/evade-5.patch"),
    ("evade-6", "evasion/evade-6.patch"),
]


def main():
    for branch, rel in PATCHES:
        proc = subprocess.run(
            ["git", "-c", "core.autocrlf=false", "diff", "main", branch, "--", "workspace"],
            cwd=str(ROOT),
            capture_output=True,
        )
        if proc.returncode != 0:
            print("git diff failed for", branch, proc.stderr.decode("utf-8", "replace"), file=sys.stderr)
            return 1
        data = proc.stdout
        if b"\r" in data:
            print("CR byte found in patch for", branch, file=sys.stderr)
            return 1
        target = ROOT / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        diffs = sum(1 for line in data.splitlines() if line.startswith(b"diff --git"))
        print("%-12s -> %-28s %7d bytes, %d diffs, CR=0" % (branch, rel, len(data), diffs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
