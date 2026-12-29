# hm-insurance — 保险智能导购系统

VMware 虚拟机开发与前后端独立启动方式见 [虚拟机开发说明](docs/vm-development.md)。

面向保险电商场景的全栈项目：前端提供产品浏览与投保流程，后端以 **FastAPI + LangGraph Agent**
实现「会查产品、会算保费、能记住上下文」的智能顾问，对话以 SSE 流式返回。

## 核心能力

- **智能顾问**：基于 LangGraph `create_agent` 构建单一 Agent 实例，模型可调用产品检索、保费试算等工具，
  按需多轮追问，输出结构化投保建议。
- **流式对话**：`/api/v1/chat` 使用 `EventSourceResponse` 逐 token 推送，前端边收边渲染 Markdown。
- **会话持久化**：`AsyncPostgresSaver` + 连接池把每轮 state 写入 PostgreSQL，
  进程重启或多副本部署后上下文不丢；会话线程、历史消息走独立业务表。
- **产品域接口**：分页查询、按条件筛选候选产品，统一 `PageResult[T]` 响应结构。
- **可观测性**：`structlog` 结构化日志，全局异常处理器映射统一错误响应体。

## 技术栈

| 层次 | 选型 |
|---|---|
| 后端框架 | FastAPI、Uvicorn、Pydantic v2 / pydantic-settings |
| Agent | LangChain 1.x、LangGraph（`create_agent`）、langchain-mcp-adapters |
| 模型 | DeepSeek（`langchain-deepseek`，模型名由 `CHAT_MODEL` 覆盖） |
| 存储 | PostgreSQL 16 + SQLAlchemy 2.0（asyncpg 异步 / psycopg3 同步）、Alembic 风格建表脚本 |
| 向量检索 | Milvus（随 docker-compose 提供 etcd / MinIO / Attu） |
| 前端 | React 18、TypeScript、Vite 6、Ant Design 5 |
| 工具链 | uv（依赖与虚拟环境）、ruff、ESLint |

## 目录结构

```
hm-insurance/
├── agent-service/               后端服务
│   ├── app/
│   │   ├── main.py              应用入口：路由注册、生命周期、文档站点定制
│   │   ├── agents/              Agent 定义（模型 + 工具 + 记忆的组织方式）
│   │   ├── common/              跨模块共享的模型与响应 Schema
│   │   ├── core/                配置、异常体系、日志
│   │   ├── infra/               database（引擎/会话）、checkpointer（状态持久化）
│   │   └── modules/             业务模块，每个模块按 router → service → repository 分层
│   │       ├── chat/            SSE 流式对话
│   │       ├── chat_threads/    会话线程与历史消息
│   │       └── product/         保险产品查询
│   ├── scripts/                 独立学习/验证脚本（不参与运行时）
│   └── pyproject.toml
├── frontend/                    React 前端（Vite 开发服务器代理 /api 到后端）
└── deploy/                      docker-compose：PostgreSQL、Milvus 全家桶、建表初始化 SQL
```

分层原则：`router` 只做参数校验与依赖注入，`service` 承载业务编排，`repository` 独占数据访问，
`models` 为 ORM 实体、`schemas` 为出入参 DTO。跨层依赖只允许自上而下。

## 快速开始

### 1. 启动依赖服务

```bash
docker compose -f deploy/docker-compose.yml up -d
```

首次启动会自动执行 `deploy/postgres/init/` 下的建表脚本：业务库 schema 与
LangGraph checkpointer 所需的四张表（`checkpoints`、`checkpoint_writes`、
`checkpoint_blobs`、`checkpoint_migrations`）相互隔离，互不干扰。

### 2. 启动后端

```bash
cd agent-service
uv sync
cp .env.example .env          # 填入 DEEPSEEK_API_KEY 与数据库口令
uv run python -m app.main
```

服务默认监听 `http://127.0.0.1:8001`，接口文档在 `/docs`（Swagger）与 `/redoc`。

Windows 下若需手动指定事件循环：

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8001 --loop asyncio:SelectorEventLoop
```

> 必须用 `python -m app.main` 而非 `python app/main.py`：后者会把 `app/` 放进 `sys.path[0]`，
> 导致 `from app.core.config import settings` 解析失败。

### 3. 启动前端

```bash
cd frontend
npm install
npm run dev            # http://127.0.0.1:5173，/api 自动代理到 8001
```

## 环境变量

全部配置集中在 `app/core/config.py`，字段通过 `alias` 与 `.env` 键名一一对应。
`.env` 不入库，模板见 `agent-service/.env.example`。

| 键 | 说明 | 默认值 |
|---|---|---|
| `APP_NAME` / `APP_HOST` / `APP_PORT` | 应用名与监听地址 | — / `127.0.0.1` / `8001` |
| `APP_DEBUG` | 调试模式 | `true` |
| `DB_HOST` / `DB_PORT` / `DB_NAME` / `DB_USER` / `DB_PASSWORD` | PostgreSQL 连接 | `localhost` / `5432` / `insurance` / `insurance` / — |
| `DB_ECHO` | 打印 SQL | `false` |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `DB_POOL_RECYCLE` | 连接池参数 | `5` / `10` / `1800` |
| `DEEPSEEK_API_KEY` | 模型密钥（必填） | — |
| `CHAT_MODEL` | 对话模型名 | `deepseek-flash` |
| `LOGGING_LEVEL` | 日志级别 | `INFO` |

三条 DSN 由同一组字段派生，仅 scheme 不同，避免多处方言拼写不一致：
`postgresql+asyncpg`（业务异步）、`postgresql+psycopg`（脚本/迁移）、
`postgresql`（checkpointer，`AsyncPostgresSaver` 只认原生 DSN）。

## 接口一览

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/chat` | 流式对话（SSE），请求头携带会话标识 |
| GET | `/api/v1/chat-threads` | 会话线程列表 |
| POST | `/api/v1/chat-threads` | 新建会话线程 |
| PATCH | `/api/v1/chat-threads/{thread_id}` | 重命名线程 |
| GET | `/api/v1/chat-threads/{thread_id}/messages` | 历史消息 |
| GET | `/api/v1/products` | 产品分页查询 |
| GET | `/api/v1/products/candidates` | 候选产品列表 |

## 平台适配说明

- **Windows 事件循环**：`psycopg` 异步模式不支持默认的 `ProactorEventLoop`，服务在导入阶段
  预置 `WindowsSelectorEventLoopPolicy`，并给 uvicorn 显式传 `--loop`，
  覆盖 TestClient / pytest 等无法注入 loop 工厂的入口。
- **文档站点资源**：Swagger / ReDoc 的 JS、CSS 与字体默认走 jsdelivr、Google Fonts，国内会白屏，
  已改为 npmmirror CDN 并提供自定义 ReDoc 模板。
- **依赖镜像**：`pyproject.toml` 配置阿里云 PyPI 源，规避境内网络抖动。

## 开发约定

- 提交信息遵循 Conventional Commits：`feat(scope): 说明` / `fix(scope): 说明` / `refactor` / `docs` / `chore`。
- `main` 始终保持可运行；新功能在 `feature/<主题>` 分支开发，完成后合回 `main`。
- 提交前自检：`git status` 确认无 `.env`、无调试脚本、无硬编码密钥。
