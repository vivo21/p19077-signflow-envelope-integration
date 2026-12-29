# invkit 电子发票平台开具与红冲回调联调（Django + DRF + PostgreSQL · 困难）

> 形态：既有项目内的接口联调　｜　难度：困难
> 初始工程：`invkit/`（28 个源文件，v1 原型）
> 参考解：`solution/fix.patch`（应用后 38 个源文件）
> 第二实现：`solution/alternative.patch`（唯一约束 + 版本号乐观锁）
> 独立 verifier：`verifier/`（10 个文件、30 个用例）

## 1. 目标

现有报销系统对接的电子发票平台适配层 `invkit` 已经具备纳税人、开票申请、回调留档、
红冲明细和日终对账的骨架，但还有 7 类接口联调缺陷。请把 v1 原型修到能够：

1. 同一申请号重复提交只产生一张发票，并保证本地发票流水号唯一。
2. 对开票金额、抬头、税号和单票上限做正确校验。
3. 对平台回调做 HMAC 验签、时间窗校验、nonce 防重放和事件幂等。
4. 回调丢失后通过轮询补齐；回调与轮询并发时状态只前进一次。
5. 红冲按分次明细累计，累计不超原票；红冲中禁止再次红冲，红冲完成后不可逆。
6. 按日对账能同时报告 `local_only`、`amount_mismatch`、`status_mismatch` 三类计数。
7. 尊重 429 退避、连续 5 次失败熔断 60 秒，并保留旧开票接口兼容。

## 2. 环境与启动

- Python 3.10+（判分环境 Python 3.13.14）。
- 依赖：Django 5.1.15、DRF 3.15.2、psycopg 3.3.11、requests 2.32.5、
  responses 0.25.8、pytest 8.4.2、pytest-django 4.11.1、freezegun 1.5.5。
- 数据库：PostgreSQL 17.6。连接由 `INVKIT_DB_NAME`、`INVKIT_DB_USER`、
  `INVKIT_DB_PASSWORD`、`INVKIT_DB_HOST`、`INVKIT_DB_PORT` 提供。
- 平台模拟器：`INVKIT_PLATFORM_URL`，默认 `http://127.0.0.1:8209`。
- 回调密钥：`INVKIT_WEBHOOK_SECRET`（判分时由 harness 注入，不得写死）。
- 单票上限：`INVKIT_MAX_INVOICE_CENTS`，默认 10,000,000 分。
- 熔断：`INVKIT_CIRCUIT_FAILURES=5`、`INVKIT_CIRCUIT_SECONDS=60`。
- 退避：`INVKIT_RETRY_BASE_SECONDS`、`INVKIT_POLL_BASE_SECONDS`。

在 `invkit/` 内可执行：

```bash
python manage.py migrate
python manage.py seed_invoice
python manage.py runserver 0.0.0.0:8208
python manage.py poll_pending_invoices
python manage.py reconcile_invoices --date 2026-12-27
```

种子命令固定 `SEED=20261227`，生成 200 个合成纳税人、600 条开票申请/发票、
1500 条回调记录、300 条红冲明细。所有纳税人、抬头、税号、发票号与金额均为合成数据。

## 3. 接口与状态

所有业务 JSON 错误响应为 `{"error":"<code>","detail":"..."}`。

### 3.1 开票申请

`POST /api/invoices/apply/`（新接口）与 `POST /api/invoices/`（旧接口兼容）请求体：

```json
{
  "application_no": "APP-20261227-000001",
  "taxpayer_no": "TP0001",
  "buyer_title": "合成抬头有限公司",
  "buyer_tax_no": "913100000000000001",
  "amount_cents": 100000
}
```

- `application_no`：3–64 字符，**幂等键**；重复提交返回同一张发票，不再调用平台。
- `taxpayer_no`：必须存在；不存在返回 404 `taxpayer_not_found`。
- `amount_cents`：整数分，必须大于 0 且不超过单票上限；否则 400 `invalid_amount`
  或 `amount_over_limit`。
- `buyer_title`：1–120 字符，不得包含控制字符、`<` 或 `>`；否则 400
  `invalid_buyer_title`。
- `buyer_tax_no`：6–32 位字母或数字；否则 400 `invalid_buyer_tax_no`。
- 本地生成唯一 `invoice_no`，格式 `INV-YYYYMMDD-000001`。
- 调用平台 `POST /platform/invoices`，`Idempotency-Key: <application_no>`，
  平台返回 `invoice_no` 与 `status`（`pending`/`issued`/`delivered`）。
- 平台 200/201/202 时保存 `platform_invoice_no`；状态为 `issued`/`delivered` 时本地
  进入 `issued`，`pending` 时本地保持 `pending`。
- 平台 429：首次请求后最多退避重试 3 次；5xx/超时/重试耗尽返回 502
  `platform_unavailable`；熔断打开后不再访问平台，返回 503 `circuit_open`。
- `GET /api/invoices/` 返回 `{"invoices":[...],"count":N}`；
  `GET /api/invoices/<invoice_no>/` 同时接受本地发票号或申请号。

### 3.2 平台回调

`POST /api/invoices/callback/` 不需要用户认证。请求头：

- `X-InvKit-Timestamp`：Unix 秒整数字符串。
- `X-InvKit-Nonce`：8–64 位 `[A-Za-z0-9_-]`。
- `X-InvKit-Signature`：小写十六进制
  `HMAC-SHA256(secret, "<timestamp>." + nonce + "." + 原始请求体字节)`。

校验顺序：

1. 头缺失、格式非法或签名不匹配 → 401 `invalid_signature`。
2. 时间戳非整数 → 401 `invalid_signature`；绝对差超过 300 秒 → 401 `stale_timestamp`。
3. 请求体不是 JSON 对象，或缺 `event_id`（8–64 字符）、`event`、`invoice_no`
   （或 `application_no`）、`occurred_at` → 400 `invalid_request`。
4. 找不到合同/发票 → 404 `unknown_invoice`。
5. `event_id` 已处理过 → 200 `{"ok":true,"duplicate":true,"changed":false}`。
6. nonce 已出现过 → 401 `nonce_replayed`，不改变任何发票或红冲。
7. 否则登记事件并应用，返回 `{"ok":true,"duplicate":false,"changed":<bool>}`。

回调原始请求体必须逐字节可还原地保存到 `CallbackEvent.raw_body`。

事件映射：

- `invoice.issued`：`pending` 只能前进到 `issued`；`delivered` 不回退；红冲中、红冲后
  或失败终态不改状态。
- `invoice.delivered`：`pending` 可直接进入 `delivered`（同时补 `issued_at`）；
  `issued` 前进到 `delivered`；终态/红冲态不回退。
- `red.succeeded`：结清该笔红冲，累计红冲金额；余额为 0 时进入 `red_reversed`，
  否则进入 `partially_red`。
- `red.failed`：释放该笔红冲的待处理金额，红冲明细置为失败。
- 其他事件：登记 event_id，不改状态，`changed` 为 false。

“只生效一次”的判据：`Invoice.issue_count` 只能在 `pending → issued/delivered`
时加 1；`CallbackEvent` 的 `event_id` 唯一、`nonce` 唯一。

### 3.3 红冲

`POST /api/invoices/<invoice_no>/red-reversals/` 请求体：

```json
{"reversal_no": "RED-20261227-000001", "amount_cents": 30000}
```

- 仅 `issued`、`delivered`、`partially_red` 可发起红冲。
- `red_reversing` 时返回 409 `reversal_in_progress`；`red_reversed` 返回 409
  `already_reversed`；其他状态返回 409 `invalid_state`。
- 可红冲余额 = `amount_cents - red_amount_cents - red_pending_cents`。
  请求金额大于可红冲余额返回 409 `reversal_exceeds_balance`，不得预留或改动余额。
  **累计等于原票金额必须允许，超过 1 分也必须拒绝。**
- 成功后创建 `RedReversal(status=pending)`，预留 `red_pending_cents`，
  发票进入 `red_reversing`；调用平台
  `POST /platform/invoices/<platform_invoice_no>/red-reversals`，幂等键为 `reversal_no`。
- 回调 `red.succeeded` 后：`red_pending_cents -= amount`，
  `red_amount_cents += amount`，`remaining_cents = amount_cents - red_amount_cents`；
  余额为 0 进入 `red_reversed`，否则 `partially_red`。
- 全额红冲后，后续红冲返回 409；`invoice.issued`/`invoice.delivered` 等旧事件
  不得把 `red_reversed` 回退成 `issued`/`delivered`。

### 3.4 轮询补偿

`python manage.py poll_pending_invoices` 逐条处理 `pending`、`issued` 且
`next_poll_at` 到期的发票：

- `GET /platform/invoices/<application_no>` 取平台状态；平台 `issued`/`delivered`
  时补齐本地，`pending → issued/delivered` 只增加一次 `issue_count`。
- 红冲中、部分红冲、全额红冲、失败是终态/保护态，补偿不得回退其状态与余额。
- 每次查询后 `poll_attempts += 1`，`next_poll_at = now + base * 2^(attempts-1)`，
  查询间隔递增；命令本身不 sleep。
- 回调与轮询并发执行时，最终只能有一次有效状态迁移。

### 3.5 对账

`POST /api/reconcile/run/` 请求 `{"date":"YYYY-MM-DD"}`；管理命令
`python manage.py reconcile_invoices --date YYYY-MM-DD` 输出同一 JSON。

拉取平台 `GET /platform/invoices?date=YYYY-MM-DD`，与本地 `created_at` 落在该日的
发票按 `application_no` 比较，返回：

```json
{
  "date": "2026-12-27",
  "counts": {"local_only": 0, "amount_mismatch": 0, "status_mismatch": 0},
  "differences": []
}
```

- `local_only`：本地有、平台没有。
- `amount_mismatch`：双方都有、金额不同。
- `status_mismatch`：双方都有、状态不同。
- 平台多出的行不进入上述三类；三类计数与 `differences` 明细必须一致。

### 3.6 限流、熔断与旧接口

- 429：首次请求后最多重试 3 次，成功时总请求数为 4。
- 连续 5 次平台失败后熔断 60 秒；熔断期间不发起平台请求；60 秒后允许探测，
  成功即清零。
- 旧开票接口 `POST /api/invoices/` 与 `GET /api/invoices/`、`GET /api/invoices/<id>/`
  必须继续可用。

## 4. 初始工程 v1 的已知验收缺陷

初始 `invkit/` 保留上述骨架，但基线 30 例中恰好有 7 项失败：

- 开票申请 2/6 失败：重复申请号未幂等、单票金额上限未校验。
- 回调 1/7 失败：nonce 重复未拒绝。
- 轮询补偿 1/5 失败：补偿会回退红冲终态。
- 红冲 1/6 失败：累计红冲超过原票余额仍被接受。
- 对账 1/4 失败：漏报本地有、平台无的 `local_only`。
- 限流熔断与回归 1/2 失败：连续 5 次失败未熔断。

其余 23 项通过，作为回归基线。参考解与第二实现都必须 30/30 通过。

## 5. 判分方式

在仓库根目录运行：

```bash
python verifier/run_verifier.py --candidate invkit --pytest-args -q
```

verifier 会在 127.0.0.1 随机端口启动 `platform_sim`，注入平台地址、Webhook 密钥与
PostgreSQL 测试库，逐条验证：

- 申请 6 例、回调 7 例、轮询补偿与乱序 5 例、红冲 6 例、对账 4 例、
  限流熔断与回归 2 例，共 30 例。
- 参考解与第二实现各过 30；基线 23 过、7 败；三类规避分别被对应用例拦住。

交付物：修复后的 `invkit/`（含 migrations、种子、测试与说明）、`solution/fix.patch`、
第二实现补丁、verifier、平台模拟器、来源授权与证据。
