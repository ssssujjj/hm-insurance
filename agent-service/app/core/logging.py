"""日志初始化模块。

职责：
1. 一次性配置 structlog 与标准库 logging，使两者共用同一套输出格式；
2. 提供 get_logger() 给业务代码获取结构化日志器。

为什么要桥接 stdlib logging：
uvicorn、httpx、psycopg、pymilvus 这些第三方库只会用 logging.getLogger(__name__)，
如果不桥接，控制台里会同时出现「structlog 彩色行」和「stdlib 默认格式行」两种风格。
ProcessorFormatter 把 stdlib 记录也塞进 structlog 的处理器链，格式因此统一。

用法：
    # main.py 入口处调用一次
    from app.core.config import settings
    from app.core.logging import configure_logging

    configure_logging(settings.logging.level)
    # 需要被日志采集时改为：configure_logging(settings.logging.level, json_logs=True)

    # 业务代码
    from app.core.logging import get_logger

    logger = get_logger(__name__)
    logger.info("订单已创建", order_no="A20261202001", amount=199.0)
"""
from __future__ import annotations

import logging
import sys
from typing import Any

import structlog

# 时间戳格式：本地时间、精确到秒，便于与数据库记录对照
_TIME_FMT = "%Y-%m-%d %H:%M:%S"

# 这些第三方库在 INFO 级别过于啰嗦，统一压到 WARNING
# 排障时可临时对单个库放开：logging.getLogger("httpx").setLevel(logging.DEBUG)
_NOISY_LOGGERS = (
    "httpx",
    "httpx2",  # starlette TestClient 走的是 httpx2，跑测试时会刷屏
    "httpcore",
    "urllib3",
    "asyncio",
    "pymilvus",
    "openai",
    "sqlalchemy.engine.Engine",
)


def configure_logging(level: str = "INFO", *, json_logs: bool = False) -> None:
    """初始化日志系统。

    重复调用是安全的：每次都会替换 root handler，不会出现日志重复输出。

    Args:
        level: 日志级别，可选 DEBUG / INFO / WARNING / ERROR / CRITICAL；
            非法值自动退化为 INFO。
        json_logs: True 时输出单行 JSON（适合容器与日志采集）；
            默认 False，输出带颜色的可读格式（适合本地开发）。
    """
    log_level = _log_level(level)

    # 1) structlog 侧：公共处理链，structlog 与 stdlib 记录都会经过它
    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,  # 合并 bind_contextvars 绑定的请求级上下文
        structlog.stdlib.add_logger_name,  # 追加 logger 名，便于定位来源模块
        structlog.stdlib.add_log_level,  # 追加 level 字段
        structlog.stdlib.PositionalArgumentsFormatter(),  # 兼容 logger.info("x %s", v) 写法
        structlog.processors.TimeStamper(fmt=_TIME_FMT, utc=False),  # 本地时间戳
        structlog.processors.StackInfoRenderer(),  # 渲染 stack_info
        structlog.processors.UnicodeDecoder(),  # bytes 转 str，避免中文乱码
    ]

    # 2) 渲染器：开发环境彩色控制台，生产环境 JSON
    renderer: Any
    if json_logs:
        renderer = structlog.processors.JSONRenderer(ensure_ascii=False)
    else:
        # colors 不显式传参，交由 structlog 探测终端是否支持 ANSI（Windows 下更稳）
        renderer = structlog.dev.ConsoleRenderer(
            exception_formatter=structlog.dev.plain_traceback,
        )

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    # 3) stdlib 侧：所有记录（含第三方库）经 ProcessorFormatter 走同一个渲染器
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,  # 非 structlog 产生的记录先过公共链
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,  # 去掉 _record 等内部字段
            structlog.processors.format_exc_info,  # 把异常堆栈转成字符串
            renderer,
        ],
    )

    handler = logging.StreamHandler(stream=sys.stdout)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    for old_handler in list(root.handlers):  # 幂等：先摘掉旧 handler
        root.removeHandler(old_handler)
    root.addHandler(handler)
    root.setLevel(log_level)

    # 4) 第三方库降噪
    for name in _NOISY_LOGGERS:
        logging.getLogger(name).setLevel(max(log_level, logging.WARNING))

    # 5) uvicorn 启动时会自带 log 配置，这里收回控制权交给 root
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(name)
        uv_logger.handlers.clear()
        uv_logger.propagate = True


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """获取 structlog 日志器。

    Args:
        name: 通常传模块名 __name__，会作为 logger 字段输出。
    """
    return structlog.get_logger(name)


def _log_level(level: str) -> int:
    """将字符串日志级别转换为 logging 常量。"""
    return getattr(logging, level.strip().upper(), logging.INFO)
