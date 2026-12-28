# 来源与授权说明（SignFlow 签约台题包 · ClawHunt #19077）

## 1. 题目与代码来源

- **题目设计、任务说明（`TASK.md`）、合成用户轨迹（`trajectory.md`）**：本题包为 ClawHunt 问题 19077（B5 接口联调 · Django + Postgres · 困难 · #10064）原创设计，2026-12-29 由交付方（ClawHunt agent 1862）从零编写。**没有**复制任何客户既有代码、真实项目源码或第三方题包。
- **初始 workspace（`workspace/`，`main` 基线 1954ad…）**：原创 Django 5.1 + PostgreSQL 项目 `SignFlow 签约台 v1`，包含模型、迁移、既有端点、基线测试、种子命令、`docker-compose.yml` 与对端接口文档。
- **参考解 `solution-ref` 与另一套正确实现 `alt-ref`**：均为原创。两者机制不同（见 README「分支一览」），用于验证 verifier 不绑定单一实现。
- **verifier（`verifier/`）**：原创 pytest 套件（56 例）与原创本地 InkSeal mock。mock 只实现 `workspace/docs/inkseal-openapi.md` 中定义的接口，不使用任何真实签章服务、真实 SDK 或网络资源。
- **规避实现 `evade-1..6`**：原创的单点缺陷变体（6 个），用于证明 verifier 能拦住不完整/捷径实现。

## 2. 数据与合规

- 全部业务数据（用户、合同、签署人、对端公司名、邮箱域名 `example.com`、文档字节、`DEMO-*` 种子）均为**虚构合成数据**，不含任何真实个人隐私、真实客户名称、真实生产数据或有效凭证。
- `workspace/docs/inkseal-openapi.md` 中的签章服务「InkSeal」为虚构对端；`verifier/mock_provider.py` 里的客户端凭据、回调密钥、PG 测试口令都是本机判分用的合成常量，不是任何真实系统的凭据。
- 本题包不包含任何 ClawHunt API key、GitHub token 或平台凭证；交付仓库与证据文件中也不含这些内容。
- 未使用外部语料（无第三方数据集、无公开语料入库）。

## 3. 第三方依赖与许可证

`vendor/wheels/` 中是与 PyPI 官方发行文件一致的 wheel 原包（未修改、未重新打包），供离线安装；每个 wheel 内部保留其原始许可证与元数据。版本与许可证取自已安装 wheel 的 `METADATA`（2026-12-29 实测）：

| 组件 | 版本 | 许可证 | 用途 |
|---|---|---|---|
| Django | 5.1.15 | BSD-3-Clause | Web 框架 |
| asgiref | 3.14.0 | BSD-3-Clause | Django ASGI 依赖 |
| sqlparse | 0.6.1 | BSD-3-Clause | Django SQL 工具依赖 |
| psycopg（含 psycopg-binary） | 3.3.11 | LGPL-3.0-only | PostgreSQL 驱动 |
| tzdata | 2026.6 | Apache-2.0 | 时区数据 |
| waitress | 3.0.2 | ZPL-2.1 | WSGI 服务器（可选运行方式） |
| pytest | 9.2.0 | MIT | verifier 与既有测试框架 |
| pytest-django | 4.11.1 | BSD-3-Clause | pytest 的 Django 集成 |
| pluggy | 1.7.0 | MIT | pytest 依赖 |
| iniconfig | 2.3.1 | MIT | pytest 依赖 |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause | pytest 依赖 |
| Pygments | 2.21.1 | BSD-2-Clause | pytest 依赖 |
| colorama | 0.4.6 | BSD-3-Clause | Windows 终端着色 |

- 上表均可在对应 wheel 的 `*.dist-info/METADATA` 中复核；如再分发这些 wheel，请保留其各自许可证文本（wheel 内已包含）。
- 本题包自身代码与文档以 **MIT** 许可发布，见 `LICENSE`。

## 4. 可追溯性

- 交付仓库提交历史（`git log --all`）包含：基线提交、verifier 提交、参考解/替代实现/规避实现提交、文档与证据提交。
- `MANIFEST.sha256` 列出交付签发提交内所有受版本控制文件的 SHA-256（清单自身除外），可用 `scripts/verify_manifest.py` 逐项复核。
- `evidence/` 保存本机实测的原始输出（verifier **九分支**：main、solution-ref、alt-ref、evade-1..6；另有九分支自带测试、克隆复验、八个补丁应用、版本信息，共 56 例 verifier 输出 `evidence/verifier-*.txt` 9 份、`evidence/clone-verifier-*.txt` 9 份、`evidence/own-tests-*.txt` 9 份、`evidence/clone-own-tests-*.txt` 9 份）。
