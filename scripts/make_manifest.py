#!/usr/bin/env python
"""生成 MANIFEST.sha256（按 git ls-files 排序，排除 MANIFEST 自身）。"""
import hashlib
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def tracked_files():
    proc = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z"],
        check=True,
        capture_output=True,
    )
    names = [item for item in proc.stdout.decode("utf-8").split("\0") if item]
    return sorted(name for name in names if name != "MANIFEST.sha256")


def main():
    lines = []
    for name in tracked_files():
        digest = hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
        lines.append(f"{digest}  {name}")
    (ROOT / "MANIFEST.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"manifest entries={len(lines)}")


if __name__ == "__main__":
    main()
