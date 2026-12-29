# VMware 前后端分离开发

前端使用 React 和 Vite，后端使用 FastAPI 和 uv。以下以两者运行在同一虚拟机为例。浏览器访问虚拟机的 5173 端口，Vite 将 `/api` 请求转发到本机 8001 端口。

## 后端

在虚拟机内进入项目的 `agent-service` 目录，准备 Python 3.14 及 uv。首次运行时复制 `.env.example` 为 `.env`，填写数据库、模型和 RAG 配置。RAG 还需要 `MINERU_TOKEN`、`DASHSCOPE_API_KEY`、`MILVUS_HOST` 和 `MILVUS_PORT`。

Linux 虚拟机可将虚拟环境放在本机磁盘，避免与宿主机共享 Python 环境。

```bash
export UV_PROJECT_ENVIRONMENT="$HOME/.venvs/hm-insurance"
uv sync
uv run python -m app.main
```

后续启动时保留相同的 `UV_PROJECT_ENVIRONMENT` 设置。Windows 虚拟机可直接使用 `uv sync` 和 `uv run python -m app.main`。

PostgreSQL 和 Milvus 需要提前启动。若在虚拟机内使用 Docker Compose，可在项目根目录执行以下命令。

```bash
docker compose -f deploy/docker-compose.yml up -d
```

## 前端

另开终端进入 `frontend` 目录，安装 Node.js 和 npm。首次将 `.env.example` 复制为 `.env.local`，按需设置以下值。

```dotenv
VITE_DEV_HOST=0.0.0.0
VITE_BACKEND_HOST=127.0.0.1
VITE_BACKEND_PORT=8001
```

```bash
npm ci
npm run dev
```

在宿主机浏览器打开 `http://虚拟机IP:5173`。如果后端运行在另一台机器，将 `VITE_BACKEND_HOST` 改为该机器的地址，并在后端配置相应的监听地址。

## 验证

访问后端的 `/health` 和 `/docs`，再在前端打开产品列表和顾问页面。完整对话需要数据库、模型及 RAG 依赖可用。

前端代理配置在 `frontend/vite.config.ts`。构建静态文件可执行 `npm run build`，部署时需另行配置反向代理。项目已有 Nginx 容器配置可供参考。
