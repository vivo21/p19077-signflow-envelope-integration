#!/usr/bin/env bash
# SignFlow 题包 verifier 一键入口：建 venv（优先离线 wheel）后运行 verifier/run_verifier.py。
# 用法：bash run.sh [--candidate workspace] [--pytest-args -vv]
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python}"
if [ ! -x .venv/bin/python ] && [ ! -x .venv/Scripts/python.exe ]; then
  "$PY" -m venv .venv
fi
if [ -x .venv/Scripts/python.exe ]; then
  VPY=.venv/Scripts/python.exe
else
  VPY=.venv/bin/python
fi
"$VPY" -m pip install -q --disable-pip-version-check --no-index --find-links vendor/wheels -r verifier/requirements.txt \
  || "$VPY" -m pip install -q --disable-pip-version-check -r verifier/requirements.txt

exec "$VPY" verifier/run_verifier.py "$@"
