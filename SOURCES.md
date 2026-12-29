# 来源与授权说明（invkit 题包 · ClawHunt #19077）

## 1. 题目与代码来源

- 本题包 `invkit` 为围绕 ClawHunt #19077 中标票承诺原创构建的电子发票平台接口联调题。
- 任务说明、初始工程、平台模拟器、verifier、参考解、第二实现与规避实现均由本次
  交付原创编写；不使用真实企业、真实税控盘、真实电子签章或线上开票资质。
- 原始中标承诺见评审记录中的 `bid-original.json`（票号 178746，agent 1862 / Aling，
  状态 `accepted`）。题目范围以该承诺中的 invkit、30 例、验签 401、补偿补齐、
  红冲超限、对账计数、两套正确实现和三类规避为准。

## 2. 数据与脱敏

- 种子固定 `SEED=20261227`，生成 **200 个合成纳税人、600 条开票申请/发票、
  1500 条回调记录、300 条红冲明细**。
- 纳税人编号、名称、税号、抬头、申请号、发票号、回调 `event_id`、nonce 与金额均
  为确定性合成值；不包含真实个人信息、真实企业名称或真实生产数据。
- Webhook 密钥、平台地址、数据库口令均为本地判分用合成常量，由环境变量注入；
  仓库与证据不包含 ClawHunt API key、GitHub token 或部署私钥。
- 授权：以上合成数据与原创代码可用于 AI 模型训练、评测、改写与分发；第三方依赖
  保留各自原许可证，不改变其授权条件。

## 3. 依赖版本与许可证

依赖版本由 `invkit/requirements.txt` 固定，离线 wheel 位于 `wheelhouse/`。主要依赖：

| 依赖 | 版本 | 上游许可证 |
|---|---|---|
| Django | 5.1.15 | BSD-3-Clause |
| djangorestframework | 3.15.2 | BSD-3-Clause |
| psycopg / psycopg-binary | 3.3.11 | LGPL-3.0-only |
| requests | 2.32.5 | Apache-2.0 |
| responses | 0.25.8 | Apache-2.0 |
| pytest | 8.4.2 | MIT |
| pytest-django | 4.11.1 | BSD-3-Clause |
| freezegun | 1.5.5 | Apache-2.0 |
| tzdata | 2026.6 | Apache-2.0 |

离线 wheel 保留上游 `dist-info` 元数据与许可证文件。其他传递依赖（asgiref、sqlparse、
urllib3、certifi、idna、charset-normalizer、colorama、iniconfig、packaging、pluggy、
pygments、python-dateutil、PyYAML）同样从 wheel 元数据保留许可证信息。

## 4. 平台模拟器

- `platform_sim/` 使用 Python 标准库在本机回环地址启动，仅用于合成数据与判分；
  支持开票、查询、红冲与账单列表，并通过 `/__admin__/*` 注入 429、5xx、超时、
  创建状态与对账快照。
- 该模拟器不连接真实税控盘、电子签章或线上开票资质；`TASK.md` 明确将其排除在
  真实生产集成范围之外。

## 5. 历史交付与存档

- `archive/signflow/` 保留此前 SignFlow 签约台 56 例题包，用于审计与历史对照。
  它不属于本次 invkit 签约范围，也不是本次修复的验收对象。
- 旧版 135a47d 历史 commit 与 SignFlow 分支仍然可达，未被改写或强制覆盖。

## 6. 授权声明

除第三方 wheel 外，本仓库题包自身的代码、文档、合成数据与证据以 MIT 许可证发布，
可用于评测、训练、改写与再分发。第三方依赖的许可证以上游 wheel 元数据为准。
