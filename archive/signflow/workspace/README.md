# SignFlow 签约台（v1 初始 workspace）

【19077 SignFlow 签约台 · 接口联调】初始工程（Django 5.1 + PostgreSQL）。

SignFlow 是内部合同签约台：法务在这里建合同、选定签署人并查看签署进度。当前版本（v1）只实现了本地合同流转；与对端电子签章服务 **InkSeal** 的接口联调尚未开始：
`POST /api/contracts/<id>/submit/` 目前只是把状态从 `draft` 改成 `sent` 的本地桩，没有调用任何外部服务，也没有回调、文档下载与对账能力。

任务说明与最终验收口径见仓库根目录的 `TASK.md`（本目录的上一级）；InkSeal 的接口契约见 `docs/inkseal-openapi.md`。

## 快速开始

环境：Python 3.10+、PostgreSQL（v1 在 PostgreSQL 17.6 上验证）。

```
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt      # Linux/macOS 用 .venv/bin/python
```

数据库连接（均为环境变量，带默认值）：

| 变量 | 默认值 |
|---|---|
| `SIGNFLOW_DB_NAME` | `signflow` |
| `SIGNFLOW_DB_USER` | `signflow` |
| `SIGNFLOW_DB_PASSWORD` | `signflow_dev` |
| `SIGNFLOW_DB_HOST` | `127.0.0.1` |
| `SIGNFLOW_DB_PORT` | `5432` |

本地库可以 `docker compose up -d` 起（按默认值）；也可以指向任意 PostgreSQL 并设置上述变量。

```
python manage.py migrate
python manage.py seed_demo
python -m pytest                       # 既有基线测试
python manage.py runserver 0.0.0.0:8000
```

## v1 端点与规则

身份：请求头 `X-User-Id`（整数用户 id，对应 `contracts.User`）。`legal` 可写，`viewer` 只读。

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/contracts/` | 任意用户 | 列表，`?status=` 过滤，按 `id` 升序 |
| GET | `/api/contracts/<id>/` | 任意用户 | 详情 |
| POST | `/api/contracts/` | `legal` | 新建合同（`code/title/counterparty/due_at/document_name/document_base64/signers`） |
| DELETE | `/api/contracts/<id>/` | `legal` | 仅 `draft` 可删 |
| POST | `/api/contracts/<id>/submit/` | `legal` | 仅 `draft` 可提交；v1 本地桩，直接把状态置 `sent` |

合同对象字段、校验规则与错误码的完整口径见 `../TASK.md` §2。

## 库表

- `contracts_user(id, name, role)`
- `contracts_contract(id, code, title, counterparty, status, due_at, document_name, document_bytes, document_sha256, document_size, created_at, updated_at)`
- `contracts_signer(id, contract_id, name, email, order)`

## 测试

`contracts/tests/test_baseline.py` 覆盖新建/校验/列表过滤/详情/删除/提交权限与状态、种子命令幂等。这些是必须保持的回归行为，请勿删除或改弱断言。
