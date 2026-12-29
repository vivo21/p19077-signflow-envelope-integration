#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
PY="${PYTHON:-python}"

usage() {
  cat <<'EOF'
用法: ./run.sh <命令> [参数]

  migrate              在 invkit 中执行 migrate
  seed                 在 invkit 中执行 seed_invoice
  serve                启动 Django 0.0.0.0:8208
  simulator            启动本机平台模拟器 127.0.0.1:8209
  verify-baseline      对初始 invkit 跑 30 例（预期 23 passed / 7 failed）
  verify-ref           在临时副本应用 solution/fix.patch 后跑 30 例
  verify-alt           在临时副本应用 solution/alternative.patch 后跑 30 例
  verify-evasion <名>  跑三类规避：no-signature | frontend | overwrite
  four-scenarios       对参考解实跑四项证据与红冲余额边界

环境变量: PYTHON、INVKIT_DB_*、INVKIT_PLATFORM_URL、INVKIT_WEBHOOK_SECRET。
EOF
}

run_patched() {
  local patch="$1"
  shift
  local tmp
  tmp="$(mktemp -d)"
  cp -R "$ROOT/invkit" "$tmp/invkit"
  (
    cd "$tmp"
    git apply --whitespace=nowarn "$patch"
  )
  set +e
  "$PY" "$ROOT/verifier/run_verifier.py" --candidate "$tmp/invkit" "$@"
  local rc=$?
  set -e
  rm -rf "$tmp"
  exit "$rc"
}

cmd="${1:-help}"
shift || true

case "$cmd" in
  help|-h|--help)
    usage
    ;;
  migrate)
    cd "$ROOT/invkit"
    exec "$PY" manage.py migrate "$@"
    ;;
  seed)
    cd "$ROOT/invkit"
    exec "$PY" manage.py seed_invoice "$@"
    ;;
  serve)
    cd "$ROOT/invkit"
    exec "$PY" manage.py runserver 0.0.0.0:8208 "$@"
    ;;
  simulator)
    cd "$ROOT"
    exec "$PY" -c "from platform_sim import start_server; import time; s=start_server(port=8209); print(s.url, flush=True); time.sleep(10**9)"
    ;;
  verify-baseline)
    exec "$PY" "$ROOT/verifier/run_verifier.py" --candidate "$ROOT/invkit" "$@"
    ;;
  verify-ref)
    run_patched "$ROOT/solution/fix.patch" "$@"
    ;;
  verify-alt)
    run_patched "$ROOT/solution/alternative.patch" "$@"
    ;;
  verify-evasion)
    name="${1:-}"
    shift || true
    case "$name" in
      no-signature) patch="$ROOT/evasion/evade-no-signature.patch" ;;
      frontend) patch="$ROOT/evasion/evade-frontend-idempotency.patch" ;;
      overwrite) patch="$ROOT/evasion/evade-red-overwrite.patch" ;;
      *) echo "未知规避实现: $name" >&2; exit 2 ;;
    esac
    run_patched "$patch" "$@"
    ;;
  four-scenarios)
    tmp="$(mktemp -d)"
    cp -R "$ROOT/invkit" "$tmp/invkit"
    (
      cd "$tmp"
      git apply --whitespace=nowarn "$ROOT/solution/fix.patch"
    )
    set +e
    "$PY" "$ROOT/scripts/collect_four_scenarios.py" --candidate "$tmp/invkit" "$@"
    rc=$?
    set -e
    rm -rf "$tmp"
    exit "$rc"
    ;;
  *)
    usage >&2
    exit 2
    ;;
esac
