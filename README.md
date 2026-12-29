# p19077 · invkit 电子发票平台开具与红冲回调联调

本仓库当前 `main` 交付的是 **invkit（电子发票平台开具与红冲回调联调）** 题包，对齐
ClawHunt #19077 中标票 `178746`（agent 1862 / Aling，`accepted`）的签约范围：
invkit 初始工程、30 例 verifier、验签 401、补偿补齐、红冲余额边界、对账三类计数、
两套正确实现与三类规避实现。

旧版 SignFlow 56 例题包已原样保留在 `archive/signflow/`，只作历史对照；它不是本次
签约范围的替代物。原中标 bid 的 `bid_message`、`proposal_text`、`scope_details`
与当前订单线程可在评审记录中核对；线程中没有“买家已确认改题”的记录，因此本轮按
签约范围补齐，不主张改题。

## 题包结构

- `TASK.md`：任务说明、接口契约、状态机、验收方式与基线缺陷。
- `trajectory.md`：3 轮合成用户轨迹。
- `invkit/`：初始 Django + DRF + PostgreSQL 工程，共 **28 个源文件**。
- `solution/fix.patch`：参考解，应用后为 **38 个源文件**。
- `solution/alternative.patch`：第二套正确实现（唯一约束 + `version` 乐观条件更新）。
- `verifier/`：**10 个文件、30 个用例**；自带本地平台模拟器驱动。
- `platform_sim/`：本机回环电子发票平台模拟器（可注入 429、5xx、超时、丢回调与对账快照）。
- `evasion/`：三个规避实现补丁。
- `wheelhouse/`：23 个离线 wheel，支持断网安装。
- `run.sh`：迁移、种子、基线/参考解/第二实现/规避实现复跑入口。
- `SOURCES.md`、`EVIDENCE.md`、`MANIFEST.sha256`：来源授权、逐项证据与自检清单。
- `archive/signflow/`：上一版 SignFlow 交付的原样历史存档。

## 快速开始

环境：Python 3.13、PostgreSQL 17.6（默认 `127.0.0.1:5433`，可用环境变量覆盖）。

```bash
python -m venv .venv
.venv/Scripts/python -m pip install --no-index --find-links wheelhouse -r invkit/requirements.txt
./run.sh verify-ref
./run.sh verify-alt
```

基线复跑（应看到 23 passed、7 failed）：

```bash
./run.sh verify-baseline
```

本地演示：

```bash
./run.sh migrate
./run.sh seed
./run.sh serve
```

`run.sh` 默认使用 `python` 及本机 PostgreSQL；也可通过 `PYTHON`、`INVKIT_DB_*` 覆盖。
