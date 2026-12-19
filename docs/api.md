# 接口规范（安心保 · agent-service）

> **唯一权威来源**：服务运行时的 `GET /openapi.json`（OpenAPI 3.1.0，由 FastAPI 自动生成）。
> 本文件是**补充说明**：OpenAPI 能表达「参数名、类型、请求体、JSON 响应 schema」，
> 但表达不了「鉴权语义、SSE 事件格式、业务错误码、分层改动约定」，这些写在这里。

| 获取方式 | 地址 | 用途 |
|---|---|---|
| Swagger UI | `http://127.0.0.1:8001/docs` | 点选调试，适合手测 |
| ReDoc | `http://127.0.0.1:8001/redoc` | 只读阅读，适合通读 |
| 机器可读 | `GET /openapi.json` → 本仓库 `docs/openapi.json` | 契约快照，改接口后重新导出做 diff |

**当前规模**：8 条路径 / 10 个操作（8 个业务 + `/hello`、`/health` 两个调试）/ 9 个 schema。

---

## 1. 通用约定

| 项 | 约定 | 备注 |
|---|---|---|
| Base URL | `/api/v1` | 前端经 Vite 代理 `/api` → `127.0.0.1:8001` |
| 鉴权 | 请求头 `x-user-id`，整型 | **当前为明文自证，服务端不做任何验证**，任意值均可通过。目标态是替换为 JWT |
| 请求体 | JSON，`Content-Type: application/json` | |
| 成功响应 | 直接返回资源对象或 `PageResult` | 无 `{code,data}` 外层包装 |
| 业务错误 | `{"code": "...", "message": "..."}` | 由 `app/main.py` 的 `ApplicationError` 全局处理器产出 |
| 校验错误 | `{"detail": [{"loc","msg","type","input"}]}` | FastAPI 默认 422，**结构与业务错误不同**，前端需分别处理 |
| 分页 | `{items, page, page_size, total}` | `page` 从 1 开始，`total` 是满足条件的总数 |
| 时间 | ISO 8601 带时区 | 例：`2026-12-11T09:30:17.521Z` |
| ID 类型 | 会话 = UUID 字符串；产品 = int | |

---

## 2. 接口清单

| # | 方法 | 路径 | 说明 | 需要 `x-user-id` | 成功码 |
|---|---|---|---|---|---|
| 1 | GET | `/api/v1/products` | 产品分页查询 | 否 | 200 |
| 2 | GET | `/api/v1/products/candidates` | 候选产品（供 Agent 工具复用） | 否 | 200 |
| 3 | POST | `/api/v1/chat-threads` | 创建会话 | 是 | 200 |
| 4 | GET | `/api/v1/chat-threads` | 会话列表 | 是 | 200 |
| 5 | PATCH | `/api/v1/chat-threads/{thread_id}` | 重命名会话 | 是 | 200 |
| 6 | DELETE | `/api/v1/chat-threads/{thread_id}` | 删除会话（含 checkpoint 清理） | 是 | **204** |
| 7 | GET | `/api/v1/chat-threads/{thread_id}/messages` | 会话历史消息 | 是 | 200 |
| 8 | POST | `/api/v1/chat` | 流式对话（SSE） | 是 | 200 `text/event-stream` |

---

## 3. 逐个接口

### 3.1 `GET /api/v1/products`

查询参数：

| 参数 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `category` | string | 否 | — | `medical` / `critical_illness` / `life` / `accident` |
| `product_name` | string | 否 | — | 产品名模糊匹配。**后端已支持，前端尚未传** |
| `page` | int | 否 | 1 | 从 1 开始 |
| `page_size` | int | 否 | 20 | 前端首页显式传 100 以取全量（`api.ts`） |

响应 `PageResult[ProductResponse]`：

```json
{
  "items": [
    {
      "id": 1,
      "name": "达尔文宝贝计划12号",
      "clause_name": "重大疾病保险条款",
      "category": "critical_illness",
      "insurer": "某寿险公司",
      "image_url": "https://...",
      "description": "...",
      "min_premium": 1200.00,
      "max_premium": 4800.00,
      "target_group": "0-17 周岁",
      "highlights": ["少儿高发重疾额外赔付", "含轻症豁免"],
      "status": "active"
    }
  ],
  "page": 1,
  "page_size": 100,
  "total": 12
}
```

```bash
curl "http://127.0.0.1:8001/api/v1/products?category=medical&page_size=100"
```

### 3.2 `GET /api/v1/products/candidates`

| 参数 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `categories` | string（可重复） | **是** | — | 至少 1 个，重复传参：`?categories=medical&categories=life` |
| `premium_min` | decimal | 否 | — | ⚠️ **命名与语义相反**：实际语义是「最低保费的上限」，只返回 `min_premium < 该值` 的产品 |
| `limit_per_category` | int | 否 | 5 | 每个险种最多返回条数 |

响应：`list[ProductResponse]`，**不分页**。

```bash
curl "http://127.0.0.1:8001/api/v1/products/candidates?categories=medical&categories=life&limit_per_category=2"
```

### 3.3 `POST /api/v1/chat-threads`

请求头：`x-user-id: <int>`

请求体（全部可选）：

```json
{ "title": "保险咨询" }
```

`title`：1–200 字符，服务端会 `strip()`，缺省 `"新会话"`。

响应 `ChatThreadResponse`：

```json
{
  "id": "8b3423b2-1ba1-4d34-8dbb-4b2679507b46",
  "title": "保险咨询",
  "created_at": "2026-12-11T09:20:00.000Z",
  "updated_at": "2026-12-11T09:20:00.000Z"
}
```

### 3.4 `GET /api/v1/chat-threads`

请求头：`x-user-id`

响应：`list[ChatThreadResponse]`，⚠️ **不分页，返回该用户全部会话**（历史遗留，见 §7）。

### 3.5 `PATCH /api/v1/chat-threads/{thread_id}`

请求体同 3.3（`title` 必填语义上应传）。响应 `ChatThreadResponse`。

失败：会话不存在或不属于当前用户 → `400 CHAT_THREAD_NOT_FOUND`。

### 3.6 `DELETE /api/v1/chat-threads/{thread_id}`

无请求体。成功 **204，无响应体**。

失败：`400 CHAT_THREAD_NOT_FOUND`（重复删除、越权、不存在均返回此码，不区分）。

副作用：除业务行外，还会调用 `agent.checkpointer.adelete_thread()` 清空该会话的 LangGraph 快照。

### 3.7 `GET /api/v1/chat-threads/{thread_id}/messages`

请求头：`x-user-id`

响应 `ChatHistoryResponse`：

```json
{
  "thread_id": "8b3423b2-1ba1-4d34-8dbb-4b2679507b46",
  "messages": [
    { "role": "user", "content": "推荐一款重疾险" },
    { "role": "assistant", "content": "根据您的需求……" }
  ]
}
```

- `role` 为枚举：`user` / `assistant`（system / tool 消息已过滤，不返回）
- 按时间正序，前端顺序渲染即可
- **新建但未发消息的会话返回 `messages: []`**（不要假设非空，曾因 `values["messages"]` 直接索引触发过 500）

### 3.8 `POST /api/v1/chat`（SSE，重点）

请求头：`x-user-id`、`Content-Type: application/json`

请求体：

```json
{ "thread_id": "8b3423b2-1ba1-4d34-8dbb-4b2679507b46", "message": "推荐一款重疾险" }
```

- `thread_id`：UUID，必须属于当前用户
- `message`：最少 1 字符
- ⚠️ 前端目前还会传 `decision` 字段（审批流用），**后端 schema 不接收，会被静默丢弃**，且此时 `message` 缺失 → 422

成功响应：`200`，`Content-Type: text/event-stream`，协议见 §4。

---

## 4. SSE 协议

服务端使用 `EventSourceResponse`（`fastapi.sse`），事件由 `app/modules/chat/service.py` 组装，
路由层必须原样 `yield sse` 透传（禁止再包一层 `ServerSentEvent`，会触发 ValidationError）。

### 4.1 事件类型

| event | data | 出现次数 | 说明 |
|---|---|---|---|
| `message` | **JSON 字符串字面量** | 0..N | 文本增量。因使用 `data=` 而非 `raw_data=`，中文会被转义为 `\uXXXX`，前端需 `JSON.parse` 还原 |
| `done` | 固定 `"END"` | 1 | 流结束标记，前端据此收尾 |

心跳：`EventSourceResponse` 默认约 15s 发一次注释行（`: ping`），客户端解析时应忽略无 `data:` 的行。

### 4.2 原始报文示例

```
event: message
data: "\u6839\u636e"

event: message
data: "\u60a8\u7684\u9700\u6c42"

event: done
data: "END"
```

### 4.3 前端解析要点

`frontend/src/api.ts::streamChat` 的做法可直接参考：

- 按 `\n\n`（兼容 `\r\n\r\n`）切分事件块，最后一块可能不完整，需留在 buffer
- 逐块取 `event:` 与全部 `data:` 行，`data` 多行时用 `\n` 拼接
- `message` 事件先 `JSON.parse`，结果是字符串就直接用，不是字符串再 `JSON.stringify`
- 无 `data` 的块直接跳过（心跳）

### 4.4 当前不支持的事件

前端已实现但**后端未产出**：`interrupt`（待确认方案）、`additional_info`（条款引用 / 产品 / 保单卡片）。
这也是「顾问页三类卡片永远为空、审批流不可用」的根因。

---

## 5. 错误码表

| HTTP | code | 触发场景 | 出处 |
|---|---|---|---|
| 400 | `CHAT_THREAD_NOT_FOUND` | 会话不存在、不属于当前用户、重复删除 | `chat_threads/exceptions.py` |
| 500 | `APPLICATION_ERROR` | 未捕获的 `ApplicationError` 基类 | `core/exceptions.py` |
| 422 | —（`detail` 数组） | 请求体 / 查询参数校验失败、缺 `x-user-id` 头 | FastAPI 默认 |

注意两种错误体**结构不同**：

```json
// 业务错误
{ "code": "CHAT_THREAD_NOT_FOUND", "message": "当前会话不存在或者不属于当前用户" }

// 校验错误
{ "detail": [ { "loc": ["header", "x-user-id"], "msg": "Field required", "type": "missing" } ] }
```

---

## 6. 改接口时必须遵守的 6 条规则

这 6 条是本项目已经踩过的坑，改代码前对照一遍：

1. **加查询参数要改三处**：`router` 参数 → `service` 形参 → `repository` 的 SQL 条件。
   只改 `router` 不会报错，但参数会被静默忽略（`page_size` 默认值被前端覆盖就是这类问题）。
2. **改响应结构要同步前端**：`schemas.py` → `frontend/src/types.ts` → `frontend/src/api.ts`。
   本项目曾因后端返回 `PageResult` 而前端按数组解包，导致首页显示「共 undefined 款产品」。
3. **业务异常必须继承 `ApplicationError`**：给出 `status_code` / `code` / `message` 三个类属性。
   直接 `raise HTTPException` 会让错误体结构与全局处理器不一致，前端解析不到。
4. **涉及用户数据的接口必须做归属校验**：取 `x-user-id` → `repository.required_owner()`。
   只按 id 查询不校验归属 = 越权读取。
5. **新的列表接口统一返回 `PageResult[T]`**，不要返回裸数组。`chat-threads` 是历史遗留，不要照抄。
6. **SSE 只能在 service 组装、router 透传**：`yield sse`，不要再 `ServerSentEvent(...)` 包一层。

---

## 7. 已知漂移与缺陷（待修）

| 类型 | 问题 | 影响 |
|---|---|---|
| 文档 | `README.md` 接口表缺 `DELETE /chat-threads/{id}` | 照着 README 改会漏接口 |
| 规范 | 所有接口未声明 `responses`，OpenAPI 里没有 400/500 | Swagger 看不到错误码 |
| 规范 | `x-user-id` 未声明为 `securitySchemes` | Swagger 无全局鉴权入口 |
| 规范 | `POST /chat` 的响应体在 OpenAPI 中为空 schema | 机器读不出 SSE 事件 |
| 语义 | `candidates` 的 `premium_min` 实际语义是「上限」 | 容易误用 |
| 行为 | `POST /chat` 越权时返回 `200` + 空 body（校验在流开始之后） | 前端表现为「无响应」而非报错 |
| 行为 | `GET /chat-threads` 无分页 | 会话多了会变慢 |
| 缺口 | `interrupt` / `additional_info` 事件未实现 | 前端卡片与审批流不可用 |

---

## 8. 改完接口后的自检流程

```bash
# 1. 重新导出契约快照，看 diff 是否与预期一致
curl -s http://127.0.0.1:8001/openapi.json -o docs/openapi.json
git diff docs/openapi.json

# 2. Swagger 里手测一次（http://127.0.0.1:8001/docs）

# 3. 前端类型是否跟着改
cd frontend && npx tsc --noEmit
```
