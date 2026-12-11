# scripts — 独立学习与验证脚本

本目录存放**不参与服务运行时**的独立脚本，用于验证 LangChain / LangGraph / MCP
的单项能力。它们不导入 `app` 包，也不被 `app` 包导入，可单独执行。

| 文件 | 验证的能力 | 运行方式 |
|---|---|---|
| `01_agent_and_tools.py` | `create_agent` 最小闭环；`@tool` 的三种描述方式（装饰器属性、docstring、Pydantic 模型） | `uv run python scripts/01_agent_and_tools.py` |
| `02_mcp_tool_calling.py` | 通过 MCP 协议把外部能力封装为 Server，客户端自动发现并调用工具 | `uv run python scripts/02_mcp_tool_calling.py` |
| `03_session_memory.py` | 用 `AsyncPostgresSaver` + 连接池做会话状态持久化（对比 `InMemorySaver`） | `uv run python scripts/03_session_memory.py` |

约定：

- 脚本依赖 `agent-service/.env` 中的 `DEEPSEEK_API_KEY` 与数据库配置，与主服务共用。
- 新增临时脚本请按 `NN_<主题>.py` 命名放入本目录，不要放在 `agent-service/` 根目录，
  避免与 `app` 包同级堆放散落文件。
- 一次性调试脚本不入库（见根目录 `.gitignore` 中 `_probe_*.py` 等规则）。
