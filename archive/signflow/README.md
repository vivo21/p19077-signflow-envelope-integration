# p19077 · SignFlow 签约台 ·「Django + Postgres · 接口联调」困难题包

> ClawHunt 问题 19077（任务 p19077）交付物。**状态：第 1 轮独立审查（fail）的 D1–D5 已修复；第 2 轮独立审查仅指出 `SOURCES.md` 分支数自述错误（旧表述少列 2 个规避分支）与九分支证据不一致（low），已改为九分支并全量重跑证据、克隆与补丁复验；已冻结，等待第 3 轮独立审查；未推交付仓库 main、未向平台提交 solution。**
> 交付签发 commit 以任务交接文件 `delivery.json` 的 `commit_sha` 为准（`main` 待最终发布 Agent 推送；审查分支见 `delivery.json`）。

## 这是什么

一道面向 AI 编程 Agent 的完整基准题（benchmark task）：「Django + Postgres · 接口联调 · 困难」。

- **任务说明**：`TASK.md` —— 在一个既有签约台 v1 工程上，与对端电子签章服务 InkSeal 做接口联调：C1 令牌（跨进程持久缓存 + 剩余不足 60 秒预刷新 + 401 重放 + 429/5xx 重试）、C2 发起签署（负载映射 + 幂等键持久化 + 丢响应重试 + 只认整数 Retry-After，缺失/非法回落 0.5 秒）、C3 回调（HMAC 验签 + 时间窗 + 持久去重 + 乱序/终态状态机 + 任意字符串 event 名登记）、C4 文档下载/主动同步/逐页对账（GET 调用同样适用重试与 401 重放）、C5 兼容与迁移约束。
- **初始 workspace**：`workspace/`（git 基线 `1954ada`），可运行的 Django 5.1.15 + PostgreSQL 17.6 签约台 v1：模型/迁移/既有端点/6 条基线测试/`seed_demo`/`docker-compose.yml`/`docs/inkseal-openapi.md`；提交接口是本地桩，联调能力全部待实现。
- **参考解**：`solution-ref` 分支（`solution/reference.patch`，只改 `workspace/`）—— 令牌存独立列 `ProviderToken`、幂等键存合同列 `submit_key`、回执 `WebhookEvent`（`event` 为 `TextField`）、文档缓存在合同列、urllib 客户端、`reconcile_envelopes` 每页 50。
- **另一套正确实现**：`alt-ref` 分支（`solution/alternative.patch`）—— 令牌存通用 KV 表并用裸 SQL `INSERT … ON CONFLICT` upsert、意图键存独立 `EnvelopeIntent`、回执 `CallbackReceipt`（`event` 为 `TextField`）、进度 `EnvelopeProgress`、产物 `SignedArtifact`、独立 `seal_client.py`（urllib.request 实现）、`reconcile_envelopes` 每页 25。
- **不完整/规避实现**：`evade-1..6` 分支（`evasion/evade-*.patch`），各自只在参考解上保留一个典型捷径：
  - `evade-1` 回调不验签、不校验时间窗；
  - `evade-2` 每次 HTTP 尝试现造 Idempotency-Key（不复用持久键）；
  - `evade-3` 回调直接覆盖状态（无终态保护、无 `occurred_at` 乱序保护）；
  - `evade-4` 遇 401 直接放弃（不换 token 重放；create 与三个 GET 端点均受影响）；
  - `evade-5` **忽略令牌过期**：只要缓存里有 token 就复用，不做 `<60s` 预刷新（第 2 轮新增，对应 D1）；
  - `evade-6` **只对 create(POST) 重试**：GET 型 provider 调用（document / envelope_get / list）遇 429、5xx、网络错误直接失败（第 2 轮新增，对应 D2）。
- **独立 verifier**：`verifier/`（不在初始 workspace 内）—— **56 个 pytest 用例** + 自带的按契约实现的本地 InkSeal mock（控制面：重置、撤销令牌、`token_ttl`、故障注入含 429 Retry-After 合法/非法/缺失、5xx、连接直接断开、状态改写）。只通过 HTTP、`manage.py` 与管理命令观测候选实现，**不导入任何候选新增模型**；仅使用 TASK C5 明确保留的 `User`/`Contract` 模型做夹具与落库核对。
  用例分布：`test_regression.py` 6；`test_c1_token.py` 5（t01–t05）；`test_c2_submit.py` 8（s01–s08）；`test_c3_webhook.py` 10（w01–w10）；`test_c4_document.py` 10（d01–d10）；`test_c5_sync_reconcile.py` 17（y01–y17）。
- **来源与授权**：`SOURCES.md`、`LICENSE`（全部原创 + 合成数据；第三方 wheel 及许可证清单在 `SOURCES.md`）。
- **合成用户轨迹**：`trajectory.md`（8 轮反馈，呈现多轮需求来龙去脉，最终口径以 `TASK.md` 为准）。

## 第 1 轮独立审查缺陷处置（D1–D5，详见 `EVIDENCE.md` §3.1）

| 缺陷 | 处置 | 验证 |
|---|---|---|
| D1（high）verifier 未覆盖 token 剩余 <60 秒预刷新 | 新增 t05：mock 设 `token_ttl=30`，两次 submit 断言 `token_issued` 1→2、attempts 均为 `created`（无 401）；新增 **evade-5**（忽略过期） | solution-ref/alt 56/56 通过；evade-5 恰好只失败 t05（`evidence/verifier-evade-5.txt`） |
| D2（high）verifier 未覆盖 GET 调用的 429/5xx 重试 | 新增 21 个用例：document d05–d10、envelope_get y06–y11、list y12–y17，覆盖 500/502/503/504、429（整数 Retry-After:1 与非法/缺失回落 0.5s）、连接断开、重试耗尽（502 或命令非零退出且不落库）、401 换 token 重放一次；新增 **evade-6**（只对 create 重试） | solution-ref/alt 56/56；evade-6 恰好失败 15 个 GET 重试用例（`evidence/verifier-evade-6.txt`） |
| D3（medium）两套实现对合法长 `event` 返回 500（varchar(64)） | solution-ref 的 `WebhookEvent.event`、alt-ref 的 `CallbackReceipt.event` 均改为 `TextField` 并各加 migration 0003；新增 w10（79 字符未知事件 → 200/登记/去重/`changed:false`，随后 signed 正常） | solution-ref/alt 56/56；`verifier-evade-*` 不影响该项 |
| D4（low）非法小数 Retry-After 被 float 解析 | 两套实现改为严格整数解析（去空白后仅 `isdigit`），缺失/非法统一 0.5 秒；新增 s07（"9.5"）、s08（缺失）、d10（缺失）、y11（"9.5"）、y17（"9.5"）时序断言（0.4s ≤ gap < 3.0s） | solution-ref/alt 56/56；evade-2/6 亦被时序/重试用例覆盖 |
| D5（low）EVIDENCE 对 alt-ref 客户端自述错误 | `EVIDENCE.md` 更正为「urllib.request 实现（`seal_client.py`）」 | 本文件与 `SELF-CHECK.md` 同步更正 |

## 第 2 轮独立审查缺陷处置（low）

| 缺陷 | 处置 | 验证 |
|---|---|---|
| `SOURCES.md:45` 仍把 verifier 证据写成旧分支数（少列 2 个规避分支），与实有九分支证据（9 份 `verifier-*.txt` + 9 份 `clone-verifier-*.txt`）不符，违反 R3 | 改为九分支准确表述（main、solution-ref、alt-ref、evade-1..6；9 份 verifier / 9 份 clone-verifier / 9 份 own-tests / 9 份 clone-own-tests 输出，56 例）；全仓搜索旧分支数表述关键词（原文含「七」+分支、「7 个」+分支等变体）0 命中；重生成 MANIFEST、重签 commit | P4/P5 重跑九分支证据、全新克隆与八补丁（§判分结果与 `evidence/`）；本轮无代码/verifier 改动 |

## 分支一览（本地仓库；实现分支均以 `main` 的 verifier 提交 `0070a30` 为 merge-base）

| 分支 | commit | 说明 |
|---|---|---|
| `main` | 交付签发 commit（见 `delivery.json` `commit_sha`） | 基线 workspace + 交付文档 + verifier（56 例）+ 补丁 + 证据；待最终发布 |
| 基线（初始 workspace + verifier） | `0070a30316a710109426e411aff36ef6a2564465` | 基线与 merge-base；`workspace/` 为 v1 |
| `solution-ref` | `c61ecccf2f4fdaf2808380b3360104e8b11ae091` | 参考解（含 D3 TextField+migration0003、D4 整数 Retry-After） |
| `alt-ref` | `04c8103e32a153f6b041954dfbac0016e84b9275` | 第二套正确实现（同修 D3/D4） |
| `evade-1` | `07ae7e99407c031ee418e6def771c9f7ca7e3fcd` | 规避 1：回调不验签/时间窗（2F：w02,w03） |
| `evade-2` | `320f52444fcc68f465a631c1b71720a873a6fdf5` | 规避 2：现造幂等键（2F：s02,s03） |
| `evade-3` | `97051c307564ff49368b36d9e94f938ad338e4b5` | 规避 3：回调无终态/乱序保护（2F：w06,w07） |
| `evade-4` | `60a1c57095ec8389125c3838b5fb32834bbe5129` | 规避 4：401 不刷新重放（5F：t02,t03,d09,y10,y16） |
| `evade-5` | `fde126111abf2e1df81686fc3fcaddd0d16632d6` | 规避 5：忽略 token 过期/60 秒预刷新（1F：t05） |
| `evade-6` | `4f8a441a0e7c0296a2b0d6bbb73a736d8ba3e93c` | 规避 6：只对 create 重试、GET 不重试（15F，见 `EVIDENCE.md` §2） |

所有 tracked 文本文件均为 LF（`.gitattributes` = `* -text`）。各分支 `verifier/` 与 `main` 逐字节一致（`git diff main <branch> -- verifier` 为空）。

## 判分结果（本机实测原始输出在 `evidence/`；56 例）

| 候选 | 自带测试（`python -m pytest`） | verifier（56 例） | 失败用例（设计目标） |
|---|---|---|---|
| 基线（初始 v1，`main` 的 `workspace/`） | 6 passed | **50 failed, 6 passed** | 仅回归 r01–r06 通过；C1–C4 全部失败 |
| `solution-ref` | 6 passed | **56 passed** | — |
| `alt-ref` | 6 passed | **56 passed** | — |
| `evade-1` | 6 passed | **2 failed, 54 passed** | w02 验签 / w03 时间窗 |
| `evade-2` | 6 passed | **2 failed, 54 passed** | s02 丢响应幂等重试 / s03 幂等键跨调用持久 |
| `evade-3` | 6 passed | **2 failed, 54 passed** | w06 乱序 / w07 终态 |
| `evade-4` | 6 passed | **5 failed, 51 passed** | t02,t03（create 401）+ d09,y10,y16（document/sync/list 401 重放） |
| `evade-5` | 6 passed | **1 failed, 55 passed** | t05 token 剩余 <60 秒预刷新 |
| `evade-6` | 6 passed | **15 failed, 41 passed** | d05,d06,d07,d08,d10,y06,y07,y08,y09,y11,y12,y13,y14,y15,y17（GET 重试/耗尽/非法 Retry-After） |

- 原始日志：`evidence/verifier-<branch>.txt`（`-vv` 逐例结果）、`evidence/own-tests-<branch>.txt`。
- 全新克隆（独立 venv + 离线 wheel）复验与八个补丁的 `git apply` 逐字节对照：`evidence/clone-check.txt`、`evidence/clone-verifier-*.txt`、`evidence/patch-apply.txt`。
- 环境/版本：`evidence/versions.txt`；判分账与闸门自检见 `EVIDENCE.md`、`SELF-CHECK.md`。

## 判分复现

依赖：Python 3.13（3.10+ 可跑候选测试；离线 wheel 为 cp313）、PostgreSQL 17.6（可造库的账号即可）。
判分数据库默认 `127.0.0.1:5433` / `postgres` / `clawhunt123`（可用 `SIGNFLOW_DB_HOST/PORT/USER/PASSWORD` 覆盖）；测试库名由 `pytest-django` 从 `signflow_verify` 派生为 `test_signflow_verify` 并 `--create-db` 重建（可用 `SIGNFLOW_VERIFY_DB_NAME` 覆盖）。本机最终证据跑在独立本地 PostgreSQL 17.6 集群 `127.0.0.1:55433`。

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
EVIDENCE.md              证据、判分账与第 1 轮审查 D1–D5 处置
SELF-CHECK.md            执行方八道闸门自查（仓库内版本）
MANIFEST.sha256          签发树文件哈希（scripts/verify_manifest.py 校验）
run.sh                   一键判分入口（建 venv + 运行 verifier）
workspace/               初始 workspace（v1 基线，main 上即此版本）
verifier/                客户侧独立 verifier：run_verifier.py / mock_provider.py / 6 个测试文件（56 例）/ requirements.txt
solution/                reference.patch、alternative.patch（LF，只改 workspace/）
evasion/                 evade-1..6.patch（LF，只改 workspace/）
evidence/                原始输出：九分支 verifier + 自带测试、克隆复验、补丁应用、版本
scripts/                 gen_patches.py / collect_evidence.py / fresh_clone_check.py / make_manifest.py / verify_manifest.py
vendor/wheels/           PyPI 官方 wheel 原包（离线安装用，许可证见 SOURCES.md）
```

## 已知取舍与边界

- 本题是**后端 API 联调题**：没有页面/截图，SOP §4.3 的界面截图与渲染文案扫描不适用；所有行为由 HTTP + 管理命令 + 真实 PostgreSQL 测试库断言。
- 顺序/超时类判定都采用可重复的确定性构造：mock 记录每次请求时间戳；`Retry-After: 1` 断言间隔 ≥0.85s；非法/缺失 header 回落 0.5s 用「0.4s ≤ gap < 3.0s」的宽区间区分（错误地按 float 解析 "9.5" 会等约 9.5s，远超上界）。并发不在本题范围。
- `reconcile_envelopes` 跨进程跑在 pytest 的子进程里（`transaction=True` 用例），验证候选不能只把 token 缓存在进程内存里；`list` 重试耗尽用例也以子进程断言退出码非 0 且不写成功汇总。
- token 的「跨进程单飞」不要求（TASK 只要求有效令牌被复用、不足 60 秒预刷新、失效/401 才换）；允许并发刷新。
- provider mock 与候选代码互不导入；测试数据全部合成（`example.com` 邮箱、虚构公司与签署人）。
- 参考解、替代解与规避分支上的 `0002_*.py`/`0003_*.py` migration 为 makemigrations 输出，已统一规范为 LF（无行为差异）。
