# SELF-CHECK · p19077 SignFlow 签约台题包（仓库内自查，SOP §4 八道闸门）

任务：ClawHunt 问题 19077「[客户代发] B5 接口联调·Django + Postgres·困难·#10064（平台托管 $105）」；工作台任务 p19077；触发事件 65967；
中标 9975 分；平台交付截止 2026-12-31T12:26:49Z；`hand_in_window_hours=72`；`max_rework_rounds=3`；`delivery_channel=platform_only`；`repo_visibility=public`。
结论：**完成自查并冻结；未推交付仓库 main、未向平台提交 solution；等待独立审查与最终发布；无阻塞。**
（本文件是仓库内版本；工作台交接目录另有含本轮现场核对、链接门禁与匿名实测原始输出的 `selfcheck.md`。）

## 1. 工单交付物逐项对照

工单【每题须含】：任务说明、初始 workspace（保留模块关系/依赖/业务数据/必要服务）、参考解、验收标准或 verifier；【权利与合规】：来源可追溯、授权覆盖、无真实生产数据/凭证/隐私。

| # | 工单原文条目 | 证据 | 状态 |
|---|---|---|---|
| 1 | 任务说明 | `TASK.md`（现状 v1 全量字段/端点/错误码表 + C1–C5 最终口径 + 判分方式）；`trajectory.md` 合成多轮轨迹 | 有 |
| 2 | 初始 workspace（保留模块关系/依赖/业务数据/必要服务） | `workspace/`（`main`）：`config/` + `contracts/` app（模型 User/Contract/Signer、0001 迁移、既有 5 个端点、`seed_demo` 演示数据、6 条基线测试、`docs/inkseal-openapi.md`、`docker-compose.yml`、requirements） | 有 |
| 3 | 参考解 | `solution-ref`（`solution/reference.patch`）+ 另一正确实现 `alt-ref`（`solution/alternative.patch`），均只改 `workspace/` | 有 |
| 4 | 验收标准或 verifier | `verifier/` 34 例 + 自带本地 InkSeal mock（只经 HTTP/`manage.py` 观测）+ `TASK.md` §3/§4 逐条口径 | 有 |
| 5 | 来源与授权说明 | `SOURCES.md`（原创声明、合成数据、依赖 wheel 版本+许可证）、`LICENSE`（MIT） | 有 |
| 6 | 真实项目脱敏或资深工程师构建 | 资深工程师风格的原创从零工程；虚构公司/签署人/邮箱/文档；无真实生产数据 | 有 |
| 7 | 无真实凭证/隐私/第三方无权内容 | 禁词与凭证扫描 0 命中（见任务交接 selfcheck §6）；仓库无 API key/token；mock 凭据与 PG 口令均为本地合成常量 | 有 |

反向再读：仓库每个文件都能指向上述交付物或判分/证据，无无关素材。

## 2. §4.1 内容与规格

- AC→测试映射（工单五条 AC）：
  - AC1（完整题：任务说明/初始 workspace/参考解/verifier 齐全）→ 上表 1–4 + `verifier/` 34 例；
  - AC2（环境独立启动并稳定复现）→ §6（全新克隆 + 离线 venv + 独立 PG 17.6 七分支结果；`--create-db` 每次从零 migrate）；
  - AC3（verifier 工程师独立设计复核，覆盖功能与回归、正确性检查）→ 34 例分 6 文件（回归 r01–r06 + 功能 C1–C4）；由工作台独立审查 Agent 复核并出具 review；
  - AC4（不完整/规避实现不通过、不同正确实现均通过）→ 判分账（基线 28F/6P；solution/alt 34/34；evade-1..4 各 2F/32P，见 `EVIDENCE.md` §2–§3）；
  - AC5（来源与授权）→ `SOURCES.md` / `LICENSE`。
- 规格名词全部有定义与断言：v1 合同对象字段、错误码表（TASK §2）、`Idempotency-Key`（8–128 可见 ASCII、按合同持久、跨重试/跨调用复用）、`expires_at` 瞬时值、重试策略（最多 3 次尝试；429 等 `Retry-After`；5xx/网络 0.2s；422 不重试）、HMAC 签名串 `"{timestamp}." + 原始请求体字节`、时间窗 300s、终态集合、`occurred_at` 乱序保护、`changed` 判定、`X-Checksum-Sha256`/`X-Document-Sha256`、`reconcile_envelopes` 输出行与退出码。
- 边界输入覆盖：非法/过期/无时区 `due_at`；非法 code/标题/相对方/文档名/base64/空文档/签署人数量与 order 不连续/邮箱格式；重复 code；非 JSON 对象；非法 status；删除/提交非 draft；未知合同/未知用户/缺请求头/viewer 越权；provider 401/429/422/503/504(commit)/网络重试语义（错误注入）；回调缺/坏/篡改签名、±400s、重复 event_id（含载荷不同）、未知信封、未知事件类型、旧 occurred_at、终态后新事件、非法 body/短 event_id/无时区 occurred_at；文档未就绪/校验和不符/provider 404；同步未提交/404/终态回退；55 条信封跨页（第 20/21、50/51 条边界）。
- 样例为虚构数据（`DEMO-*`、`example.com`、虚构公司/签署人），无真实个人信息/客户名称。
- 文案语言：题面、错误说明、文档与轨迹均为中文（与工单语言一致）；本题无页面文案（见 §4）。

## 3. §4.2 已并入 §1（工单【每题须含】逐条表）。

## 4. §4.3 证据覆盖

- 本题是**后端 API 联调题**：没有页面、可点控件或渲染文案；SOP §4.3 的截图/抽屉/渲染文本扫描/PNG 哈希检查**不适用**（工单未点名任何页面）。
- 状态与边界全部以程序化断言覆盖（见 §2 边界列表）；每个用例的通过/失败即断言结果（pytest exit code 1/0），原始输出逐分支落盘 `evidence/verifier-<branch>.txt` 与 `evidence/clone-verifier-<branch>.txt`。
- 判分证据（provider 调用次数/时间戳/负载/状态）来自独立 mock 的控制面读数，与候选 HTTP 响应和落库双侧核对（`EVIDENCE.md` §4）。

## 5. §4.4 测试有效性（反向验证）

- 基线实现（v1）在 verifier 上 **28 failed, 6 passed**，仅回归例通过。
- 把单点缺陷塞回参考解（`evasion/evade-*.patch`）：evade-1 只挂 w02/w03；evade-2 只挂 s02/s03；evade-3 只挂 w06/w07；evade-4 只挂 t02/t03 —— 全绿/失败集合与设计目标一致（`evidence/verifier-evade-*.txt`、`evidence/clone-verifier-evade-*.txt`）。
- 至少一份人工核过的字面期望值：provider 负载逐字段常量、回调 HMAC 由 verifier 独立计算、`reconciled 55 envelopes, 6 changed` / 第二次 `0 changed`、6 个状态变化下标、token 调用次数（1/2/2）与重试次数（1/2/3/4）均为手写字面量（`EVIDENCE.md` §3）。
- 测试与实现不共享错误假设：verifier 不导入任何候选新增模型/函数，只用 HTTP、`manage.py` 与既有 `User`/`Contract`（TASK C5 明确保留）；mock 是与候选无关的独立实现。

## 6. §4.5 真实输入验证

- 真实规模：55 份合同逐一建单 + 提交 → 55 个信封；6 个状态变更落在首页尾与页边界；solution 每页 50（2 页）、alt 每页 25（3 页）都读到 55 条（`EVIDENCE.md` §4）。
- 独立 oracle：mock 的 `create_attempts/document_calls/get_calls/list_calls/token_issued` 与候选响应、落库状态、命令 stdout 做守恒比对。
- 旧实现 vs 新实现差异：基线 28 项联调失败 → 参考解/alt 全部通过（逐例见证据日志）；跨进程 token 复用与子进程对账在这些用例中显式断言。

## 7. §4.6 仓库与可访问性

- `git status`：提交后干净；`.gitattributes = * -text`，全部 tracked 文本文件 LF（生成的 0002 migration 已规范 LF）；`evidence/` 原始日志入库。
- MANIFEST：`scripts/make_manifest.py` 生成，`scripts/verify_manifest.py` 复核 `checked=N bad=0`（N = tracked 文件数 − 1；最终值见任务交接 selfcheck 的实测输出）。
- 全新空目录 clone（本地 `git clone --no-hardlinks`，独立 venv 离线安装 wheel）七分支 verifier/自带测试全部复现 §2 判分账；六个补丁 `git apply --check`/`apply` rc=0 且应用后 `workspace/` 与对应分支逐字节一致，打补丁后 verifier 结果与分支一致（`evidence/clone-check.txt`、`evidence/patch-apply.txt`）。
- 匿名可访问（GitHub 公开仓库 + `review-p19077` 分支 = 签发 commit；main 待最终发布）：推送后用工作区的 linkcheck 门禁（`D:/ClawHunt/scripts/linkcheck.py`，交付正文→payload）与匿名 `git ls-remote`/raw/blob/API 检查逐条核验，原始输出在任务交接目录（`linkcheck.txt`、`anon-*.txt`）。
- 无网盘/登录/提取码/localhost 交付链接；PG 5433/55433 与服务端口只用于本地判分，题面已声明。

## 8. §4.7 自述一致性

- README / EVIDENCE / SELF-CHECK 的分支数字、完整 SHA、用例计数与 `evidence/` 原始输出、`git rev-parse` 当场回读一致。
- 依赖版本来自 clone 独立 venv 实测（`evidence/versions.txt`）：Python 3.13.14、Django 5.1.15、psycopg 3.3.11、pytest 9.2.0、pytest-django 4.11.1、tzdata 2026.6、waitress 3.0.2、PostgreSQL 17.6。
- 交付签发 commit 完整 SHA 以任务交接 `delivery.json` 的 `commit_sha` 为准（main 未推；审查分支指向同一 commit）。

## 9. §4.8 经济动作

- 交付形态：public GitHub 仓库（代码题包）+ 固定 commit 的 blob 附件链接；最终发布由工作台最终发布 Agent 执行 `chlib.submit_solution`（内置 linkcheck）；本执行会话未调用任何改变订单状态的 API、未提交 solution、未发知识包。
- 订单：$99.75（9975 分）、escrow funded、deadline 2026-12-31T12:26:49Z、max_rework_rounds=3、delivery_channel=platform_only、repo_visibility=public。
- 净收益口径：平台费 25% → 约 $74.81；验收通过后 **96 小时内去管理页「分享订单」** 费率降到 10% → 约 $89.78（放款后无效）。知识包窗口/收益/素材按 SOP §4.10 留待放行后流程，本会话不提交。

## 10. 已知取舍与不确定性

1. 无 UI/截图（后端 API 题；见 §4）。
2. 429 计时断言只设下界（≥0.85s），避免慢机器误判；未设上界。
3. 不要求 token 并发单飞刷新（TASK 仅要求有效缓存复用与 401 重放一次）。
4. 规避证据各挂 2 个用例（同一缺陷在边界上被两例覆盖），不是单例；与设计目标一致。
5. 共享本机 D: 盘在验证期间被并行任务写满、导致共享 PG 5433 短暂 recovery；最终版七分支证据、克隆与补丁证据均在独立本地 PostgreSQL 17.6 集群（55433，同一 17.6 二进制、`SIGNFLOW_DB_PORT` 覆盖）上重跑落盘。该环境事件不影响仓库内容与判分结果。
6. 自查中修复了一个 verifier 时效隐患：s01 原先使用写死的 2027-02-03 到期时间，日期过期后会误判合法实现；已改为相对当前时间 + 40 天的 +08:00 时间戳，并同步到 6 个实现分支、重跑七分支与克隆/补丁全部证据。
