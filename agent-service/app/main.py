"""FastAPI 应用入口。
启动方式（在项目根目录执行）：
    python -m app.main
    # 或（Windows 必须显式指定 Selector 循环，否则 checkpointer 无法初始化）
    uvicorn app.main:app --host 0.0.0.0 --port 8001 --loop asyncio:SelectorEventLoop
注意：不要用 `python app/main.py` 直接运行 —— 那样 sys.path 的第一项是 app 目录，
`from app.core.config import settings` 会 ImportError，必须用 -m 方式。
"""
from __future__ import annotations
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import asyncio
import sys
import warnings
import uvicorn
from fastapi import FastAPI,Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.core.exceptions import ApplicationError
from app.agents.orchestrator import init_insurance_orchestrator


# 日志配置
configure_logging(settings.logging.level)
# 获取日志记录器
logger = get_logger(__name__)
# Windows 默认事件循环是 ProactorEventLoop，psycopg 异步不支持它（checkpointer 会失败）。
# 这里预置 Selector 策略，覆盖 TestClient / pytest / 自定义 asyncio.run 这类
# 无法传 loop 工厂的入口；必须在创建事件循环之前设置，故放在模块导入阶段。
# 非 Windows 不执行任何动作；uvicorn.run 另传 loop，两者不冲突。
if sys.platform == "win32":
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)  # 策略 API 自 3.14 起弃用
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

# ---- 文档静态资源走国内 CDN ----
# FastAPI 默认从 cdn.jsdelivr.net 加载 swagger/redoc 的 js 与 css，
# 该域名在国内直连会超时，表现为 /docs 页面白屏或一直转圈。
# npmmirror 是阿里的 npm 镜像，实测 0.1s 返回，故这里显式指定。
SWAGGER_UI_VERSION = "5.36.0"
REDOC_VERSION = "2.5.0"
_NPM = "https://registry.npmmirror.com"
SWAGGER_JS_URL = f"{_NPM}/swagger-ui-dist/{SWAGGER_UI_VERSION}/files/swagger-ui-bundle.js"
SWAGGER_CSS_URL = f"{_NPM}/swagger-ui-dist/{SWAGGER_UI_VERSION}/files/swagger-ui.css"
SWAGGER_FAVICON_URL = f"{_NPM}/swagger-ui-dist/{SWAGGER_UI_VERSION}/files/favicon-32x32.png"
REDOC_JS_URL = f"{_NPM}/redoc/{REDOC_VERSION}/files/bundles/redoc.standalone.js"
# ReDoc 的官方模板里带了一段 Google Fonts 样式表（fonts.googleapis.com），
# 国内同样不通，会让页面白屏等待十几秒，所以这里用自定义模板替换掉。
_REDOC_HTML = """<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8"/>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{title}</title>
    <link rel="shortcut icon" href="{favicon}">
    <style>html, body {{ margin: 0; padding: 0; }}</style>
</head>
<body>
    <div id="redoc-container"></div>
    <script src="{redoc_js}"></script>
    <script>
        Redoc.init("{openapi_url}", {{}}, document.getElementById("redoc-container"));
    </script>
</body>
</html>"""
# 初始化生命周期钩子
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    logger.info(f"【{settings.app.name}】应用启动中...")
    # 延迟导入：避免模块加载阶段就建立数据库连接（测试、脚本导入时不受影响）
    from app.infra.database import check_database, close_database
    from app.infra.checkpointer import init_checkpointer, close_checkpointer
    from app.rag import close_rag
    try:
        # 1. 业务库连通性检查（asyncpg 引擎）,初始化数据库连接池
        await check_database()
        # 2. 会话记忆存储初始化（psycopg 连接池 + checkpoints 四张表，幂等）,初始化checkpointer
        checkpointer = await init_checkpointer()
        #3.初始化agent,并将其保存在Fastapi的全局state中,一切进入Fastapi的请求都可以通过app.state.agent获取到
        app.state.agent = await init_insurance_orchestrator(checkpointer)
        yield
    finally:
        logger.info("应用关闭中...")
        # 关闭 RAG 代理
        close_rag()
        # 4. 关闭两个连接池：业务引擎与 checkpointer 各自独立，互不影响
        await close_database()
        await close_checkpointer()



# 初始化 FastAPI
# docs_url/redoc_url 置空，改用下面自定义的路由以替换 CDN 地址
app = FastAPI(
    title=settings.app.name,  # 取自 .env 的 APP_NAME，显示在 /docs 页面标题
    debug=settings.app.debug,
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
)

from app.modules.product.router import router as product_router
app.include_router(product_router)
from app.modules.chat_threads.router import router as chat_thread_router
app.include_router(chat_thread_router)
from app.modules.chat.router import router as chat_router
app.include_router(chat_router)

#统一处理异常信息
@app.exception_handler(ApplicationError)
def handle_exception(request: Request, exc: ApplicationError):
    logger.error(f"处理异常,请求路径:{request.url},异常信息:{exc}")
    return JSONResponse(
        status_code=exc.status_code,
        content={"code":exc.code,"message":exc.message},
    )

@app.get(path="/hello/{name}", summary="测试接口")
async def hello(name: str) -> dict[str, str]:
    logger.info(f"收到请求：/hello/{name}")
    return {"message": f"Hello, {name}!"}
@app.get(path="/health", summary="健康检测接口")
async def healthy() -> dict[str, str]:
    logger.info("健康检测接口正常调用。")
    return {"status": "ok"}
@app.get(path="/docs", include_in_schema=False)
async def custom_swagger_ui() -> object:
    """Swagger UI 文档页，静态资源改为国内 CDN。"""
    return get_swagger_ui_html(
        openapi_url=app.openapi_url,
        title=f"{app.title} - Swagger UI",
        swagger_js_url=SWAGGER_JS_URL,
        swagger_css_url=SWAGGER_CSS_URL,
        swagger_favicon_url=SWAGGER_FAVICON_URL,
    )
@app.get(path="/redoc", include_in_schema=False)
async def custom_redoc() -> HTMLResponse:
    """ReDoc 文档页，去除 Google Fonts 依赖，js 走国内 CDN。"""
    return HTMLResponse(
        _REDOC_HTML.format(
            title=f"{app.title} - ReDoc",
            favicon=SWAGGER_FAVICON_URL,
            redoc_js=REDOC_JS_URL,
            openapi_url=app.openapi_url,
        )
    )
@app.get(path="/", include_in_schema=False)
async def index() -> RedirectResponse:
    """根路径直接跳到接口文档，省去手输 /docs。"""
    return RedirectResponse(url="/docs")
if __name__ == "__main__":
    # 服务实际监听 0.0.0.0（所有网卡），但浏览器只能访问具体 IP，
    # 所以这里单独打印一个可直接点击的本机地址。
    logger.info(
        "接口文档地址",
        docs=f"http://127.0.0.1:{settings.app.port}/docs",
        redoc=f"http://127.0.0.1:{settings.app.port}/redoc",
    )
    uvicorn.run(
        app="app.main:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=False,
        # Windows 上必须用 SelectorEventLoop（psycopg 异步不支持 Proactor），
        # 该值会被 uvicorn 当作「模块:对象」导入，即 asyncio.SelectorEventLoop 类本身；
        # 其他平台交回 auto，让 uvicorn 自行选择（Linux 上通常是 uvloop）
        loop=(
            "asyncio:SelectorEventLoop"
            if sys.platform == "win32"
            else "auto"
        ),
        # 关掉 uvicorn 自带的 dictConfig，让日志统一走 app.core.logging 的格式
        log_config=None,
    )
