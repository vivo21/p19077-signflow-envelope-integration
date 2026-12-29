# InkSeal 电子签章开放接口（合作方契约）

InkSeal 是 SignFlow 的对端电子签章服务。本文是它的接口契约（判分环境用同契约的本地 mock 实现）。
基地址来自环境变量 `SIGNFLOW_INKSEAL_URL`（无尾斜杠）。所有请求/响应均为 JSON，二进制下载响应除外。

## 1. 访问令牌

`POST {base}/openapi/token`

请求 JSON：

```
{"grant_type": "client_credentials", "client_id": "<client_id>", "client_secret": "<client_secret>"}
```

成功 `200`：

```
{"access_token": "<opaque>", "token_type": "Bearer", "expires_in": 3600}
```

`expires_in` 为秒数。凭据错误返回 `401 {"error": "invalid_client"}`。

除令牌端点外，下文所有 `/openapi/v1/*` 请求都必须带 `Authorization: Bearer <access_token>`。
令牌无效、过期或已被撤销时返回 `401 {"error": "invalid_token"}`。

令牌 `expires_in` 可能短于默认值；SignFlow 需要按 `expires_at = now + expires_in` 自行判断何时刷新。
令牌失效的服务端判定与 SignFlow 的本地过期判断互相独立，因此即使本地认为未过期，也可能收到 401。

## 2. 创建签署信封

`POST {base}/openapi/v1/envelopes`

请求头：

- `Authorization: Bearer <access_token>`
- `Idempotency-Key: <8–128 个可见 ASCII 字符>`（必填）

请求 JSON：

```
{
  "reference": "HT-2027-0001",
  "subject": "年度框架协议",
  "expires_at": "2027-01-15T08:00:00+00:00",
  "document": {"filename": "contract.pdf", "size": 1234, "sha256": "<64 位小写十六进制>"},
  "signers": [{"name": "甲", "email": "jia@example.com", "order": 1}, {"name": "乙", "email": "yi@example.com", "order": 2}]
}
```

约束：`reference` 非空；`signers` 的 `order` 必须恰好为 `1..N`；`expires_at` 必须是晚于当前时间的带时区 ISO 8601；`document.sha256` 为 64 位小写十六进制；`expires_at` 格式或取值非法返回 `422 {"error":"invalid_envelope"}`。

幂等语义：

- 同一个 `Idempotency-Key` + 语义等价的 JSON 请求体（对象字段比较，与键顺序、空白无关）重复发送：不会新建信封，返回 `200` 与**第一次创建的那个信封对象**（可能是在第一次响应丢失后重发）。
- 同一个 `Idempotency-Key` 但请求体语义不同：返回 `409 {"error": "idempotency_conflict"}`。
- 不同的 `Idempotency-Key` 各自创建新信封。

首次成功 `201`，响应体（信封对象）：

```
{
  "envelope_id": "env_3f6a…",
  "reference": "HT-2027-0001",
  "subject": "年度框架协议",
  "status": "sent",
  "created_at": "2026-12-29T01:02:03.123456+00:00",
  "signed_at": null,
  "declined_at": null,
  "voided_at": null
}
```

`status` 取值：`sent` / `signed` / `declined` / `voided`。`signed_at`、`declined_at`、`voided_at` 只有对应状态发生时才非空。

## 3. 查询单个信封

`GET {base}/openapi/v1/envelopes/{envelope_id}`

成功 `200` 返回信封对象（字段同上）。不存在返回 `404 {"error":"not_found"}`。

## 4. 下载已签署文档

`GET {base}/openapi/v1/envelopes/{envelope_id}/document`

仅 `status=signed` 且文档已生成时可下载：成功 `200`，`Content-Type: application/pdf`，响应头 `X-Checksum-Sha256: <响应体 SHA-256 的 64 位小写十六进制>`，响应体为 PDF 字节。信封不存在返回 `404 {"error":"not_found"}`；尚未签署或文档未就绪返回 `409 {"error":"document_not_ready"}`。

## 5. 分页列出信封（全量对账用）

`GET {base}/openapi/v1/envelopes?cursor=<opaque>&limit=<1..50>`

- `limit` 省略时默认 20；`limit > 50` 或非整数返回 `422 {"error":"invalid_limit"}`；`cursor` 非法返回 `422 {"error":"invalid_cursor"}`。
- 按信封创建顺序（从旧到新）返回；响应：

```
{
  "items": [ <信封对象>, … ],
  "next_cursor": "<opaque>" | null
}
```

- 没有更多数据时 `next_cursor` 为 `null`。游标是不透明字符串，客户端原样回传即可。

## 6. 通用错误与限流

- 错误响应一律是 JSON 对象 `{"error": "<code>"}`。
- 服务端可能瞬时返回 `429 {"error":"rate_limited"}` 并带响应头 `Retry-After`（整数秒）；也可能返回 `500` / `502` / `503` / `504`，或在网络层超时/断开（**注意：`504` 或超时不代表信封没有创建——创建请求可能已经在服务端生效**）。
- 除 `/openapi/token` 外，所有业务调用都走上面这些路径；`SignFlow` 需要的令牌、幂等、重试与对账策略见任务说明 TASK.md。
