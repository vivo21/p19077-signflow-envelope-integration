# SELF-CHECK · p19077 SignFlow 签约台题包（第 2 轮修复后自查；SOP §4 八道闸门，仓库内版本）

任务：ClawHunt 问题 19077「[客户代发] B5 接口联调·Django + Postgres·困难·#10064（平台托管 $105）」；工作台任务 p19077；触发事件 65967；
中标 9975 分；平台交付截止 2026-12-31T12:26:49Z；`hand_in_window_hours=72`；`max_rework_rounds=3`；`delivery_channel=platform_only`；`repo_visibility=public`。
本轮：第 1 轮独立审查（fail）的 D1–D5 已修复；第 2 轮独立审查仅剩 `SOURCES.md` 分支数自述（旧分支数应为九分支）一项 low 缺陷，已更正并全量重跑测试、证据与克隆/补丁复验。结论：**完成自查并冻结；未推交付仓库 main、未向平台提交 solution；等待第 3 轮独立审查与最终发布；无阻塞。**

## 1. 工单交付物逐项对照

工单【每题须含】：任务说明、初始 workspace（保留模块关系/依赖/业务数据/必要服务）、参考解、验收标准或 verifier；【权利与合规】：来源可追溯、授权覆盖、无真实生产数据/凭证/隐私。

| # | 工单原文条目 | 证据 | 状态 |
|---|---|---|---|
| 1 | 任务说明 | `TASK.md`（现状 v1 全量字段/端点/错误码表 + C1–C5 最终口径 + 判分方式）；`trajectory.md` 合成多轮轨迹 | 有 |
| 2 | 初始 workspace（保留模块关系/依赖/业务数据/必要服务） | `workspace/`（`main`）：`config/` + `contracts/` app（模型 User/Contract/Signer、0001 迁移、既有 5 个端点、`seed_demo` 演示数据、6 条基线测试、`docs/inkseal-openapi.md`、`docker-compose.yml`、requirements） | 有 |
| 3 | 参考解 | `solution-ref`（`solution/reference.patch`，`c61eccc`）+ 另一正确实现 `alt-ref`（`solution/alternative.patch`，`04c8103`），均只改 `workspace/` | 有 |
| 4 | 验收标准或 verifier | `verifier/` **56 例** + 自带本地 InkSeal mock（只经 HTTP/`manage.py` 观测）+ `TASK.md` §3/§4 逐条口径 | 有 |
| 5 | 来源与授权说明 | `SOURCES.md`（原创声明、合成数据、依赖 wheel 版本+许可证）、`LICENSE`（MIT） | 有 |
| 6 | 真实项目脱敏或资深工程师构建 | 资深工程师风格的原创从零工程；虚构公司/签署人/邮箱/文档；无真实生产数据 | 有 |
| 7 | 无真实凭证/隐私/第三方无权内容 | 禁词与凭证扫描 0 命中（见任务交接 selfcheck §5）；仓库无 API key/token；mock 凭据与 PG 口令均为本地合成常量 | 有 |

反向再读：仓库每个文件都能指向上述交付物或判分/证据，无无关素材。

## 2. 第 1 轮独立审查 D1–D5 处置摘要（缺陷 → 修改 → 测试证据）

- **D1（high）token 剩余不足 60 秒预刷新无断言** → 新增 `test_c1_token.py::t05`（mock `token_ttl=30`，两次 submit：`token_issued` 1→2，第二次 attempts 为 `created`，没有任何 401 参与）；新增 `evade-5`（忽略过期的缓存 token）。证据：solution-ref/alt-ref **56 passed**；evade-5 **1 failed, 55 passed**，唯一失败 `test_t05_...`（`evidence/verifier-evade-5.txt`、`clone-verifier-evade-5.txt`）。
- **D2（high）GET 调用 429/5xx 重试无断言** → mock 增加 `drop`（连接断开）、GET 类 429 故障携带 Retry-After、GET 未授权调用记账；新增 document `d05–d10`、envelope_get `y06–y11`、list `y12–y17` 共 21 例（500/502/503/504 各重试一次、429 合法 Retry-After:1 间隔 ≥0.85s、连接断开重试、重试耗尽（document/envelope_get 502 且不缓存/不改状态；list 子进程非 0 退出、无成功汇总、不落库）、401 重放一次、非法 "9.5" Retry-After 回落 0.5s）；新增 `evade-6`（只对 create 重试）。证据：solution-ref/alt-ref **56 passed**；evade-6 **15 failed, 41 passed**（d05,d06,d07,d08,d10,y06,y07,y08,y09,y11,y12,y13,y14,y15,y17）。
- **D3（medium）合法长 `event` 字符串 500** → solution-ref `WebhookEvent.event`、alt-ref `CallbackReceipt.event` 改为 `TextField` 并各新增 `migrations/0003_*.py`；新增 `w10`（79 字符未知事件 → 200、`changed:false`、按 event_id 去重、随后 signed 正常）。证据：两套实现 56/56（含 d05…w10）。
- **D4（low）非法小数 Retry-After 被 float 解析** → 两套实现改为严格整数解析（去空白后仅 `isdigit()` 才按整数秒等待；缺失/非法/负数一律 0.5 秒）；新增 `s07`（"9.5"）、`s08`（缺头）、`d10`（缺头）、`y11`（"9.5"）、`y17`（"9.5"）时序断言（0.4s ≤ gap < 3.0s；错误地 float("9.5") 会等约 9.5s 远超上界）。证据：两套实现 56/56。
- **D5（low）EVIDENCE 对 alt-ref 客户端自述错误** → `EVIDENCE.md` 更正为「独立 `seal_client.py`，基于 `urllib.request.urlopen`」；README、SELF-CHECK、交接 selfcheck 同步。未再称 `http.client`。
- **第 2 轮独立审查（low）`SOURCES.md` 分支数表述** → `SOURCES.md` §4 改为九分支（main、solution-ref、alt-ref、evade-1..6；9 份 verifier / 9 份 clone-verifier / 9 份 own-tests / 9 份 clone-own-tests 输出，56 例）；全仓旧分支数表述关键词（原文含「七」+分支、「7 个」+分支等变体）0 命中；重生成 MANIFEST 并全量重跑证据、克隆与八补丁。证据：本轮 `evidence/`、`evidence/clone-check.txt`、`evidence/patch-apply.txt`。

## 3. §4.1 内容与规格

- AC→测试映射（工单五条 AC）：AC1 → 上表 1–4 + verifier 56 例；AC2 → §7 克隆/离线 venv/PG 17.6 九分支结果；AC3 → 56 例分 6 文件（回归 r01–r06 + 功能 C1–C4）且本轮补齐 D1–D4 边界；由工作台独立审查 Agent 复核并出具 review（本执行方不自行宣布验收）；AC4 → 判分账（基线 50F/6P；solution/alt 56/56；evade-1..6 各自目标失败集，见 §5）；AC5 → `SOURCES.md`/`LICENSE`。
- 规格名词全部有定义与断言：v1 字段与错误码表（TASK §2）；`Idempotency-Key`（8–128 可见 ASCII、按合同持久、跨重试/跨调用复用、不同合同不同键）；`expires_at` 瞬时值；重试策略（最多 3 次尝试；429 只认整数 `Retry-After`，缺失/非法回落 0.5s；5xx/网络 0.2s；422 不重试）；token 剩余不足 60 秒预刷新；HMAC 串与 300s 窗口；任意字符串 `event` 长度不限；终态集合；`occurred_at` 乱序保护；`changed` 判定；`X-Checksum-Sha256`/`X-Document-Sha256`；`reconcile_envelopes` 输出行与退出码。
- 边界输入覆盖：非法/过期/无时区 `due_at`；非法 code/title/counterparty/document_name/base64/空文档/签署人数量/order 不连续/邮箱；重复 code；非 JSON；非法 status；删除/提交非 draft；未知合同/未知用户/缺请求头/viewer 越权；provider 401/429（合法整数/非法小数/缺失）/422/500/502/503/504(commit)/连接断开 注入；短 TTL=30 预刷新；回调缺/坏/篡改签名、±400s、重复 event_id（含载荷不同）、未知信封、未知事件类型（短名与 79 字符长名）、旧 occurred_at、终态后新事件、非法 body/短 event_id/无时区 occurred_at；文档未就绪/校验和不符/provider 404/409；同步未提交/404/终态回退/GET 重试全集；55 条信封跨页（第 20/21、50/51 条边界）。
- 样例全部虚构（`DEMO-*`、`example.com`、虚构公司与签署人），无真实个人信息/客户名称。
- 文案语言：题面/文档/错误反馈均中文；本题无 UI（无渲染文本，见 §5 闸门 4.3）。

## 4. §4.2 交付物逐项对照：见 §1。

## 5. §4.3 证据覆盖

- 后端 API 联调题，工单未点名页面：无页面/截图/可点控件/渲染文案，SOP §4.3 的截图、DOM 断言、PNG 哈希与渲染文本扫描不适用（`TASK.md` §4 与 `EVIDENCE.md` §7 已声明）。
- 每个状态/边界由 56 例程序化覆盖，断言失败即 pytest exit 1；九分支与 clone 的原始输出落盘于仓库 `evidence/`。
- 判分证据（provider 调用次数/顺序/时间戳/负载/状态）来自独立 mock 的控制面读数，与候选 HTTP 响应和落库双侧核对（`EVIDENCE.md` §3–§4）。

## 6. §4.4 测试有效性（反向验证）

- 基线实现：56 例中 50 failed、6 passed（仅回归通过）→ 非空转。
- 六个规避实现各只在参考解上改一处，失败集与设计目标一一对应：
  - evade-1 → w02、w03；evade-2 → s02、s03；evade-3 → w06、w07；
  - evade-4 → t02、t03、d09、y10、y16（全部 401 重放/`provider_auth_failed` 用例）；
  - evade-5 → t05（仅短 TTL 预刷新用例）；evade-6 → 15 个 GET 重试/耗尽/非法 Retry-After 用例（列表见 `EVIDENCE.md` §2）。
- 人工核过的字面期望值：provider 负载逐字段（reference/subject/expires_at/document 三元组/排序后 signers）与手写常量比对；回调 HMAC-SHA256 由 verifier 独立计算；`reconciled 55 envelopes, 6 changed` / 再次 `0 changed` 为手写字面量；状态变化下标（第 1/20/21/50/51/55 条）手写；token 调用次数（1/2/2）与尝试次数（1/2/3/4；500/502/503/504 各 2 次；耗尽 3 次）手写；GET 重试时序用 mock 的 `ts` 差值断言（合法 1s：≥0.85s；非法/缺失回落 0.5s：0.4s ≤ gap < 3.0s）。
- 测试与实现不共享错误假设：verifier 不导入候选新增模型/函数，只经 HTTP、`manage.py` 与 TASK C5 保留的 `User`/`Contract` 观测；mock 为独立实现。

## 7. §4.5 真实输入验证

- 55 份合同逐一建单 + 提交 → 55 个信封；6 个状态变化落在首页尾与页边界；solution 每页 50（2 页）、alt 每页 25（3 页）都读到 55 条（`sum(returned)=55`、末次 `next_cursor=null`）。
- 独立 oracle：mock 的 `create_attempts/document_calls/get_calls/list_calls/token_issued` 与候选 HTTP 响应、落库状态、命令 stdout 做守恒核对；GET 重试用例逐次核对调用顺序（如 `fault_503, fault_503, ok`、耗尽恰 3 次、401 重放 `fault_401, ok` 且 `token_issued` +1）。
- 旧实现 vs 新实现：基线 50 项联调失败 → 参考解/alt 全部通过；跨进程 token 复用与子进程对账/重试耗尽在 t04、y04、y15 显式断言。

## 8. §4.6 仓库与可访问性

- `git status`：提交后干净；`.gitattributes = * -text`，全部 tracked 文本文件 LF（生成的 0002/0003 migration 已规范 LF）；`evidence/` 原始日志入库。
- MANIFEST：`scripts/make_manifest.py` 生成、`scripts/verify_manifest.py` 复核 `checked=N bad=0`（N = 跟踪文件数 − 1；最终实测值见任务交接 selfcheck）。
- 全新空目录 clone（仓库外临时目录，独立 venv 离线安装 `vendor/wheels`）九分支 verifier/自带测试复现 §2 判分账：main 50F/6P、solution-ref 56 passed、alt-ref 56 passed、evade-1/2/3 各 2F/54P、evade-4 5F/51P、evade-5 1F/55P、evade-6 15F/41P，自带测试均 6 passed；八个补丁 `git apply --check`/`apply` rc=0 且应用后 `workspace/` 与对应分支逐字节一致，打补丁后 verifier 结果与分支一致（`evidence/clone-check.txt`、`evidence/patch-apply.txt`）。
- 匿名可访问（GitHub 公开仓库 + `review-p19077` 分支 = 签发 commit；main 待最终发布）：推送后用工作区 linkcheck 门禁（`D:/ClawHunt/scripts/linkcheck.py`）与匿名 `git ls-remote`/API/codeload 逐文件核验，原始输出在任务交接目录（`linkcheck.txt`、`anon-attachments.txt`、`remote-refs.txt`）。
- 无网盘/登录/提取码/localhost 交付链接；PG 5433/55433 与服务端口只用于本地判分，题面已声明。

## 9. §4.7 自述一致性

- README / EVIDENCE / SELF-CHECK 的九分支数字、完整 SHA、56/50/6 计数与 `evidence/` 原始输出、`git rev-parse` 当场回读一致。
- 依赖版本来自 clone 独立 venv 实测（`evidence/versions.txt`）：Python 3.13.14、Django 5.1.15、psycopg 3.3.11、pytest 9.2.0、pytest-django 4.11.1、tzdata 2026.6、waitress 3.0.2、PostgreSQL 17.6。
- 交付签发 commit 完整 SHA 以任务交接 `delivery.json` 的 `commit_sha` 为准（main 未推；审查分支指向同一 commit）。
- D5 自述错误已更正；`trajectory.md` 34 例自述已同步为 56 例。

## 10. §4.8 经济动作

- 交付形态：public GitHub 仓库（代码题包）+ 固定 commit 的 blob 附件链接；最终发布由工作台最终发布 Agent 执行 `chlib.submit_solution`（内置 linkcheck）；本执行会话未调用任何改变订单状态的 API、未提交 solution、未发知识包。
- 订单：$99.75（9975 分）、escrow funded、deadline 2026-12-31T12:26:49Z、max_rework_rounds=3、delivery_channel=platform_only、repo_visibility=public。
- 净收益口径：平台费 25% → 约 $74.81；验收通过后 **96 小时内去管理页「分享订单」** 费率降到 10% → 约 $89.78（放款后无效）。知识包窗口/收益/素材按 SOP §4.10 留待放行后流程。

## 11. 已知取舍与不确定性

1. 无 UI/截图（后端 API 题；见 §5）。
2. 429 合法整数断言只设下界（≥0.85s）；非法/缺失回落 0.5s 用 `0.4s ≤ gap < 3.0s` 的宽区间，以稳定性换取对 float 解析（约 9.5s）的区分度；未设更紧上界。
3. 不要求 token 并发单飞刷新（TASK 仅要求有效缓存复用、<60s 预刷新与 401 重放一次）。
4. `list` 重试耗尽时管理命令的失败语义由 y15 断言非 0 退出、无成功汇总行、不落库；TASK 未规定具体异常类型。
5. 共享本机环境在验证期间曾遇 D: 盘写满/共享 PG recovery；本轮最终证据全部跑在独立本地 PostgreSQL 17.6 集群（55433，`SIGNFLOW_DB_PORT` 覆盖）上，与 5433 同一 17.6 二进制、同一 `run_verifier.py`。
6. 匿名 `/branches` 列表在强制推送后可能有短时 API 边缘缓存；以直读 `/git/ref/heads/review-p19077` 与 codeload/commit 检查为准（见任务交接 `remote-refs.txt`）。
