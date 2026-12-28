#!/usr/bin/env python
"""在本地依次 checkout 各分支，运行 verifier 与候选自带基线测试，原始输出落 evidence/。"""
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"
if not VENV_PY.exists():
    VENV_PY = ROOT / ".venv" / "bin" / "python"

BRANCHES = ["main", "solution-ref", "alt-ref", "evade-1", "evade-2", "evade-3", "evade-4"]


def git(*args, check=True):
    return subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", check=check)


def main():
    EVIDENCE.mkdir(exist_ok=True)
    for branch in BRANCHES:
        git("checkout", branch)
        sha = git("rev-parse", "HEAD").stdout.strip()
        header = "[branch] %s\n[commit] %s\n[utc] %s\n[python] %s\n" % (
            branch, sha, datetime.now(timezone.utc).isoformat(), VENV_PY,
        )
        cmd = [str(VENV_PY), "verifier/run_verifier.py", "--candidate", "workspace", "--pytest-args", "-vv", "--tb=no"]
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
        out = header + "[cmd] " + " ".join(cmd) + "\n\n" + proc.stdout + "\n--- stderr ---\n" + proc.stderr
        (EVIDENCE / ("verifier-%s.txt" % branch)).write_text(out, encoding="utf-8", newline="\n")
        tail = [line for line in proc.stdout.splitlines() if line.strip()][-1] if proc.stdout.strip() else ""
        print("verifier %-12s rc=%d last=%s" % (branch, proc.returncode, tail), flush=True)

        env = dict(os.environ)
        env["SIGNFLOW_DB_NAME"] = "signflow_own_%s" % branch.replace("-", "_")
        env["SIGNFLOW_DB_USER"] = "postgres"
        env["SIGNFLOW_DB_PASSWORD"] = "clawhunt123"
        env["SIGNFLOW_DB_HOST"] = "127.0.0.1"
        env["SIGNFLOW_DB_PORT"] = "5433"
        cmd2 = [str(VENV_PY), "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        proc2 = subprocess.run(cmd2, cwd=str(ROOT / "workspace"), env=env, capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
        out2 = header + "[cmd] cd workspace && " + " ".join(cmd2) + "\n\n" + proc2.stdout + "\n--- stderr ---\n" + proc2.stderr
        (EVIDENCE / ("own-tests-%s.txt" % branch)).write_text(out2, encoding="utf-8", newline="\n")
        tail2 = [line for line in proc2.stdout.splitlines() if line.strip()][-1] if proc2.stdout.strip() else ""
        print("own      %-12s rc=%d last=%s" % (branch, proc2.returncode, tail2), flush=True)
    git("checkout", "main")
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
