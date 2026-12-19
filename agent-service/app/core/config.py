"""项目统一配置入口。
.env 位于项目根目录，所有配置项通过 alias 与 .env 中的键名一一对应；
业务代码统一从这里 `from app.core.config import settings` 取配置。
"""
from pathlib import Path
from pydantic import Field, PostgresDsn, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict

# 以当前文件为基准，找上 2 级的父目录，也就是项目的根目录
APP_ROOT = Path(__file__).resolve().parents[2]

class EnvSettings(BaseSettings):
    """公共 settings，配置 .env 文件位置"""
    model_config = SettingsConfigDict(
        env_file=(APP_ROOT / ".env",),
        env_file_encoding="utf-8",
        extra="ignore",  # settings 中未定义的字段被忽略
    )

class AppSettings(EnvSettings):
    """应用相关设置"""
    name: str = Field(alias="APP_NAME")
    host: str = Field(alias="APP_HOST", default="127.0.0.1")
    port: int = Field(alias="APP_PORT", default=8001)
    debug: bool = Field(
        alias="APP_DEBUG",
        default=True,
        description="是否开启 FastAPI 的 DEBUG 模式",
    )

class DatabaseSettings(EnvSettings):
    """数据库相关设置"""
    host: str = Field(alias="DB_HOST", default="localhost")
    port: int = Field(alias="DB_PORT", default=5432)
    name: str = Field(alias="DB_NAME", default="insurance")
    user: str = Field(alias="DB_USER", default="insurance")
    password: str = Field(alias="DB_PASSWORD", default="insurance123")
    echo: bool = Field(
        alias="DB_ECHO",
        default=False,
        description="是否打印 SQL 语句，调试时置 True",
    )
    pool_size: int = Field(
        alias="DB_POOL_SIZE",
        default=5,
        description="连接池常驻连接数",
    )
    max_overflow: int = Field(
        alias="DB_MAX_OVERFLOW",
        default=10,
        description="连接池允许临时超出的连接数，总上限为 pool_size + max_overflow",
    )
    pool_recycle: int = Field(
        alias="DB_POOL_RECYCLE",
        default=1800,
        description="连接回收时间（秒），小于 MySQL 默认 wait_timeout 可避免连接被服务端断开",
    )

    def build_url(self, scheme: str) -> str:
        """按给定 scheme 拼接 DSN。

        三个连接串只差 scheme（驱动），主机、端口、库名、账号密码完全一致，
        所以抽成一个方法，避免三处重复拼接、改一处漏两处。
        path 必须传：它是数据库名，漏掉会得到 postgresql://user:pass@host:5432，
        libpq 会退化成「用用户名当库名」的隐式默认值，换个用户名就报库不存在。
        """
        return str(
            PostgresDsn.build(
                scheme=scheme,
                host=self.host,
                port=self.port,
                username=self.user,
                password=self.password,
                path=self.name,
            )
        )

    @computed_field
    @property
    def url(self) -> str:
        """异步连接串，供 create_async_engine 使用，驱动为 asyncpg。

        为什么不用 psycopg：Windows 下 asyncio 默认是 ProactorEventLoop，
        psycopg3 的异步模式不支持该事件循环，会抛
        "Psycopg cannot use the 'ProactorEventLoop' to run in async mode"。
        asyncpg 无此限制，Windows / Linux / macOS 表现一致。
        """
        return self.build_url("postgresql+asyncpg")

    @computed_field
    @property
    def sync_url(self) -> str:
        """同步连接串，供脚本、Alembic 迁移等场景使用，驱动为 psycopg（v3）。"""
        return self.build_url("postgresql+psycopg")

    @computed_field
    @property
    def checkpoint_url(self) -> str:
        """LangGraph Checkpointer 专用连接串，不带驱动后缀，即 postgresql://。

        为什么单独给一个、而不是复用上面两个：
          - url（postgresql+asyncpg）是 SQLAlchemy 方言前缀，psycopg 不认
          - sync_url（postgresql+psycopg）同样带 SQLAlchemy 方言前缀
          - AsyncPostgresSaver.from_conn_string() 要的是 libpq/psycopg 原生 DSN，
            只认 postgresql://（或 postgres://），多了 +asyncpg 会直接解析失败
        用途：checkpointer 把每轮对话的 state 写进自己的表
        （checkpoints / checkpoint_writes / checkpoint_blobs），与业务表互不干扰。

        注意（Windows 平台约束，与本字段无关但会一起踩到）：
        AsyncPostgresSaver 底层用 psycopg 异步驱动，同样不支持 ProactorEventLoop，
        在默认事件循环下会抛 InterfaceError: Psycopg cannot use the
        'ProactorEventLoop' to run in async mode。
        解决办法是让事件循环为 SelectorEventLoop（如 asyncio.Runner(
        loop_factory=asyncio.SelectorEventLoop)），而不是改这个 DSN。
        """
        return self.build_url("postgresql")


class LLMSettings(EnvSettings):
    """模型相关配置"""

    api_key: str = Field(alias="DEEPSEEK_API_KEY")
    # 默认值原为 deepseek-v4-flash，该模型名在账号下不存在（会返回 400），
    # 改为实际可用的 deepseek-flash；.env 中的 CHAT_MODEL 优先级更高，可随时覆盖
    chat_model: str = Field(alias="CHAT_MODEL", default="deepseek-flash")


class LoggingSettings(EnvSettings):
    """日志相关配置"""

    level: str = Field(alias="LOGGING_LEVEL", default="INFO")  # 可选值：DEBUG、INFO、WARNING

class RAGSettings(EnvSettings):
    """RAG相关配置"""
    mineru_token: str = Field(alias="MINERU_TOKEN")
    dashscope_api_key: str = Field(alias="DASHSCOPE_API_KEY")
    milvus_host: str = Field(alias="MILVUS_HOST", default="127.0.0.1")
    milvus_port: str = Field(alias="MILVUS_PORT", default=19530)

    @computed_field
    @property
    def milvus_url(self) -> str:
        return f"http://{self.milvus_host}:{self.milvus_port}"

class Settings(BaseSettings):
    app: AppSettings = Field(default_factory=AppSettings)
    db: DatabaseSettings = Field(default_factory=DatabaseSettings)
    llm: LLMSettings = Field(default_factory=LLMSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    rag: RAGSettings = Field(default_factory=RAGSettings)

# 项目启动直接初始化
settings = Settings()
