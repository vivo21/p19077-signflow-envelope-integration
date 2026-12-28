# p19077 · SignFlow 签约台 ·「Django + Postgres · 接口联调」困难题包

> ClawHunt 问题 19077（任务 p19077）交付物。**状态：自查完成并冻结，等待独立审查；未推交付仓库 main、未向平台提交 solution。**
> 交付签发 commit 以任务交接文件 `delivery.json` 的 `commit_sha` 为准（`main` 待最终发布 Agent 推送；审查分支见 `delivery.json`）。

## 这是什么

一道面向 AI 编程 Agent 的完整基准题（benchmark task）：「Django + Postgres · 接口联调 · 困难」。

- **任务说明**：`TASK.md` —— 在一个既有签约台 v1 工程上，与对端电子签章服务 InkSeal 做接口联调：C1 令牌（跨进程持久缓存 + 401 重放 + 429/5xx 重试）、C2 发起签署（负载映射 + 幂等键持久化 + 丢响应重试）、C3 回调（HMAC 验签 + 时间窗 + 持久去重 + 乱序/终态状态机）、C4 文档下载/主动同步/逐页对账、C5 兼容与迁移约束。
- **初始 workspace**：`workspace/`（git 基线 `1954ada`），可运行的 Django 5.1.15 + PostgreSQL 17.6 签约台 v1：模型/迁移/既有端点/6 条基线测试/`seed_demo`/`docker-compose.yml`/`docs/inkseal-openapi.md`；提交接口是本地桩，联调能力全部待实现。
- **参考解**：`solution-ref` 分支（`solution/reference.patch`，只改 `workspace/`）—— 令牌存独立列 `ProviderToken`、幂等键存合同列 `submit_key`、回执 `WebhookEvent`、文档缓存在合同列、urllib 客户端、`reconcile_envelopes` 每页 50。
- **另一套正确实现**：`alt-ref` 分支（`solution/alternative.patch`）—— 令牌存通用 KV 表并用裸 SQL `INSERT … ON CONFLICT` upsert、意图键存独立 `EnvelopeIntent`、回执 `CallbackReceipt`、进度 `EnvelopeProgress`、产物 `SignedArtifact`、独立 `SealClient`、`reconcile_envelopes` 每页 25。
- **不完整/规避实现**：`evade-1..4` 分支（`evasion/evade-*.patch`），各自只在参考解上保留一个典型捷径：
  - `evade-1` 回调不验签、不校验时间窗；
  - `evade-2` 每次 HTTP 尝试现造 Idempotency-Key（不复用持久键）；
  - `evade-3` 回调直接覆盖状态（无终态保护、无 `occurred_at` 乱序保护）；
  - `evade-4` 遇 401 直接放弃（不换 token 重放）。
- **独立 verifier**：`verifier/`（不在初始 workspace 内）—— 34 个 pytest 用例 + 自带的按契约实现的本地 InkSeal mock（含行政控制面：重置、撤销令牌、故障注入、状态改写）。只通过 HTTP、`manage.py` 与管理命令观测候选实现，**不导入任何候选新增模型**；仅使用 TASK C5 明确保留的 `User`/`Contract` 模型做夹具与落库核对。
- **来源与授权**：`SOURCES.md`、`LICENSE`（全部原创 + 合成数据；第三方 wheel 及许可证清单在 `SOURCES.md`）。
- **合成用户轨迹**：`trajectory.md`（8 轮反馈，呈现多轮需求来龙去脉，最终口径以 `TASK.md` 为准）。

## 分支一览（本地仓库；实现分支均以 `main` 的 verifier 提交 `0070a30` 为基线/父提交）

| 分支 | commit | 说明 |
|---|---|---|
| `main` | 交付签发 commit（见 `delivery.json` `commit_sha`） | 基线 workspace + 交付文档 + verifier + 补丁 + 证据；待最终发布 |
| 基线（初始 workspace + verifier） | `0070a30316a710109426e411aff36ef6a2564465` | 全部实现分支的 merge-base；`workspace/` 为 v1 |
| `solution-ref` | `94fb1dc13602b6826b50820a328da7db222b53fc` | 参考解（+ 生成 migration 的 LF 规范化提交） |
| `alt-ref` | `a67c80da9e6aa4dfe0c31344a6468354932d00c9` | 第二套正确实现 |
| `evade-1` | `f8282603f93a7be3a4321113b24a22ffd83f50e0` | 规避 1：回调不验签/时间窗 |
| `evade-2` | `ba4718232450dd706c411f54d68ec520124cf365` | 规避 2：现造幂等键 |
| `evade-3` | `1660ac92d7d3b2067436753be014c6e310147ea2` | 规避 3：回调无终态/乱序保护 |
| `evade-4` | `675e7da921876cae93a55eba2e0dd2ee128b8f4a` | 规避 4：401 不刷新重放 |

所有 tracked 文本文件均为 LF（`.gitattributes` = `* -text`）。各分支 `verifier/` 与 `main` 逐字节一致。

## 判分结果（本机实测原始输出在 `evidence/`）

| 候选 | 自带测试（`python -m pytest`） | verifier（34 例） | 失败用例（设计目标） |
|---|---|---|---|
| 基线（初始 v1，`main` 的 `workspace/`） | 6 passed | **28 failed, 6 passed** | 仅回归 r01–r06 通过；C1–C4 全部失败 |
| `solution-ref` | 6 passed | **34 passed** | — |
| `alt-ref` | 6 passed | **34 passed** | — |
| `evade-1` | 6 passed | **2 failed, 32 passed** | w02 验签 / w03 时间窗 |
| `evade-2` | 6 passed | **2 failed, 32 passed** | s02 丢响应幂等重试 / s03 幂等键跨调用持久 |
| `evade-3` | 6 passed | **2 failed, 32 passed** | w06 乱序 / w07 终态 |
| `evade-4` | 6 passed | **2 failed, 32 passed** | t02 401 重放 / t03 重复 401 报 `provider_auth_failed` |

- 原始日志：`evidence/verifier-<branch>.txt`（`-vv` 逐例结果）、`evidence/own-tests-<branch>.txt`。
- 全新克隆（独立 venv + 离线 wheel）复验与六个补丁的 `git apply` 逐字节对照：`evidence/clone-check.txt`、`evidence/clone-verifier-*.txt`、`evidence/patch-apply.txt`。
- 环境/版本：`evidence/versions.txt`；判分账与闸门自检见 `EVIDENCE.md`、`SELF-CHECK.md`。

## 判分复现

依赖：Python 3.13（3.10+ 可跑候选测试；离线 wheel 为 cp313）、PostgreSQL 17.6（可造库的账号即可）。
判分数据库默认 `127.0.0.1:5433` / `postgres` / `clawhunt123`（可用 `SIGNFLOW_DB_HOST/PORT/USER/PASSWORD` 覆盖）；测试库名由 `pytest-django` 从 `signflow_verify` 派生为 `test_signflow_verify` 并 `--create-db` 重建（可用 `SIGNFLOW_VERIFY_DB_NAME` 覆盖）。

```bash
# 方式 A：一键（优先使用 vendor/wheels 离线安装）
bash run.sh --candidate workspace

# 方式 B：已有环境
.venv/Scripts/python -m pip install -r verifier/requirements.txt   # 或 Linux/macOS 的 .venv/bin/python
.venv/Scripts/python verifier/run_verifier.py --candidate workspace
```

判分某个分支：`git checkout <branch>` 后把 `--candidate` 指向该分支的 `workspace/`；或把 `solution/*.patch` / `evasion/*.patch` 应用到干净 `main` 的 `workspace/` 上再跑（见 `evidence/patch-apply.txt`）。

`verifier/run_verifier.py` 会在本进程起本地 InkSeal mock（127.0.0.1 随机端口），把 `SIGNFLOW_INKSEAL_URL/CLIENT_ID/CLIENT_SECRET/WEBHOOK_SECRET/TIMEOUT` 注入 pytest 子进程；**必须经它启动**，直接 `pytest verifier/` 不会有 mock。

候选自带测试：在 `workspace/` 内 `python -m pytest`（需 `SIGNFLOW_DB_*` 指向可用 PostgreSQL；pytest-django 自建测试库）。

## 目录结构

```
TASK.md                  题目原文：现状 v1、C1–C5 最终口径、错误码表、判分方式
trajectory.md            合成用户轨迹（多轮反馈）
README.md                本文件
SOURCES.md / LICENSE     来源与授权
EVIDENCE.md              证据与判分账索引
SELF-CHECK.md            执行方八道闸门自查（仓库内版本）
MANIFEST.sha256          签发树文件哈希（scripts/verify_manifest.py 校验）
run.sh                   一键判分入口（建 venv + 运行 verifier）
workspace/               初始 workspace（v1 基线，main 上即此版本）
verifier/                客户侧独立 verifier：run_verifier.py / mock_provider.py / 6 个测试文件 / requirements.txt
solution/                reference.patch、alternative.patch（LF，只改 workspace/）
evasion/                 evade-1..4.patch（LF，只改 workspace/）
evidence/                原始输出：七分支 verifier + 自带测试、克隆复验、补丁应用、版本
scripts/                 gen_patches.py / collect_evidence.py / fresh_clone_check.py / make_manifest.py / verify_manifest.py
vendor/wheels/           PyPI 官方 wheel 原包（离线安装用，许可证见 SOURCES.md）
```

## 已知取舍与边界

- 本题是**后端 API 联调题**：没有页面/截图，SOP §4.3 的界面截图与渲染文案扫描不适用；所有行为由 HTTP + 管理命令 + 真实 PostgreSQL 测试库断言。
- 顺序/超时类判定都采用可重复的确定性构造：mock 记录每次请求时间戳，429 用 `Retry-After: 1` 且断言间隔 ≥ 0.85s；并发不在本题范围。
- `reconcile_envelopes` 跨进程跑在 pytest 的子进程里（`transaction=True` 用例），验证候选不能只把 token 缓存在进程内存里。
- token 的「跨进程单飞」不要求（TASK 只要求有效令牌被复用、失效/401 才换）；允许并发刷新。
- provider mock 与候选代码互不导入；测试数据全部合成（`SEED` 固定、`example.com` 邮箱、虚构公司与签署人）。
- 参考解与规避分支上的 `0002_*.py` migration 为 makemigrations 输出，已统一规范为 LF（单独的 style 提交，无行为差异）。
