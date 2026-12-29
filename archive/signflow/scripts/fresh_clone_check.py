#!/usr/bin/env python
"""在全新的本地 clone（独立 venv，离线 wheel 安装）上复验基线/参考解/alt/规避与补丁应用。

输出原始日志到 evidence/clone-*.txt 与 evidence/patch-apply.txt。
clone 目录位于仓库外的 sibling `_p19077-clone-check`，每次运行前清空重建。
"""
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLONE_PARENT = Path(os.environ.get("SIGNFLOW_CLONE_DIR", r"C:\Users\Hzj\.p19077-clone-check"))
CLONE = CLONE_PARENT / "fresh"
EVIDENCE = ROOT / "evidence"
PYTHON = os.environ.get("SIGNFLOW_PYTHON", r"C:\Users\Hzj\.workbuddy\binaries\python\versions\3.13.12\python.exe")

BRANCHES = ["main", "solution-ref", "alt-ref", "evade-1", "evade-2", "evade-3", "evade-4", "evade-5", "evade-6"]
PATCHES = [
    ("solution/reference.patch", "solution-ref"),
    ("solution/alternative.patch", "alt-ref"),
    ("evasion/evade-1.patch", "evade-1"),
    ("evasion/evade-2.patch", "evade-2"),
    ("evasion/evade-3.patch", "evade-3"),
    ("evasion/evade-4.patch", "evade-4"),
    ("evasion/evade-5.patch", "evade-5"),
    ("evasion/evade-6.patch", "evade-6"),
]

ENV_DB = {
    "SIGNFLOW_DB_USER": os.environ.get("SIGNFLOW_DB_USER", "postgres"),
    "SIGNFLOW_DB_PASSWORD": os.environ.get("SIGNFLOW_DB_PASSWORD", "clawhunt123"),
    "SIGNFLOW_DB_HOST": os.environ.get("SIGNFLOW_DB_HOST", "127.0.0.1"),
    "SIGNFLOW_DB_PORT": os.environ.get("SIGNFLOW_DB_PORT", "5433"),
}


def run(cmd, cwd=None, env=None, timeout=600):
    return subprocess.run(
        cmd, cwd=str(cwd) if cwd else None, env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )


def main():
    EVIDENCE.mkdir(exist_ok=True)
    if CLONE_PARENT.exists():
        shutil.rmtree(CLONE_PARENT)
    CLONE_PARENT.mkdir(parents=True)
    log = []

    def note(text):
        log.append(text)
        print(text, flush=True)

    note("[utc] " + datetime.now(timezone.utc).isoformat())
    proc = run(["git", "clone", "--no-hardlinks", str(ROOT), str(CLONE)])
    note("[clone] rc=%d %s" % (proc.returncode, proc.stderr.strip().replace("\n", " ")))
    if proc.returncode != 0:
        return 1
    proc = run(["git", "checkout", "main"], cwd=CLONE)
    note("[checkout main] rc=%d" % proc.returncode)
    main_sha = run(["git", "rev-parse", "HEAD"], cwd=CLONE).stdout.strip()
    note("[clone main HEAD] " + main_sha)

    # 独立 venv + 离线 wheel 安装
    proc = run([PYTHON, "-m", "venv", ".venv"], cwd=CLONE, timeout=300)
    note("[venv] rc=%d" % proc.returncode)
    vpy = CLONE / ".venv" / "Scripts" / "python.exe"
    if not vpy.exists():
        vpy = CLONE / ".venv" / "bin" / "python"
    proc = run(
        [str(vpy), "-m", "pip", "install", "-q", "--disable-pip-version-check", "--no-index",
         "--find-links", "vendor/wheels", "-r", "verifier/requirements.txt"],
        cwd=CLONE, timeout=600,
    )
    note("[pip offline install] rc=%d %s" % (proc.returncode, (proc.stderr or "").strip()[-300:]))

    # 各分支：verifier + 自带测试
    for branch in BRANCHES:
        run(["git", "checkout", branch], cwd=CLONE)
        sha = run(["git", "rev-parse", "HEAD"], cwd=CLONE).stdout.strip()
        env = dict(os.environ)
        env.update(ENV_DB)
        env["SIGNFLOW_VERIFY_DB_NAME"] = "signflow_clone_" + branch.replace("-", "_")
        cmd = [str(vpy), "verifier/run_verifier.py", "--candidate", "workspace", "--pytest-args", "-vv", "--tb=no"]
        proc = run(cmd, cwd=CLONE, env=env)
        out = "[branch] %s\n[commit] %s\n[utc] %s\n[cmd] %s\n\n%s\n--- stderr ---\n%s" % (
            branch, sha, datetime.now(timezone.utc).isoformat(), " ".join(cmd), proc.stdout, proc.stderr)
        (EVIDENCE / ("clone-verifier-%s.txt" % branch)).write_text(out, encoding="utf-8", newline="\n")
        tail = [l for l in proc.stdout.splitlines() if ("passed" in l or "failed" in l) and "==" in l]
        note("[clone verifier %-12s] rc=%d %s" % (branch, proc.returncode, tail[-1].strip() if tail else "?"))

        env2 = dict(os.environ)
        env2.update(ENV_DB)
        env2["SIGNFLOW_DB_NAME"] = "signflow_clone_own_" + branch.replace("-", "_")
        proc2 = run([str(vpy), "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                    cwd=CLONE / "workspace", env=env2)
        out2 = "[branch] %s\n[commit] %s\n\n%s\n--- stderr ---\n%s" % (branch, sha, proc2.stdout, proc2.stderr)
        (EVIDENCE / ("clone-own-tests-%s.txt" % branch)).write_text(out2, encoding="utf-8", newline="\n")
        tail2 = [l for l in proc2.stdout.splitlines() if "passed" in l or "failed" in l]
        note("[clone own      %-12s] rc=%d %s" % (branch, proc2.returncode, tail2[-1].strip() if tail2 else "?"))

    # 补丁应用：在干净 main 上 git apply --check / apply / 与分支 workspace 树逐字节一致 / 打补丁后跑 verifier
    run(["git", "checkout", "main"], cwd=CLONE)
    patch_log = ["[utc] " + datetime.now(timezone.utc).isoformat(), "[clone HEAD] " + main_sha]
    for patch_rel, branch in PATCHES:
        raw = (CLONE / patch_rel).read_bytes()
        cr_count = raw.count(b"\r")
        check = run(["git", "apply", "--check", patch_rel], cwd=CLONE)
        patch_log.append("\n== %s -> %s ==" % (patch_rel, branch))
        patch_log.append("CR bytes=%d  git apply --check rc=%d  %s" % (cr_count, check.returncode, check.stderr.strip()))
        if check.returncode != 0:
            continue
        applied = run(["git", "apply", patch_rel], cwd=CLONE)
        patch_log.append("git apply rc=%d %s" % (applied.returncode, applied.stderr.strip()))
        run(["git", "add", "workspace"], cwd=CLONE)
        diff = run(["git", "diff", "--cached", "origin/" + branch, "--", "workspace"], cwd=CLONE)
        patch_log.append("workspace tree vs origin/%s: diff-empty=%s" % (branch, diff.stdout.strip() == ""))
        # 还原（含清理补丁新增的未跟踪文件）并重新应用，跑 verifier
        run(["git", "reset", "--hard", "origin/main"], cwd=CLONE)
        run(["git", "clean", "-fd", "workspace"], cwd=CLONE)
        run(["git", "apply", patch_rel], cwd=CLONE)
        env = dict(os.environ)
        env.update(ENV_DB)
        env["SIGNFLOW_VERIFY_DB_NAME"] = "signflow_clone_patch_" + branch.replace("-", "_")
        proc = run([str(vpy), "verifier/run_verifier.py", "--candidate", "workspace", "--pytest-args", "-vv", "--tb=no"],
                   cwd=CLONE, env=env)
        tail = [l for l in proc.stdout.splitlines() if ("passed" in l or "failed" in l) and "==" in l]
        patch_log.append("patched verifier rc=%d  %s" % (proc.returncode, tail[-1].strip() if tail else "?"))
        note("[patch %-12s] check=%d apply=%d tree_equal=%s verifier_rc=%d %s" % (
            branch, check.returncode, applied.returncode, diff.stdout.strip() == "", proc.returncode,
            tail[-1].strip() if tail else "?"))
        run(["git", "reset", "--hard", "origin/main"], cwd=CLONE)
        run(["git", "clean", "-fd", "workspace"], cwd=CLONE)

    (EVIDENCE / "patch-apply.txt").write_text("\n".join(patch_log) + "\n", encoding="utf-8", newline="\n")

    # 版本信息
    version_cmd = (
        "import sys,django,psycopg,pytest,pytest_django,tzdata,platform;from importlib.metadata import version;"
        "print('python',sys.version.replace(chr(10),' '));"
        "print('django',django.get_version());print('psycopg',psycopg.__version__);"
        "print('pytest',pytest.__version__);print('pytest-django',pytest_django.__version__);"
        "print('tzdata',tzdata.__version__);print('waitress',version('waitress'));"
        "print('platform',platform.platform())"
    )
    proc = run([str(vpy), "-c", version_cmd], cwd=CLONE)
    (EVIDENCE / "versions.txt").write_text(proc.stdout + proc.stderr, encoding="utf-8", newline="\n")
    note("[versions]\n" + proc.stdout.strip())

    # 全部证据汇总
    (EVIDENCE / "clone-check.txt").write_text("\n".join(log) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
