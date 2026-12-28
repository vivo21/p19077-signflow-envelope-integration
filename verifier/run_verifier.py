#!/usr/bin/env python
"""SignFlow verifier 入口。

用法（本文件目录或任意目录均可）：
    python verifier/run_verifier.py --candidate workspace
    python verifier/run_verifier.py --candidate <某个分支 checkout 的 workspace 目录>

本进程先在 127.0.0.1 的随机端口起一个本地 InkSeal mock，再把
SIGNFLOW_INKSEAL_* 与 SIGNFLOW_DB_* 环境变量注入 pytest 子进程。

数据库默认连接本机 PostgreSQL（127.0.0.1:5433，postgres / clawhunt123）；
可用环境变量覆盖：SIGNFLOW_DB_HOST / SIGNFLOW_DB_PORT / SIGNFLOW_DB_USER /
SIGNFLOW_DB_PASSWORD；测试库基名默认 signflow_verify（pytest-django 会建
test_signflow_verify），可用 SIGNFLOW_VERIFY_DB_NAME 覆盖。

退出码：0 = 全部通过；非 0 = 存在失败或错误。
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

VERIFIER_DIR = Path(__file__).resolve().parent
if str(VERIFIER_DIR) not in sys.path:
    sys.path.insert(0, str(VERIFIER_DIR))

import mock_provider  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="Run the SignFlow verifier")
    parser.add_argument(
        "--candidate",
        default=os.environ.get("CANDIDATE_ROOT", str(VERIFIER_DIR.parent / "workspace")),
        help="候选工程根目录（含 manage.py）",
    )
    parser.add_argument(
        "--pytest-args",
        nargs=argparse.REMAINDER,
        default=[],
        help="追加给 pytest 的参数（放在最后）",
    )
    args = parser.parse_args()

    candidate = Path(args.candidate).resolve()
    if not (candidate / "manage.py").exists():
        print(f"ERROR: {candidate} 下没有 manage.py", file=sys.stderr)
        return 2

    provider = mock_provider.start_provider()
    try:
        env = os.environ.copy()
        env["CANDIDATE_ROOT"] = str(candidate)
        env["DJANGO_SETTINGS_MODULE"] = "config.settings"
        existing = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(candidate) + (os.pathsep + existing if existing else "")
        env["SIGNFLOW_INKSEAL_URL"] = provider.url
        env["SIGNFLOW_INKSEAL_CLIENT_ID"] = mock_provider.CLIENT_ID
        env["SIGNFLOW_INKSEAL_CLIENT_SECRET"] = mock_provider.CLIENT_SECRET
        env["SIGNFLOW_INKSEAL_WEBHOOK_SECRET"] = mock_provider.WEBHOOK_SECRET
        env["SIGNFLOW_INKSEAL_TIMEOUT"] = "5"
        env["SIGNFLOW_DB_NAME"] = env.get("SIGNFLOW_VERIFY_DB_NAME", "signflow_verify")
        env.setdefault("SIGNFLOW_DB_USER", "postgres")
        env.setdefault("SIGNFLOW_DB_PASSWORD", "clawhunt123")
        env.setdefault("SIGNFLOW_DB_HOST", "127.0.0.1")
        env.setdefault("SIGNFLOW_DB_PORT", "5433")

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
        print(f"test database base name: test_{env['SIGNFLOW_DB_NAME']}")
        return subprocess.call(cmd, cwd=str(VERIFIER_DIR), env=env)
    finally:
        provider.stop()


if __name__ == "__main__":
    sys.exit(main())
