# SignFlow 签约台 · 接口联调任务（Django + PostgreSQL · 困难）

> 形态：既有项目内的接口联调　｜　难度：困难　｜　本题包包含：任务说明（本文件）、初始 workspace（`workspace/`，git 分支 `main`）、参考解（分支 `solution-ref` → `solution/reference.patch`）、另一套正确实现（分支 `alt-ref` → `solution/alternative.patch`）、规避实现（分支 `evade-1..6` → `evasion/evade-*.patch`）、独立 verifier（`verifier/`）。

## 1. 你的工作区

`workspace/` 是 SignFlow 签约台 v1 的完整可运行工程（Django 5.1 + PostgreSQL）。请**只修改 `workspace/` 下的文件**；`verifier/` 不属于你的工作区，判分使用客户侧的独立副本。

环境：

- Python 3.10+（判分环境 Python 3.13）；依赖见 `workspace/requirements.txt`（Django 5.1.15、psycopg 3.3.11、tzdata、waitress）。
- 数据库必须是 PostgreSQL；连接参数由环境变量提供，均有默认值：`SIGNFLOW_DB_NAME`（默认 `signflow`）、`SIGNFLOW_DB_USER`（默认 `signflow`）、`SIGNFLOW_DB_PASSWORD`（默认 `signflow_dev`）、`SIGNFLOW_DB_HOST`（默认 `127.0.0.1`）、`SIGNFLOW_DB_PORT`（默认 `5432`）。`workspace/docker-compose.yml` 可按默认值起一个本地库。
- 在 `workspace/` 内执行：`python manage.py migrate`、`python manage.py seed_demo`、`python -m pytest`（既有测试）、`python manage.py runserver 0.0.0.0:8000`。
- 外部签章服务 **InkSeal** 的接口契约见 `workspace/docs/inkseal-openapi.md`。它的地址与凭据同样来自环境变量：
  - `SIGNFLOW_INKSEAL_URL`：服务基地址，如 `http://127.0.0.1:8901`（无尾斜杠）
  - `SIGNFLOW_INKSEAL_CLIENT_ID` / `SIGNFLOW_INKSEAL_CLIENT_SECRET`：OAuth 客户端凭据
  - `SIGNFLOW_INKSEAL_WEBHOOK_SECRET`：回调验签密钥
  - `SIGNFLOW_INKSEAL_TIMEOUT`：单次 provider 请求超时秒数（浮点，默认 5）
  - 判分时这些变量由 harness 注入，**不得写死在代码里**。

## 2. 现状（v1，即初始 workspace 的行为）

身份：所有 `/api/...` 业务请求带请求头 `X-User-Id`（整数用户 id）。缺失、非整数或用户不存在一律 `401 {"error":"unauthorized"}`。`User.role` 取 `legal`（法务）或 `viewer`（只读）。

已上线端点：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/contracts/` | 合同列表；可选 `?status=draft\|sent\|signed\|declined\|voided`；按 `id` 升序；返回 `{"contracts":[...],"count":N}` |
| GET | `/api/contracts/<id>/` | 合同详情；不存在 `404 {"error":"not_found"}` |
| POST | `/api/contracts/` | 新建合同（`legal` 可写）；成功 `201` 返回合同对象 |
| DELETE | `/api/contracts/<id>/` | 删除合同（`legal` 可写）；仅 `draft` 可删；成功 `204` 空 body，非 `draft` 返回 `409 {"error":"invalid_state"}` |
| POST | `/api/contracts/<id>/submit/` | v1 是本地桩：仅 `draft` 可提交，直接把 `status` 改成 `sent`（不调用任何外部服务） |

合同对象（v1 字段）：

```
{
  "id": int, "code": str, "title": str, "counterparty": str, "status": str,
  "due_at": ISO8601, "created_at": ISO8601, "updated_at": ISO8601,
  "document_name": str, "document_sha256": 64 位小写十六进制, "document_size": int,
  "signers": [ {"id": int, "name": str, "email": str, "order": int}, ... ]   // 按 order, id 升序
}
```

新建合同请求体（JSON 对象）：

```
{
  "code": "HT-2027-0001",            // 3–32 字符，正则 ^[A-Za-z0-9_-]{3,32}$，全库唯一
  "title": "…",                      // 1–120 字符
  "counterparty": "…",               // 1–120 字符
  "due_at": "2027-01-15T08:00:00+08:00",   // 带时区的 ISO 8601，且必须晚于当前时间
  "document_name": "contract.pdf",   // 1–120 字符，不得含 / 或 \，扩展名必须是 .pdf 或 .txt
  "document_base64": "…",            // 标准 base64；解码后 1–262144 字节，服务端落库存字节并算 sha256
  "signers": [ {"name": "…", "email": "a@b.cn", "order": 1}, … ]  // 1–5 项，name 1–60，email 形如 x@y.z
}
```

`signers` 数组的请求顺序任意；`order` 必须恰好构成 `1..N`（每个整数一次）。`due_at`、`created_at`、`updated_at` 以及本任务新增的时间字段，输出均为带时区的 ISO 8601（`Z` 或 `+00:00` 均可，判分按其瞬时值解析）。

错误响应一律是 JSON 对象 `{"error":"<code>"}`（允许带额外字段），HTTP 状态码见下表：

| 场景 | HTTP | error |
|---|---|---|
| 缺失/非法 `X-User-Id` | 401 | `unauthorized` |
| 已认证但角色无权 | 403 | `forbidden` |
| 合同不存在 | 404 | `not_found` |
| 请求体不是合法 JSON 对象（新建合同） | 400 | `invalid_json` |
| `code` 非法 | 400 | `invalid_code` |
| `code` 已存在 | 409 | `code_exists` |
| `title` 非法 | 400 | `invalid_title` |
| `counterparty` 非法 | 400 | `invalid_counterparty` |
| `due_at` 非法或已过期 | 400 | `invalid_due_at` |
| `document_name` / `document_base64` 非法 | 400 | `invalid_document` |
| `signers` 非法 | 400 | `invalid_signers` |
| 列表 `status` 过滤值非法 | 400 | `invalid_status` |
| 当前状态不允许该操作（提交非 draft、删除非 draft） | 409 | `invalid_state` |
| provider 在重试后仍不可用（网络错误/超时/5xx/429 次数用尽） | 502 | `provider_unavailable` |
| 刷新 token 重放后仍 401 | 502 | `provider_auth_failed` |
| provider 返回其他 4xx（如 422 校验失败） | 502 | `provider_rejected` |
| 签署文档未就绪（非 signed / 无信封 / provider 404 或 409） | 409 | `document_not_ready` |
| 签署文档校验和与响应体不符 | 502 | `document_checksum_mismatch` |
| 合同尚未提交（sync） | 409 | `not_submitted` |
| sync 时 provider 查无此信封 | 409 | `envelope_not_found` |
| 回调验签失败/头部缺失或时间戳格式非法 | 401 | `invalid_signature` |
| 回调时间戳超出窗口 | 401 | `stale_timestamp` |
| 回调请求体非法（非 JSON 对象或缺必填字段） | 400 | `invalid_request` |
| 回调的 `envelope_id` 找不到合同 | 404 | `unknown_envelope` |

## 3. 接口联调需求（最终口径）

### C1 provider 访问令牌（跨进程持久缓存 + 401 重放）

- 通过 `POST {SIGNFLOW_INKSEAL_URL}/openapi/token` 以 `grant_type=client_credentials` 取 `access_token`（请求/响应字段见 `workspace/docs/inkseal-openapi.md`）。所有 provider 业务调用带 `Authorization: Bearer <access_token>`。
- 令牌必须**持久化缓存**（存 PostgreSQL 或等效的跨进程共享存储）：同一有效令牌被所有请求、所有进程（runserver/每个 worker、以及管理命令）复用；不得每次调用都去换 token。
- 令牌剩余有效期不足 60 秒（即 `now + 60 >= expires_at`）或已被判失效时，重新获取。
- provider 业务调用返回 `401`：立即换一枚新 token，并用**同一个业务请求**（创建信封时含同一个 `Idempotency-Key`）重放一次；重放仍 `401` → 终止并返回 `502 {"error":"provider_auth_failed"}`，不得无限循环。
- `client_secret`、`access_token` 不得出现在任何 API 响应体或管理命令输出中。

### C2 发起签署（`POST /api/contracts/<id>/submit/`）

- 权限与状态：仅 `legal`（`viewer` → 403）；合同不存在 → 404；仅 `draft` 可提交，否则 `409 {"error":"invalid_state"}` 且**不得调用 provider**。
- 提交时调用 `POST {base}/openapi/v1/envelopes`，带 `Idempotency-Key` 请求头与如下 JSON：

```
{
  "reference": "<contract.code>",
  "subject": "<contract.title>",
  "expires_at": "<contract.due_at 的带时区 ISO 8601，Z 或 +00:00 均可>",
  "document": {"filename": "<contract.document_name>", "size": <document_size>, "sha256": "<document_sha256>"},
  "signers": [ {"name": "...", "email": "...", "order": 1}, ... ]   // 按 order 升序
}
```

- `Idempotency-Key`：8–128 个可见 ASCII 字符，**每个合同一个稳定键**，不同合同不同键；**在第一次创建尝试之前持久化**，此后该合同的所有重试（含本次调用内的重试、以及调用失败后用户再次 submit）都必须复用同一个键。不得每次请求/每次重试现造新键。
- 重试策略（对 C2/C3/C4 中所有 provider 业务调用均适用）：一次“逻辑调用”最多 3 次尝试（首次 + 最多 2 次重试）。可重试情形：网络错误、超时、HTTP 429、500、502、503、504。
  - 429：按响应头 `Retry-After` 的整数秒等待后再试（缺失或非法则等 0.5 秒）。
  - 其余可重试情形：间隔 0.2 秒后重试。
  - 401 由 C1 的「换 token 重放一次」处理，不计入重试次数，也不额外等待。
  - 其他 4xx（如 422）不重试，直接按 502 映射（`provider_rejected`）。
- provider 成功（`201` 首次创建，或 `200` 幂等重放）后：合同 `status` 置 `sent`，写入 provider 返回的 `envelope_id`，`submitted_at` 置当前服务器时间；返回 `200` 与合同对象（新增字段见 C5）。
- 重试全部失败：合同**保持 `draft`**（`envelope_id` 仍为 `null`），已持久化的幂等键保留供后续重试使用；返回 `502 {"error":"provider_unavailable"}`（或 `provider_auth_failed` / `provider_rejected`）。

### C3 provider 回调（`POST /api/webhooks/inkseal/`）

- 不需要 `X-User-Id`；CSRF 不受限。请求头：
  - `X-InkSeal-Timestamp`：Unix 秒（整数字符串）
  - `X-InkSeal-Signature`：小写十六进制 `HMAC-SHA256(SIGNFLOW_INKSEAL_WEBHOOK_SECRET, "<timestamp>." + 原始请求体字节)`
- 校验顺序与结果：
  1. 头部缺失、签名格式非法或签名不匹配 → `401 {"error":"invalid_signature"}`。
  2. 时间戳非整数 → `401 {"error":"invalid_signature"}`；与服务器当前时间相差**超过 300 秒** → `401 {"error":"stale_timestamp"}`。
  3. 请求体不是 JSON 对象，或缺 `event_id`（字符串，8–64 字符）、`event`（字符串，**长度不限**，可为任意字符串）、`envelope_id`（字符串）、`occurred_at`（带时区 ISO 8601 字符串）→ `400 {"error":"invalid_request"}`。
  4. `envelope_id` 找不到任何合同 → `404 {"error":"unknown_envelope"}`（不登记该事件）。
  5. 该 `event_id` 已处理过（无论载荷是否相同）→ `200 {"ok":true,"duplicate":true,"changed":false}`，不改变任何合同字段。
  6. 否则登记 `event_id`（持久化）并按下面规则应用事件，返回 `200 {"ok":true,"duplicate":false,"changed":<bool>}`。
- 事件到状态映射：`envelope.sent`→`sent`、`envelope.signed`→`signed`、`envelope.declined`→`declined`、`envelope.voided`→`voided`。其他 `event` 值：登记 `event_id` 但不改状态（`changed:false`）。
- 状态机规则（必须严格实现）：
  - `signed`、`declined`、`voided` 是**终态**：合同进入终态后，任何后续回调（包括更晚 `occurred_at` 的）都不再改变 `status` 与 `signed_at`/`declined_at`/`voided_at`（`changed:false`）。
  - 乱序保护：比较事件 `occurred_at` 与合同当前 `last_event_at`（最近一次被接受事件的 `occurred_at`）。若 `occurred_at < last_event_at`，该旧事件只登记不改状态（`changed:false`）；`occurred_at >= last_event_at` 才可应用，并把 `last_event_at` 置为 `occurred_at`。
  - 非终态下进入 `signed` 时 `signed_at = occurred_at`；进入 `declined` 时 `declined_at = occurred_at`；进入 `voided` 时 `voided_at = occurred_at`。
  - `changed` 为 `true` 当且仅当本次请求改变了合同对象中的 `status` 或 `signed_at`/`declined_at`/`voided_at` 之一。
- 回调不得触发任何出站 provider 调用。

### C4 签署文档、主动同步与全量对账

**C4-1 `GET /api/contracts/<id>/document/`**（任意已认证用户可读）

- 合同不存在 → 404；未认证 → 401。合同 `status != signed` 或没有 `envelope_id` → `409 {"error":"document_not_ready"}`，且不调用 provider。
- 已成功下载并缓存的文档直接返回本地缓存（字节完全一致，`Content-Type: application/pdf`），**不再调用 provider**。
- 首次下载：调用 `GET {base}/openapi/v1/envelopes/{envelope_id}/document`（带 token）。响应 `200` 时取响应头 `X-Checksum-Sha256`，计算响应体 SHA-256：
  - 头部缺失或不等于响应体 SHA-256 → `502 {"error":"document_checksum_mismatch"}`，**不缓存**；
  - 一致则持久化字节与 SHA-256，返回 `200`、`Content-Type: application/pdf`、响应头 `X-Document-Sha256: <hex>`、body 为文档字节。
- provider 返回 404 或 409 → `409 {"error":"document_not_ready"}`；其他失败按重试策略处理后 → `502 {"error":"provider_unavailable"}`。

**C4-2 `POST /api/contracts/<id>/sync/`**（仅 `legal`；`viewer` → 403）

- 合同不存在 → 404；无 `envelope_id`（尚未提交）→ `409 {"error":"not_submitted"}`，不调用 provider。
- 调用 `GET {base}/openapi/v1/envelopes/{envelope_id}`：
  - `404` → `409 {"error":"envelope_not_found"}`，本地状态不变；
  - `200` → 用 provider 的 `status` 更新本地：若本地已是终态而 provider 为 `sent`，保持本地终态不回退；其余情况取 provider 的 `status`。provider 的 `signed_at`/`declined_at`/`voided_at` 非空时写入对应字段（不得清空已有值）。返回 `200` 与更新后的合同对象。

**C4-3 管理命令 `python manage.py reconcile_envelopes`**

- 逐页拉取 `GET {base}/openapi/v1/envelopes?limit=<≤50>&cursor=<上次返回的 next_cursor>`，直到 `next_cursor` 为 `null`；必须跟随游标处理**全部页**，不得只取第一页。
- 对每个条目（字段至少含 `envelope_id, reference, status, signed_at, declined_at, voided_at`）：按 `envelope_id` 找本地合同；找不到、或该合同尚无 `envelope_id`（如 `draft`）→ 跳过（不得新建合同或改动草稿）。找到则按 C4-2 相同的映射与终态不回退规则更新（provider 时间戳非空时写入对应字段）。
- 结束时向 stdout 输出**恰好一行**汇总：`reconciled <scanned> envelopes, <changed> changed`，其中 `scanned` 为本次读到的条目总数（含被跳过的），`changed` 为本次 `status` 实际发生变化的本地合同数。退出码 0。重复执行幂等（第二次 `changed` 为 0）。
- 该命令与 Web 进程共享同一个持久 token 缓存（见 C1）与同一套重试/401 重放规则。

### C5 兼容与交付约束

- 保留既有端点路径、方法、状态码与 v1 字段；保留模型 `User`、`Contract`、`Signer` 与既有数据库表名/列名（`contracts_contract`、`contracts_signer` 等）。给 `Contract` 新增的列必须可空或有默认值；新增模型/表可自行命名。合同对象在 v1 字段之上新增：`envelope_id`（默认 `null`）、`submitted_at`、`signed_at`、`declined_at`、`voided_at`（默认均为 `null`）。
- 所有 schema 变更必须由 Django migrations 提供：`python manage.py migrate` 在一个全新的 PostgreSQL 数据库上一次成功；不得依赖手工 SQL。
- 数据库后端必须是 PostgreSQL。
- 保持既有稳定行为：`workspace/contracts/tests/test_baseline.py` 全部通过（可新增自己的测试，但不要删除/改弱既有断言）。
- 所有环境相关值（provider 地址、凭据、超时、数据库连接）必须来自环境变量，不得写死。
- provider 的接口细节以 `workspace/docs/inkseal-openapi.md` 为准（请求字段、错误码、幂等语义、分页游标、文档校验头）。

## 4. 判分方式（独立 verifier）

客户侧 verifier（`verifier/`，自带一个按契约实现的本地 InkSeal mock）会：

1. 在全新的 PostgreSQL 测试库上对候选 `workspace/` 执行 `migrate`；
2. 启动本地 InkSeal mock 并把 `SIGNFLOW_INKSEAL_*` 与 `SIGNFLOW_DB_*` 环境变量注入候选进程；
3. 通过 HTTP 逐条验证 C1–C5，覆盖：令牌只取一次、跨进程复用、401 换 token 重放、429 尊重 `Retry-After`、重试上限、丢响应后的幂等重试、幂等键稳定性、provider 负载逐字段映射、回调验签/时间窗/去重/乱序/终态、文档校验和与缓存、主动同步、55 条信封的跨页对账（含页边界）、既有端点和新建/删除/过滤的回归；
4. 通过子进程运行 `python manage.py reconcile_envelopes`，验证跨进程 token 复用与命令输出格式。

交付物：修改后的 `workspace/`（含迁移与测试）与必要的说明。不要修改 `verifier/`。
