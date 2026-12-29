# invkit 电子发票平台开具与红冲回调联调（初始工程 v1）

【19077 invkit 电子发票平台 · 接口联调】Django 5.1 + DRF 3.15 + PostgreSQL 17.

这是电子发票适配层的 v1 原型。项目已经有纳税人、开票申请/发票、红冲明细、
回调留档、平台 HTTP 客户端和三类对账的骨架，但仍有若干验收缺陷，需要按
`TASK.md` 完成修复。

## 运行

- 依赖：`python -m pip install -r requirements.txt`，或使用仓库根目录 wheelhouse 离线安装。
- 环境变量：`INVKIT_DB_NAME` / `INVKIT_DB_USER` / `INVKIT_DB_PASSWORD` /
  `INVKIT_DB_HOST` / `INVKIT_DB_PORT`；`INVKIT_PLATFORM_URL`；
  `INVKIT_WEBHOOK_SECRET`。
- 数据库：PostgreSQL。
- 迁移：`python manage.py migrate`
- 种子：`python manage.py seed_invoice`
- 启动：`python manage.py runserver 0.0.0.0:8208`
- 轮询补偿：`python manage.py poll_pending_invoices`
- 对账：`python manage.py reconcile_invoices --date 2026-12-27`

平台模拟器由仓库根目录 `platform_sim` 提供，默认监听 `127.0.0.1:8209`。
