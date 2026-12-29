#!/usr/bin/env python
"""invkit 30 例 verifier 入口。

用法：
    python verifier/run_verifier.py --candidate invkit
    python verifier/run_verifier.py --candidate <某个 checkout 的 invkit 目录>

入口先在 127.0.0.1 随机端口启动 platform_sim，再注入候选工程与数据库环境。
数据库优先使用 PostgreSQL 17.6：127.0.0.1:5433 / postgres / clawhunt123。
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

VERIFIER_DIR = Path(__file__).resolve().parent
REPO_ROOT = VERIFIER_DIR.parent
for path in (REPO_ROOT, VERIFIER_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import platform_sim  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="Run the invkit verifier")
    parser.add_argument(
        "--candidate",
        default=os.environ.get("CANDIDATE_ROOT", str(REPO_ROOT / "invkit")),
        help="候选工程根目录（含 manage.py）",
    )
    parser.add_argument(
        "--pytest-args",
        nargs=argparse.REMAINDER,
        default=[],
        help="追加给 pytest 的参数",
    )
    args = parser.parse_args()
    candidate = Path(args.candidate).resolve()
    if not (candidate / "manage.py").exists():
        print(f"ERROR: {candidate} 下没有 manage.py", file=sys.stderr)
        return 2

    simulator = platform_sim.start_server()
    try:
        env = os.environ.copy()
        env["CANDIDATE_ROOT"] = str(candidate)
        env["DJANGO_SETTINGS_MODULE"] = "invkit.settings"
        env["INVKIT_PLATFORM_URL"] = simulator.url
        env["INVKIT_WEBHOOK_SECRET"] = "invkit_verify_secret_20261227"
        env["INVKIT_RETRY_BASE_SECONDS"] = "0.01"
        env["INVKIT_POLL_BASE_SECONDS"] = "1"
        env["INVKIT_CIRCUIT_FAILURES"] = "5"
        env["INVKIT_CIRCUIT_SECONDS"] = "60"
        env["INVKIT_MAX_INVOICE_CENTS"] = "10000000"
        env.setdefault("INVKIT_DB_NAME", env.get("INVKIT_VERIFY_DB_NAME", "invkit_verify"))
        env.setdefault("INVKIT_DB_USER", "postgres")
        env.setdefault("INVKIT_DB_PASSWORD", "clawhunt123")
        env.setdefault("INVKIT_DB_HOST", "127.0.0.1")
        env.setdefault("INVKIT_DB_PORT", "5433")
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(candidate) + (os.pathsep + existing if existing else "")

        cmd = [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            "--create-db",
            "-q",
            str(VERIFIER_DIR),
        ]
        if args.pytest_args:
            cmd.extend(args.pytest_args)
        print(f"candidate: {candidate}")
        print(f"platform simulator: {simulator.url}")
        print(f"test database: test_{env['INVKIT_DB_NAME']} @ {env['INVKIT_DB_HOST']}:{env['INVKIT_DB_PORT']}")
        return subprocess.call(cmd, cwd=str(VERIFIER_DIR), env=env)
    finally:
        simulator.stop()


if __name__ == "__main__":
    sys.exit(main())
