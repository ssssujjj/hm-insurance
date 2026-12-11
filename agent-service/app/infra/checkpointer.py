"""LangGraph Checkpointer 基础设施：持久化会话记忆的连接池、初始化与关闭入口。

与 database.py 的分工：
    database.py —— 业务数据的读写（SQLAlchemy 异步引擎，驱动 asyncpg）
    本模块       —— LangGraph 的会话 state 存储（psycopg 连接池，驱动 psycopg3）
两者连的是同一个 PostgreSQL 实例、同一个库，但驱动、连接池、生命周期彼此独立：
关掉业务引擎不影响 checkpointer，反之亦然。

两个必须知道的机制/平台约束：
1. 调用方式：AsyncPostgresSaver 只支持异步接口，agent 必须用 ainvoke / astream。
   同步 invoke 会抛 InvalidStateError（主线程上禁止同步调用异步 checkpointer）。
2. Windows 事件循环：本模块用 psycopg 异步驱动，不支持 ProactorEventLoop。
   应用入口已在 uvicorn.run 里指定 SelectorEventLoop；独立脚本需用
   asyncio.Runner(loop_factory=asyncio.SelectorEventLoop)，否则会被 _assert_selector_loop 拦下。
"""
from __future__ import annotations

import asyncio
import sys

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


def _assert_selector_loop() -> None:
    """Windows 上校验事件循环类型：psycopg 异步依赖 add_reader，Proactor 不支持。

    放在这里而不是放到单独的模块，是为了让「检查 + 修复提示」和它保护的对象待在一起；
    正常启动路径（见 app/main.py 的 loop 参数）不会触发这个分支。
    """
    if sys.platform != "win32":
        return
    if isinstance(asyncio.get_running_loop(), asyncio.SelectorEventLoop):
        return
    raise RuntimeError(
        "当前事件循环是 ProactorEventLoop，psycopg 异步无法在它上面运行，"
        "checkpointer 初始化被中止。请改用：\n"
        "  python -m app.main\n"
        "  uvicorn app.main:app --loop asyncio:SelectorEventLoop"
    )

# 1. 初始化连接池
#    注意这不是 SQLAlchemy 的池，而是 psycopg_pool 的异步池：
#    checkpointer 是「按 state 逐个读写」的高频小事务场景，用 psycopg 池更贴合，
#    也避免与业务 Session 共用事务上下文而互相干扰。
if not settings.db or not settings.db.checkpoint_url:
    raise RuntimeError("db.checkpoint_url未配置，初始化 Checkpointer 失败！")
CHECKPOINT_URL = settings.db.checkpoint_url

checkpoint_pool = AsyncConnectionPool(
    conninfo=CHECKPOINT_URL,
    min_size=1,  # 池最小连接数：单 Agent 场景 1 条足够，减少空闲连接
    max_size=5,  # 池最大连接数：并发会话上限，超出的请求排队等连接
    kwargs={
        "autocommit": True,      # 自动提交事务：checkpointer 自己用保存点控制写入，不需要外层事务
        "prepare_threshold": 0,  # 不做预准备sql：避免多连接间预编译语句冲突（pgbouncer 下必须为 0）
        "row_factory": dict_row,  # 查询结果以dict返回：checkpointer 按字段名取值
    },
    open=False,  # 不自动创建连接：模块导入时不应发起网络 I/O，等应用启动再 open
)

# 模块级单例：init 时写入，get 时读取，close 时清空。
# 需要它的原因：FastAPI 路由要通过依赖注入拿到同一个 checkpointer，
# 而 agent 一旦绑定某个 checkpointer，运行期不应再换对象。
_checkpointer: AsyncPostgresSaver | None = None


# 2. 初始化连接
async def init_checkpointer() -> AsyncPostgresSaver:
    """初始化checkpointer"""
    # 环境校验：ProactorEventLoop 下 psycopg 必然失败，提前给出可执行的修复方案，
    # 而不是让 InterfaceError 从连接池深处冒出来
    _assert_selector_loop()

    # 幂等保护：重复调用（如测试中多次进入 lifespan）直接复用同一实例，
    # 否则会重复 open 池、重复 setup
    global _checkpointer
    if _checkpointer is not None:
        logger.debug("Checkpointer 已初始化，跳过重复初始化")
        return _checkpointer

    # 1. 初始化连接池
    await checkpoint_pool.open()  # 初始化连接
    await checkpoint_pool.wait()  # 等待连接池就绪（min_size 条连接可用后再继续）

    # 2. 创建checkpointer
    #    构造参数 conn 传的是池对象：checkpointer 不自己建连接，而是向池借用
    checkpointer = AsyncPostgresSaver(checkpoint_pool)
    # 建表并升级结构，幂等：创建 checkpoints / checkpoint_blobs /
    # checkpoint_writes / checkpoint_migrations 四张表，已存在则跳过
    await checkpointer.setup()
    logger.info("Checkpointer初始化成功~✅")

    _checkpointer = checkpointer
    return checkpointer


# 3. 关闭连接
async def close_checkpointer() -> None:
    """关闭Checkpointer连接池"""
    global _checkpointer
    await checkpoint_pool.close()
    # 清空单例：保证 close 之后 get 会明确报错，而不是把失效对象交给调用方
    _checkpointer = None
    logger.info("Checkpointer连接池已关闭")


# 4. 获取 checkpointer（供 FastAPI 依赖注入 / 路由使用）
def get_checkpointer() -> AsyncPostgresSaver:
    """返回已初始化的 checkpointer；未初始化直接报错，避免 None 在深层代码里才暴露。"""
    if _checkpointer is None:
        raise RuntimeError("Checkpointer 尚未初始化，请先执行 init_checkpointer()")
    return _checkpointer
