# EVIDENCE · p19077 SignFlow 签约台题包（判分账与可复现证据索引）

环境（`evidence/versions.txt` 实测）：Python 3.13.14（Windows 11 10.0.26300）、Django 5.1.15、psycopg 3.3.11、
pytest 9.2.0、pytest-django 4.11.1、tzdata 2026.6、waitress 3.0.2；PostgreSQL 17.6。
判分库：最终的七分支证据与全新克隆证据均跑在独立本地 PostgreSQL 17.6 集群（127.0.0.1:55433，`SIGNFLOW_DB_PORT` 覆盖；与默认 5433 同一 PostgreSQL 17.6 二进制、同一 `run_verifier.py`）。每次经 verifier 的 `--create-db` 在全新测试库上从零 `migrate`；s01 的 `due_at` 已改为相对当前时间生成，最后一版证据为修复后重跑。

## 1. verifier 组成（34 例）

| 文件 | 用例 | 覆盖 |
|---|---|---|
| `verifier/test_regression.py` | r01–r06（6） | v1 既有端点：列表/详情/字段与 sha256、建单校验与错误码、过滤与非法 status、删除权限与状态、提交权限/状态/成功与二次 409、`seed_demo` 幂等 |
| `verifier/test_c1_token.py` | t01–t04（4） | token 只取一次并被复用；撤销后 401 → 换 token 重放一次；重复 401 返回 `provider_auth_failed` 且只刷新一次；子进程命令复用持久 token（`transaction=True`） |
| `verifier/test_c2_submit.py` | s01–s06（6） | provider 负载逐字段映射（reference/subject/expires_at/document 三元组/排序后的 signers/幂等键）；504(commit) 后同键重试只建一个信封；503×3 用尽保持 draft 且再次 submit 复用持久键；429 尊重 `Retry-After: 1`（实测间隔 ≥0.85s）；非法状态不调用 provider；422 不重试映射 `provider_rejected` |
| `verifier/test_c3_webhook.py` | w01–w09（9） | 签名事件置 signed 与 `signed_at`；坏/缺签名与被篡改 body 401；±400s 过期、-60s 通过；同 `event_id` 重复（含不同载荷）幂等；未知信封 404 不登记；旧 `occurred_at` 不覆盖；终态不可逆（declined/signed）；未知事件类型登记但不改状态；非法 body 400 |
| `verifier/test_c4_document.py` | d01–d04（4） | signed 文档代理下载、`application/pdf`、`X-Document-Sha256`、二次读取不再请求 provider；未就绪 409 且不调用 provider；校验和不符 502 且不缓存，随后成功；provider 404 映射 409 |
| `verifier/test_c5_sync_reconcile.py` | y01–y05（5） | 主动同步更新状态与时间戳；未提交 409 `not_submitted`、provider 404 → 409 `envelope_not_found`、权限/401/404；终态不因 provider 过时 `sent` 回退且不清空时间戳；**55 条信封、6 个状态变化、跨页对账（两/三页）**、页边界（第 20/21、第 50/51 条）、子进程共享 token、第二次 0 changed；草稿与未知引用被跳过 |

## 2. 七分支判分账（本机原始输出在 `evidence/verifier-<branch>.txt`）

| 候选 | commit | verifier | 自带测试 `python -m pytest`（`evidence/own-tests-*.txt`） |
|---|---|---|---|
| main（基线 v1） | 工作区即 `main` | **28 failed, 6 passed**（仅 r01–r06 过） | 6 passed |
| solution-ref | `019bdd00d10edde4fab43017f20bef2647f8dbf3` | **34 passed** | 6 passed |
| alt-ref | `94627d6e37c33ae2a27aace00bc5e3f9a6945f37` | **34 passed** | 6 passed |
| evade-1 | `74fac8c3d8c4f75e0b4798887d55b97afbade8f3` | **2 failed, 32 passed**：w02、w03 | 6 passed |
| evade-2 | `91c191686d0d23e968cd4217d020238b5e2f582f` | **2 failed, 32 passed**：s02、s03 | 6 passed |
| evade-3 | `3d6c69a29c2dd14789e3e2d6b4b0d1b13dee031b` | **2 failed, 32 passed**：w06、w07 | 6 passed |
| evade-4 | `eba859cdfc7ea868e23fd673bea9f64da187dca9` | **2 failed, 32 passed**：t02、t03 | 6 passed |

> 判分命令：在仓库根 `verifier/run_verifier.py --candidate workspace --pytest-args -vv --tb=no`（由 `scripts/collect_evidence.py` 逐分支执行并保存原始输出）。`evidence/verifier-main.txt` 中失败原因为基线缺少 C1–C4 能力（`KeyError: 'submitted_at'` / `'envelope_id'`、404 等），不是环境问题。

## 3. 测试有效性（反向验证）

- **基线实现**：6 条回归通过、28 条联调用例失败 → verifier 不是空转。
- **四个规避实现**（各只在参考解上改一处，见 `evasion/*.patch`）：
  - `evade-1` 去掉回调 HMAC 与时间窗校验 → 只挂 w02（伪造/缺签名）与 w03（过期时间戳）；
  - `evade-2` 每次 HTTP 尝试现造 `Idempotency-Key` → 只挂 s02（504 丢响应后重发造出第二个信封）与 s03（失败后再次 submit 的键不一致）；
  - `evade-3` 回调不做终态与 `occurred_at` 保护 → 只挂 w06（旧事件把 signed 改回 sent）与 w07（终态被覆盖）；
  - `evade-4` 收到 401 直接失败、不刷新 token 重放 → 只挂 t02（撤销 token 后无法恢复）与 t03（重复 401 的错误码与刷新次数）。
- **两套机制不同的正确实现均 34/34**：solution-ref（`ProviderToken` 列 + 合同列 `submit_key`/`signed_document` + `WebhookEvent` + urllib 客户端 + 每页 50）与 alt-ref（KV 表 JSON token + 裸 SQL `INSERT … ON CONFLICT` + `EnvelopeIntent`/`CallbackReceipt`/`EnvelopeProgress`/`SignedArtifact` 独立表 + http.client 风格 `SealClient` + 每页 25 的三页分页）。verifier 不感知这些模型/表名。
- **字面期望值（非实现自证）**：mock 记录到的 provider 负载逐字段与测试里手写的 reference/subject/三元组/signers 常量比对；回调签名由 verifier 用独立 HMAC-SHA256 计算；`reconciled 55 envelopes, 6 changed` 与第二次 `0 changed` 为手写字面量；状态映射表 6 个下标（第 1/20/21/50/51/55 条）手写；token 调用次数（1、2、2）与重试次数（1/2/3/4）为手写期望。

## 4. 独立 oracle 与真实规模

- 对端 mock（`verifier/mock_provider.py`）是独立于候选实现的按契约实现的第二个 HTTP 系统；其 `create_attempts`/`document_calls`/`get_calls`/`list_calls`/`token_issued` 是外部事实源，与候选响应/落库做守恒核对（信封数、调用次数、时间戳）。
- 真实规模输入：55 个合同 × 逐一 HTTP 创建 + 提交（55 个信封），6 个状态变更分布在第一页尾部/页边界；solution 用 limit=50 需 2 页、alt 用 limit=25 需 3 页，两者都读到 55 条；`list_calls` 实测 `sum(returned)=55`、末次 `next_cursor=null`。
- 跨进程：`t04` 与 `y04` 以子进程运行 `manage.py reconcile_envelopes`，在独立连接上核对持久 token（`token_issued` 仍为 1）与落库状态。

## 5. 全新克隆与补丁（`evidence/clone-*`、`evidence/patch-apply.txt`、`evidence/clone-check.txt`）

- 克隆源：`git clone --no-hardlinks <本地仓库>`，clone 在仓库外的临时目录，独立 `python -m venv .venv` 并 `pip install --no-index --find-links vendor/wheels -r verifier/requirements.txt`（离线，rc=0）。
- 七个分支在 clone 里重跑 verifier 与自带测试：结果与 §2 的表一致（`evidence/clone-check.txt` 汇总、`evidence/clone-verifier-*.txt`、`evidence/clone-own-tests-*.txt` 原始输出）。
- 六个补丁在干净 clone（`main`）上逐个：`git apply --check` rc=0、`git apply` rc=0、`git add workspace` 后 `git diff --cached origin/<branch> -- workspace` 为空（逐字节一致，`CR bytes=0`）；打补丁后重跑 verifier 结果与对应分支一致（详见 `evidence/patch-apply.txt`）。
- 克隆在独立本地 PostgreSQL 17.6 集群（端口 55433）上运行；测试库由 `--create-db` 每次新建并 `migrate`。

## 6. 自述一致性（R3）

- README 的七分支数字、分支完整 SHA、34/28/6 计数均与 `evidence/` 原始输出及 `git rev-parse` 当场回读一致。
- 依赖版本取自 clone 内独立 venv 的 `import` / `importlib.metadata`（`evidence/versions.txt`），非记忆值。
- 交付签发 commit 的完整 SHA 以任务交接 `delivery.json` 的 `commit_sha` 为准（`main` 由最终发布推送；审查分支 `review-p19077` 指向同一 commit）。

## 7. 已知取舍

- 本题为后端 API 联调题，无页面/截图；SOP §4.3 的文件截图、DOM 断言、渲染文案扫描不适用。
- 限流重试用真实 `time.sleep`；429 用例只断言下界（≥0.85s），无上界，避免慢机器误判。
- 不要求跨进程并发单飞刷新 token（TASK 只要求有效缓存复用与 401 重放一次）。
- provider 4xx/5xx 的细分类别按 TASK 错误码表校验（`provider_rejected` / `provider_unavailable` / `provider_auth_failed`）。
