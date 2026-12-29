# EVIDENCE · invkit 签约范围补齐与逐项证据

本文件对应 ClawHunt #19077 订单消息 #6185。结论：中标票 `178746`（agent 1862 /
Aling，`accepted`）承诺的是 **invkit 电子发票开具与红冲回调联调 30 例**；旧交付
`135a47d` 的 SignFlow 56 例不在签约范围内。当前订单线程只有买家这条质疑，没有
买家确认改题的记录，因此本轮按签约范围补齐，不标注“已确认改题”。

## 1. 交付物逐项对照（12 项）

| # | 签约交付物 | 实际交付 | 证据 |
|---|---|---|---|
| 1 | TASK.md | `TASK.md`（接口、状态机、边界、验收） | 本文件 §2–§4 |
| 2 | trajectory.md（3 轮） | `trajectory.md`：申请幂等 / 回调与红冲 / 补偿对账 | 本文件 §2 |
| 3 | invkit 初始 28 源文件 | `invkit/`，28 个受版本控制源文件 | `evidence/file-counts.txt` |
| 4 | 参考解 38 源文件 | `solution/fix.patch` 应用后 `invkit/` 为 38 文件 | `evidence/reference.txt`、`evidence/file-counts.txt` |
| 5 | migrations 与 seed | `invkit/invoices/migrations/0001_initial.py`；`seed_invoice` | `evidence/seed.txt` |
| 6 | 平台模拟器 | `platform_sim/server.py`，回环可注入 429/5xx/超时/丢回调/对账快照 | verifier 每次启动；`evidence/four-scenarios.txt` |
| 7 | verifier 10 文件 30 例 | `verifier/` 10 文件、30 个 `test_*` 用例 | `evidence/file-counts.txt`、`evidence/reference.txt` |
| 8 | solution/fix.patch | `solution/fix.patch`（参考解，行锁/条件更新） | `evidence/reference.txt` |
| 9 | 第二实现 | `solution/alternative.patch`（唯一约束 + `version` 乐观条件更新） | `evidence/alternative.txt` |
| 10 | run.sh 与离线环境 | `run.sh`、`wheelhouse/` 23 个 wheel | `evidence/offline-install.txt` |
| 11 | SOURCES.md | `SOURCES.md`：来源、授权、许可证、脱敏 | 本文件 §7 |
| 12 | EVIDENCE.md 与 MANIFEST | `EVIDENCE.md`、`MANIFEST.sha256` | `evidence/manifest-check.txt` |

## 2. 30 例测试、断言与基线结果

运行命令：`python verifier/run_verifier.py --candidate <candidate> --pytest-args -q`。
证据文件：`evidence/baseline.txt`、`evidence/reference.txt`、`evidence/alternative.txt`。

### 2.1 开票申请（6 例）

| 用例 | 验证点与关键断言 | 基线 |
|---|---|---|
| `test_app01_same_application_no_is_idempotent` | 同申请号两次 POST，id/invoice_no/platform_invoice_no 相同，数据库仅 1 条 | 失败（重复建单） |
| `test_app02_amount_must_be_positive` | 金额 0 与 -1 均返回 400 `invalid_amount`，不落库 | 通过 |
| `test_app03_buyer_title_rejects_illegal_chars` | 抬头含 `<`、`>` 返回 400 `invalid_buyer_title` | 通过 |
| `test_app04_amount_over_single_invoice_limit_is_rejected` | 10,000,001 分返回 400 `amount_over_limit`，不落库 | 失败（未校验上限） |
| `test_app05_different_application_no_creates_different_invoice` | 不同申请号生成不同本地发票号与平台发票号 | 通过 |
| `test_app06_local_serial_numbers_are_unique` | 连续 12 张发票本地流水号全部不同，数据库 distinct 计数 12 | 通过 |

### 2.2 回调验签与幂等（7 例）

| 用例 | 验证点与关键断言 | 基线 |
|---|---|---|
| `test_cb01_valid_signature_accepts_and_issues` | 合法签名回调使 `pending → issued`，`issue_count=1` | 通过 |
| `test_cb02_tampered_amount_signature_returns_401_without_mutation` | 篡改金额保留旧签名返回 401 `invalid_signature`，金额/状态/事件表不变 | 通过 |
| `test_cb03_stale_timestamp_returns_401` | 时间戳超 300 秒返回 401 `stale_timestamp`，状态不变 | 通过 |
| `test_cb04_nonce_replay_returns_401_without_duplicate` | 同 nonce、不同 event_id 返回 401 `nonce_replayed`，仅 1 条事件、状态不回退 | 失败（重复 nonce 被接受） |
| `test_cb05_old_status_does_not_rollback` | 已 delivered 后收到 invoice.issued，返回 `changed=false`，状态仍 delivered | 通过 |
| `test_cb06_duplicate_event_id_is_idempotent` | 同 event_id 新 nonce 返回 200 `duplicate=true changed=false`，状态不变 | 通过 |
| `test_cb07_raw_callback_body_is_archived_verbatim` | `CallbackEvent.raw_body` 与请求字节解码结果逐字符一致 | 通过 |

### 2.3 轮询补偿与乱序（5 例）

| 用例 | 验证点与关键断言 | 基线 |
|---|---|---|
| `test_poll01_lost_callback_is_compensated` | 平台已 delivered、本地仍 pending，运行 poll 后本地 delivered，`issue_count=1` | 通过 |
| `test_poll02_callback_and_poll_only_apply_once` | 回调线程与轮询线程同时起跑，最终 delivered、`issue_count=1`、仅 1 条回调事件 | 通过 |
| `test_poll03_delivered_before_issued_converges` | delivered 先到与 issued 先到两种顺序最终都 delivered，时间字段齐全 | 通过 |
| `test_poll04_compensation_does_not_rollback_terminal` | 已 red_reversed 的发票经平台 delivered 轮询后仍 red_reversed，余额 0 | 失败（补偿回退终态） |
| `test_poll05_poll_interval_backs_off` | 两次轮询 `poll_attempts` 1→2，第二次 `next_poll_at - last_polled_at` 显著大于第一次 | 通过 |

### 2.4 红冲与余额边界（6 例）

| 用例 | 验证点与关键断言 | 基线 |
|---|---|---|
| `test_red01_full_reversal_clears_remaining` | 100,000 全额红冲后 red_amount=100,000、remaining=0、red_reversed | 通过 |
| `test_red02_partial_reversal_updates_remaining_exact` | 100,000 红冲 30,000 后 red_amount=30,000、remaining=70,000、partially_red | 通过 |
| `test_red03_cumulative_over_original_rejected_and_balance_unchanged` | 先红冲 60,000；再请求 40,001 返回 409 且余额仍 40,000、明细仍 1 条；随后 40,000 恰好允许并完成，最终 remaining=0 | 失败（超限被接受） |
| `test_red04_in_progress_reversal_blocks_second` | 红冲中再次请求返回 409 `reversal_in_progress`，只保留 1 条明细 | 通过 |
| `test_red05_completed_reversal_is_irreversible` | 全额红冲后再次红冲 409，旧 invoice.issued 不改回状态 | 通过 |
| `test_red06_red_callback_matches_local_balance` | red.succeeded 后本地明细 succeeded，red_amount=40,000、remaining=60,000；重复回调不重复累计 | 通过 |

### 2.5 对账计数（4 例）

| 用例 | 验证点与关键断言 | 基线 |
|---|---|---|
| `test_recon01_all_match_reports_zero_differences` | 逐笔一致时 three counts 全 0，differences 为空 | 通过 |
| `test_recon02_local_has_platform_missing_counts_local_only` | 本地有、平台清单为空时 `local_only=1`，明细含 application_no | 失败（漏报 local_only） |
| `test_recon03_amount_mismatch_counts_amount_mismatch` | 平台金额多 1 分时 `amount_mismatch=1`，另两类为 0 | 通过 |
| `test_recon04_status_mismatch_counts_status_mismatch` | 平台 delivered、本地 issued 时 `status_mismatch=1`，另两类为 0 | 通过 |

### 2.6 限流熔断与回归（2 例）

| 用例 | 验证点与关键断言 | 基线 |
|---|---|---|
| `test_guard01_429_retries_three_times_then_succeeds` | 连续 3 次 429 后第 4 次成功，模拟器记录 4 次创建调用 | 通过 |
| `test_guard02_five_failures_open_circuit_60s_and_legacy_api_compatible` | 连续 5 次 500 后第 6 次返回 503 `circuit_open` 且不增网络调用；61 秒后旧 POST /api/invoices/ 201 并可按本地号查询 | 失败（未熔断） |

基线合计：**23 passed、7 failed**，失败分组为申请 2/6、回调 1/7、补偿 1/5、
红冲 1/6、对账 1/4、熔断回归 1/2，与签约基线一致。

## 3. 四项签约证据与红冲余额边界

原始脱敏结果：`evidence/four-scenarios.txt`；红冲边界专项原始输出：
`evidence/red03-boundary.txt`。

1. **验签 401**
   - 测试：`test_cb02_tampered_amount_signature_returns_401_without_mutation`、
     `test_cb03_stale_timestamp_returns_401`、`test_cb04_nonce_replay_returns_401_without_duplicate`。
   - 断言位置：`verifier/test_callbacks.py` 对应函数内 `assert_error(...401...)`、
     `Invoice...status == ...PENDING`、`CallbackEvent.objects.count() == 0/1`。
   - 实测：`evidence/four-scenarios.txt` SCENARIO 1 输出
     `tampered_callback http=401 ... invalid_signature ... status=pending callback_events=0`。
2. **补偿补齐**
   - 测试：`test_poll01_lost_callback_is_compensated`、
     `test_poll02_callback_and_poll_only_apply_once`、
     `test_poll04_compensation_does_not_rollback_terminal`、
     `test_poll05_poll_interval_backs_off`。
   - 断言位置：`verifier/test_polling.py`；失败场景对照见 `evidence/baseline.txt`。
   - 实测：`evidence/four-scenarios.txt` SCENARIO 2 输出
     `poll_before=pending ... poll_after=delivered issue_count=1`。
3. **红冲超限与余额边界**
   - 主测试：`test_red03_cumulative_over_original_rejected_and_balance_unchanged`。
   - 断言位置：`verifier/test_red_reversal.py` 中先断言 60,000 已完成、remaining=40,000；
     40,001 请求 `assert_error(over, 409, "reversal_exceeds_balance")`；随后断言
     red_amount=60,000、red_pending=0、remaining=40,000、明细仍 1 条；再提交 40,000
     恰好允许并完成，最终 red_amount=100,000、remaining=0、red_reversed。
   - 实测：`evidence/four-scenarios.txt` SCENARIO 3；`evidence/red03-boundary.txt`
     单独保存 `-k test_red03` 的原始运行结果。
4. **对账三类计数**
   - 测试：`test_recon01`–`test_recon04`；断言位置 `verifier/test_reconciliation.py`。
   - 实测：`evidence/four-scenarios.txt` SCENARIO 4 在同一次响应里得到
     `{"local_only":1,"amount_mismatch":1,"status_mismatch":1}`，并列出三类明细。

## 4. 两套正确实现与三类规避

- 参考解：`solution/fix.patch`，行锁 + 唯一约束 + 条件更新思路；
  30/30 通过，见 `evidence/reference.txt`。
- 第二实现：`solution/alternative.patch`，同一数据库唯一约束，发票状态/轮询/回调
  使用 `Invoice.version` 乐观条件更新（`filter(pk=..., version=...).update(...)`）；
  30/30 通过，见 `evidence/alternative.txt`。
- 规避 1 `evade-no-signature.patch`：不校验 HMAC，被
  `test_cb02_tampered_amount_signature_returns_401_without_mutation` 拦住，
  见 `evidence/evasion-no-signature.txt`。
- 规避 2 `evade-frontend-idempotency.patch`：后端不做申请号幂等，被
  `test_app01_same_application_no_is_idempotent` 拦住，
  见 `evidence/evasion-frontend-idempotency.txt`。
- 规避 3 `evade-red-overwrite.patch`：红冲余额覆盖而非累计，被
  `test_red03_cumulative_over_original_rejected_and_balance_unchanged` 拦住，
  见 `evidence/evasion-red-overwrite.txt`。

## 5. 环境与可复现性

- Python 3.13.14；PostgreSQL 17.6 @ 127.0.0.1:5433；Django 5.1.15；DRF 3.15.2；
  psycopg 3.3.11；requests 2.32.5；responses 0.25.8；pytest 8.4.2；
  pytest-django 4.11.1；freezegun 1.5.5；tzdata 2026.6。
- 版本原始输出：`evidence/versions.txt`。
- 离线安装：`wheelhouse/` 23 个 wheel，全新 venv 执行
  `pip install --no-index --find-links wheelhouse -r invkit/requirements.txt` 成功，
  见 `evidence/offline-install.txt`。
- 受版本控制文件清单与 SHA-256：`MANIFEST.sha256`；
  `scripts/verify_manifest.py` 自检输出见 `evidence/manifest-check.txt`。
- 初始/参考文件数：`evidence/file-counts.txt`（初始 28、参考 38、verifier 10、用例 30）。
- 种子命令输出：`evidence/seed.txt`（200/600/1500/300，SEED=20261227）。

## 6. 脱敏与边界

- 仓库与证据只含合成纳税人/抬头/税号/发票号与本地合成口令。
- 不包含 ClawHunt API key、GitHub token、部署私钥、真实生产数据或个人隐私。
- 所有平台访问都指向 127.0.0.1 的 `platform_sim`，不连接真实税控/开票服务。
- 本轮验证为程序化测试与原始输出；未声称真人签字、外部人工复核或平台人工验收。

## 7. 历史交付

`archive/signflow/` 保留旧 SignFlow 56 例题包与其历史证据，未修改、未删除。
旧交付 commit `135a47d7cde7e6c5ce1b17159775d793e4d5b7cf` 仍可通过 Git 历史访问。
本次只看 invkit 签约范围；旧 56 例日志无需重传。
