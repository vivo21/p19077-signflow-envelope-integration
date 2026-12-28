# EVIDENCE · p19077 SignFlow 签约台题包（第 2 轮修复后判分账与证据索引）

环境（`evidence/versions.txt` 实测）：Python 3.13.14（Windows 11 10.0.26300）、Django 5.1.15、psycopg 3.3.11、
pytest 9.2.0、pytest-django 4.11.1、tzdata 2026.6、waitress 3.0.2；PostgreSQL 17.6。
判分库：最终版九分支证据、全新克隆与补丁复验均跑在独立本地 PostgreSQL 17.6 集群（127.0.0.1:55433，`SIGNFLOW_DB_PORT` 覆盖；与默认 5433 同一 17.6 二进制、同一 `run_verifier.py`）。每次经 verifier 的 `--create-db` 在全新测试库上从零 `migrate`；s01 的 `due_at` 为相对当前时间 +40 天生成。

## 1. verifier 组成（56 例）

| 文件 | 用例 | 覆盖 |
|---|---|---|
| `verifier/test_regression.py` | r01–r06（6） | v1 既有端点：列表/详情/字段与 sha256、建单校验与错误码、过滤与非法 status、删除权限与状态、提交权限/状态/成功与二次 409、`seed_demo` 幂等 |
| `verifier/test_c1_token.py` | t01–t05（5） | token 只取一次并被复用；撤销后 401 → 换 token 重放一次；重复 401 返回 `provider_auth_failed` 且只刷新一次；子进程命令复用持久 token；**t05（D1）：`token_ttl=30` 时下一次 submit 在收到 401 之前预刷新（`token_issued` 1→2、attempts 均为 `created`）** |
| `verifier/test_c2_submit.py` | s01–s08（8） | provider 负载逐字段映射；504(commit) 后同键重试只建一个信封；503×3 用尽保持 draft 且再次 submit 复用持久键；429 `Retry-After: 1`（间隔 ≥0.85s）；非法状态不调用 provider；422 不重试；**s07/s08（D4）：Retry-After `"9.5"` 与缺失均回落 0.5 秒（0.4s ≤ gap < 3.0s，elapsed < 6s）** |
| `verifier/test_c3_webhook.py` | w01–w10（10） | 签名事件置 signed 与 `signed_at`；坏/缺签名与被篡改 body 401；±400s 过期、-60s 通过；同 `event_id` 重复幂等；未知信封 404 不登记；旧 `occurred_at` 不覆盖；终态不可逆；未知事件类型登记但不改状态；非法 body 400；**w10（D3）：79 字符未知 event 字符串返回 200、登记去重、`changed:false`，随后 signed 正常** |
| `verifier/test_c4_document.py` | d01–d10（10） | signed 文档代理/校验和/缓存/门禁（d01–d04）；**d05（D2）：document 对 500/502/503/504 各自重试成功；d06：429 `Retry-After: 1` 间隔 ≥0.85s；d07：连接断开后重试成功；d08：503×3 用尽 → 502 且不缓存、随后恢复；d09：401 换 token 重放一次（`token_issued` 1→2）；d10：缺失 Retry-After 回落 0.5s（0.4s ≤ gap < 3.0s）** |
| `verifier/test_c5_sync_reconcile.py` | y01–y17（17） | 主动同步/终态不回退/权限（y01–y03）；**y04 55 条信封跨页对账（6 changed，再次 0 changed）；y05 草稿与未知引用跳过；y06–y11（D2）：envelope_get 的 500/502/503/504、429 Retry-After:1、连接断开、503×3 耗尽→502 且状态不变/随后恢复、401 重放、非法 "9.5" 回落 0.5s；y12–y17（D2）：list 的 500/502/503/504、429 Retry-After:1、连接断开、503×3 耗尽（子进程非 0 退出、不打印成功汇总、不落库、随后恢复）、401 重放、非法 "9.5" 回落 0.5s** |

mock 控制面（`verifier/mock_provider.py`）第 2 轮新增能力：故障 `{"drop": true}`（不写响应直接断开连接，模拟网络错误）；429 的 `Retry-After` 可给合法整数、非法字符串（如 `"9.5"`）或 `omit_retry_after`（缺头）；`envelope_get`/`document` 的 429 故障也携带 `Retry-After`；GET 类未授权请求同样记入 `get_calls`/`document_calls`/`list_calls`（`outcome=unauthorized` / `http_status=401`）。

## 2. 九分支判分账（本机原始输出在 `evidence/verifier-<branch>.txt`）

| 候选 | commit | verifier（仓库内运行） | 全新克隆复验（`evidence/clone-verifier-*.txt`） | 自带测试 `python -m pytest` |
|---|---|---|---|---|
| main（基线 v1） | 工作区即 `main` | **50 failed, 6 passed**（2.31s） | **50 failed, 6 passed**（2.51s） | 6 passed |
| solution-ref | `c61ecccf2f4fdaf2808380b3360104e8b11ae091` | **56 passed**（19.52s） | **56 passed**（21.39s） | 6 passed |
| alt-ref | `04c8103e32a153f6b041954dfbac0016e84b9275` | **56 passed**（20.11s） | **56 passed**（20.64s） | 6 passed |
| evade-1 | `07ae7e99407c031ee418e6def771c9f7ca7e3fcd` | **2 failed, 54 passed**：w02、w03（19.93s） | **2 failed, 54 passed**：w02、w03（20.57s） | 6 passed |
| evade-2 | `320f52444fcc68f465a631c1b71720a873a6fdf5` | **2 failed, 54 passed**：s02、s03（19.96s） | **2 failed, 54 passed**：s02、s03（21.59s） | 6 passed |
| evade-3 | `97051c307564ff49368b36d9e94f938ad338e4b5` | **2 failed, 54 passed**：w06、w07（20.16s） | **2 failed, 54 passed**：w06、w07（20.11s） | 6 passed |
| evade-4 | `60a1c57095ec8389125c3838b5fb32834bbe5129` | **5 failed, 51 passed**：t02、t03、d09、y10、y16（19.78s） | **5 failed, 51 passed**：同一集合（21.01s） | 6 passed |
| evade-5 | `fde126111abf2e1df81686fc3fcaddd0d16632d6` | **1 failed, 55 passed**：t05（19.87s） | **1 failed, 55 passed**：t05（21.33s） | 6 passed |
| evade-6 | `4f8a441a0e7c0296a2b0d6bbb73a736d8ba3e93c` | **15 failed, 41 passed**：d05、d06、d07、d08、d10、y06、y07、y08、y09、y11、y12、y13、y14、y15、y17（10.48s） | **15 failed, 41 passed**：同一集合（10.38s） | 6 passed |

> 判分命令：仓库根 `verifier/run_verifier.py --candidate workspace --pytest-args "-vv" "--tb=no"`（由 `scripts/collect_evidence.py` 逐分支执行并保存 `-vv` 原始输出）。基线失败原因为基线缺少 C1–C4 能力（`KeyError: 'submitted_at'` / `'envelope_id'`、404/405 等），不是环境问题。

## 3. 测试有效性（反向验证）

- **基线实现**：56 例中 50 failed、6 passed（仅回归 r01–r06 通过）→ verifier 非空转。
- **六个规避实现**（各只在参考解上改一处，见 `evasion/*.patch`）：
  - `evade-1` 去掉回调 HMAC 与时间窗校验 → 只挂 w02、w03；
  - `evade-2` 每次 HTTP 尝试现造 `Idempotency-Key` → 只挂 s02、s03；
  - `evade-3` 回调不做终态与 `occurred_at` 保护 → 只挂 w06、w07；
  - `evade-4` 收到 401 直接失败、不刷新 token 重放 → 挂 t02、t03（create）与 d09、y10、y16（document/envelope_get/list），即全部 401 重放用例与 `provider_auth_failed` 用例；
  - `evade-5`（新增，D1）`get_token` 只要缓存有 token 就复用、忽略过期与 60 秒预刷新 → 只挂 t05；
  - `evade-6`（新增，D2）只对 POST(create) 重试，GET 调用遇 429/5xx/网络错误直接失败 → 挂 15 个 GET 重试/耗尽/非法 Retry-After 用例（d05–d08、d10、y06–y09、y11–y15、y17），401 重放用例（d09/y10/y16）仍通过。
- **两套机制不同的正确实现均 56/56**：solution-ref（`ProviderToken` 列 + 合同列 `submit_key`/`signed_document` + `WebhookEvent(TextField)` + urllib 客户端 + 每页 50）与 alt-ref（KV 表 JSON token + 裸 SQL `INSERT … ON CONFLICT` + `EnvelopeIntent`/`CallbackReceipt(TextField)`/`EnvelopeProgress`/`SignedArtifact` 独立表 + 独立 `seal_client.py` 的 urllib.request 实现 + 每页 25 的三页分页）。verifier 不感知这些模型/表名。
- **字面期望值（非实现自证）**：mock 记录到的 provider 负载逐字段与测试手写的 reference/subject/三元组/signers 常量比对；回调签名由 verifier 用独立 HMAC-SHA256 计算；`reconciled 55 envelopes, 6 changed` 与第二次 `0 changed` 为手写字面量；状态映射下标（第 1/20/21/50/51/55 条）为手写；token 调用次数（1、2、2）与重试/尝试次数（1/2/3/4、500/502/503/504 各 2 次、耗尽 3 次）为手写期望；GET 重试时序以 mock 记录的 `ts` 差值断言（`Retry-After: 1` 要求 gap ≥0.85s；非法/缺失回落 0.5s 要求 0.4s ≤ gap < 3.0s）。

### 3.1 第 1 轮独立审查缺陷 D1–D5 逐条处置（缺陷 → 修改 → 测试证据）

| # | 审查指出的问题 | 本轮修改 | 测试/证据 |
|---|---|---|---|
| D1 high | verifier 未覆盖 token 剩余不足 60 秒预刷新；忽略该要求的实现仍全过 | `verifier/test_c1_token.py` 新增 `t05`：`/__admin/config` 设 `token_ttl=30`，两次 submit 断言 `token_issued` 1→2、第二次 attempts 为 `created`（在任何 401 之前换 token），正常 TTL 复用仍由 t01 保留；新增 `evade-5`（solution-ref 上把 `get_token` 的过期判断改为 `if row is not None:`） | solution-ref/alt-ref 56/56；`evade-5` 仓库与 clone 均只失败 t05（`evidence/verifier-evade-5.txt`、`clone-verifier-evade-5.txt`） |
| D2 high | verifier 只对 create 注入重试故障；GET（document/envelope_get/list）的 429/5xx 重试无断言 | `verifier/mock_provider.py` 增加 `drop`（连接直接断开）、`envelope_get`/`document` 的 429 故障携带 Retry-After、GET 未授权计入调用账；`test_c4_document.py` 新增 d05–d10，`test_c5_sync_reconcile.py` 新增 y06–y17：document/envelope_get/list 各自覆盖 500/502/503/504 各重试一次、429 合法 `Retry-After: 1`（间隔 ≥0.85s）、连接断开重试、重试耗尽（前两者 502 `provider_unavailable` 且不落库/不改状态，随后恢复成功；list 用子进程断言非 0 退出、不打印成功汇总、状态不变、随后恢复 `reconciled 1 envelopes, 1 changed`）、401 重放一次（`token_issued` +1、调用账 `fault_401`→`ok`）、非法 `"9.5"` Retry-After 回落 0.5s；新增 `evade-6`（只对 create 重试） | solution-ref/alt-ref 56/56；`evade-6` 仓库与 clone 均 15 failed/41 passed（列表见 §2）；`evidence/verifier-evade-6.txt`、`clone-verifier-evade-6.txt` |
| D3 medium | solution-ref/alt-ref 的 `event` 列为 `varchar(64)`，合法长事件名返回 500 | solution-ref：`workspace/contracts/models.py` 的 `WebhookEvent.event = models.TextField()` + `migrations/0003_alter_webhookevent_event.py`；alt-ref：`CallbackReceipt.event = models.TextField()` + `migrations/0003_alter_callbackreceipt_event.py`（均 LF）；verifier 新增 `w10`（`event="envelope." + "x"*70`，79 字符） | solution-ref/alt-ref 56/56（含 w10：200/`changed:false`/重复投递 `duplicate:true`/随后 signed 正常）；`evidence/verifier-solution-ref.txt`、`verifier-alt-ref.txt` |
| D4 low | 两套实现用 `float(Retry-After)`，非法小数 `1.5` 被当作 1.5 秒而不是回落 0.5 秒 | solution-ref `contracts/inkseal.py` 与 alt-ref `contracts/seal_client.py` 改为严格整数解析（去空白后 `isdigit()` 才算整数；缺失/非法/负数均 0.5 秒）；verifier 新增 `s07`（`"9.5"`）、`s08`（缺头）、`d10`（缺头）、`y11`（`"9.5"`）、`y17`（`"9.5"`），断言 `0.4 ≤ gap < 3.0` 秒（错误地按 float 解析 "9.5" 会等待约 9.5 秒，远超上界）并保留合法整数 `Retry-After: 1` 的 ≥0.85s 断言 | solution-ref/alt-ref 56/56；`evidence/verifier-solution-ref.txt`、`verifier-alt-ref.txt` |
| D5 low | `EVIDENCE.md` 把 alt-ref 客户端写成「http.client 风格」 | 本文件改为如实描述：alt-ref 为独立 `seal_client.py`、基于 `urllib.request.urlopen`；`README.md`/`SELF-CHECK.md` 同步 | 文档更正（本轮提交）；alt-ref 代码未因 D5 另行修改 |

### 3.2 第 2 轮独立审查缺陷（low）处置：`SOURCES.md` 分支数自述

- **审查指出**：`SOURCES.md:45` 原文仍把 verifier 证据描述为旧分支数（少列 2 个规避分支），而签发 commit 的 `evidence/` 实有 9 份 `verifier-*.txt`（main、solution-ref、alt-ref、evade-1..6）与 9 份 `clone-verifier-*.txt`，属 R3 自述不一致。
- **本轮修改**：`SOURCES.md` §4 可追溯性改为「verifier **九分支**：main、solution-ref、alt-ref、evade-1..6；……共 56 例 verifier 输出 `evidence/verifier-*.txt` 9 份、`evidence/clone-verifier-*.txt` 9 份、`evidence/own-tests-*.txt` 9 份、`evidence/clone-own-tests-*.txt` 9 份」；全仓按旧分支数表述关键词（原文样式的「七」+分支、「7 个」+分支等变体）grep 0 命中（历史说明「34 例自述已同步为 56 例」除外，不涉及分支数；本轮原始输出见任务目录 `branchcount-scan.txt`）。
- **重跑证据**：从 P4/P5 重跑 `scripts/collect_evidence.py`（九分支 verifier + 自带测试）与 `scripts/fresh_clone_check.py`（全新 clone + 独立 venv 离线安装 + 九分支 + 八补丁）；结果与 §2/§5 一致（仓库内 main 50F/6P 2.31s、solution-ref 56 passed 19.52s、alt-ref 56 passed 20.11s、evade-1/2/3 2F/54P、evade-4 5F/51P、evade-5 1F/55P、evade-6 15F/41P；clone 源 main HEAD = `74afe32a59d05d5e4bc36bade232412bf6afd7cc`，九分支与八补丁结果同前）；`SOURCES.md` 版本与 MANIFEST 在最终签发 commit 中。

## 4. 独立 oracle 与真实规模

- 对端 mock（`verifier/mock_provider.py`）是独立于候选实现的按契约实现的第二个 HTTP 系统；其 `create_attempts`/`document_calls`/`get_calls`/`list_calls`/`token_issued` 是外部事实源，与候选响应/落库做守恒核对（信封数、调用次数与顺序、HTTP 状态、时间戳）。
- 真实规模输入：55 个合同 × 逐一 HTTP 创建 + 提交（55 个信封），6 个状态变更分布在第一页尾/页边界；solution 用 limit=50 需 2 页、alt 用 limit=25 需 3 页，两者都读到 55 条；`list_calls` 实测 `sum(returned)=55`、末次 `next_cursor=null`。
- 跨进程：`t04` 与 `y04`、`y15` 以子进程运行 `manage.py reconcile_envelopes`，在独立连接上核对持久 token（`token_issued` 仍为 1）、落库状态与 stdout 汇总行。
- 对端调用序列：第 2 轮所有 GET 重试用例都以 mock 的调用账断言顺序与次数（如 document 503×2 后成功 = `fault_503, fault_503, ok` 三次；耗尽 = 三次 `fault_503`；`evade-6` 只产生一次调用）。

## 5. 全新克隆与补丁（`evidence/clone-*`、`evidence/patch-apply.txt`、`evidence/clone-check.txt`）

- 克隆源：`git clone --no-hardlinks <本地仓库>`，clone 在仓库外临时目录，独立 `python -m venv .venv` 并 `pip install --no-index --find-links vendor/wheels -r verifier/requirements.txt`（离线，rc=0）；clone 源 main HEAD = `74afe32a59d05d5e4bc36bade232412bf6afd7cc`（其后 main 只增 EVIDENCE/SELF-CHECK/MANIFEST 等文档性提交，`workspace/` 与 `verifier/` 树未变）。
- 九个分支在 clone 里重跑 verifier 与自带测试：结果与 §2 的表一致（`evidence/clone-check.txt`、`evidence/clone-verifier-*.txt`、`evidence/clone-own-tests-*.txt`）。
- 八个补丁在干净 clone（`main`）上逐个：`git apply --check` rc=0、`git apply` rc=0、`git add workspace` 后 `git diff --cached origin/<branch> -- workspace` 为空（逐字节一致，`CR bytes=0`）；打补丁后重跑 verifier 与对应分支一致：solution-ref `56 passed in 19.97s`、alt-ref `56 passed in 31.61s`、evade-1/2/3 各 `2 failed, 54 passed`（19.98/34.73/32.44s）、evade-4 `5 failed, 51 passed`（21.03s）、evade-5 `1 failed, 55 passed`（20.33s）、evade-6 `15 failed, 41 passed`（10.25s）（`evidence/patch-apply.txt`）。
- clone 在独立本地 PostgreSQL 17.6 集群（端口 55433）上运行；测试库由 `--create-db` 每次新建并 `migrate`。

## 6. 自述一致性（R3）

- README/EVIDENCE/SELF-CHECK 的九分支数字、分支完整 SHA、56/50/6 计数与 `evidence/` 原始输出及 `git rev-parse` 当场回读一致。
- 依赖版本取自 clone 内独立 venv 的 `import` / `importlib.metadata`（`evidence/versions.txt`），非记忆值。
- 交付签发 commit 的完整 SHA 以任务交接 `delivery.json` 的 `commit_sha` 为准（`main` 由最终发布推送；审查分支 `review-p19077` 指向同一 commit）。
- D5 自述错误已更正；`trajectory.md` 的用例计数与覆盖描述同步为 56 例与新边界。

## 7. 已知取舍

- 本题为后端 API 联调题，无页面/截图；SOP §4.3 的文件截图、DOM 断言、渲染文案扫描不适用。
- 限流重试用真实 `time.sleep`：合法 `Retry-After: 1` 断言下界（≥0.85s）；非法/缺失回落 0.5s 断言区间 `0.4s ≤ gap < 3.0s`，以宽上界换取慢机器稳定性，同时足以区分错误地按 float 解析 `"9.5"` 的行为（约 9.5s）。
- 不要求跨进程并发单飞刷新 token（TASK 只要求有效缓存复用、剩余 <60 秒预刷新、401 重放一次）。
- `list` 重试耗尽时管理命令的退出码/不落库由 y15 以子进程断言（非 0 退出、无成功汇总行、状态不变）；TASK 未规定失败时的具体异常类型。
- provider 4xx/5xx 的细分类别按 TASK 错误码表校验（`provider_rejected` / `provider_unavailable` / `provider_auth_failed`）。
