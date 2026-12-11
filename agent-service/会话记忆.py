# ============================================================================
# 短期会话记忆（持久化版：PostgreSQL Checkpointer）
#
#   上一版用的是 InMemorySaver——记忆只活在当前进程的字典里，脚本一退出就全没了，
#   多进程/多副本之间也不共享。本文件换成「连接池 + AsyncPostgresSaver」，
#   把每一轮对话的 state 写进 PostgreSQL，重启进程、换一台机器都还在。
#
#   三个组件的分工（缺一不可）：
#     AsyncConnectionPool  —— 管理到 PG 的连接（复用、限流、失效重连），避免每次调用新建连接
#     AsyncPostgresSaver   —— checkpointer 本体，负责按 thread_id 读写 state
#     create_agent         —— 把它挂到 Agent 上，之后每次调用自动「读历史 → 执行 → 写历史」
#
#   运行前置：
#     1) 虚拟机 PG 已启动（192.168.150.50:5432），.env 中的 DB_* 指向它
#     2) app/core/config.py 中的 checkpoint_url 已配置（postgresql://，不带 +asyncpg 后缀）
#     3) 首次运行会执行 checkpointer.setup() 建表，幂等，重复执行无副作用
# ============================================================================

import asyncio

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain.messages import HumanMessage

# psycopg 3 的行工厂：让查询结果以 dict 返回（字段名 → 值）
from psycopg.rows import dict_row
# 异步连接池，独立包 psycopg_pool（随 psycopg[binary,pool] 一起安装）
from psycopg_pool import AsyncConnectionPool
# 异步版 checkpointer；同步版是同包的 PostgresSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from app.core.config import settings

load_dotenv()


async def main():
    # 1. 创建连接池
    #    open=False 表示「构造时不建连接」，随后显式 open()：这样能把「建池」与
    #    「建连接」分开，报错位置清晰，也方便在 try/finally 里保证关闭。
    checkpoint_pool = AsyncConnectionPool(
        conninfo=settings.db.checkpoint_url,
        min_size=3,   # 池最小连接数（常驻，进程一启动就建好这些）
        max_size=10,  # 池最大连接数（并发高峰时的上限）
        kwargs={
            # checkpointer 内部自己用事务/保存点控制写入，这里开 autocommit 是官方推荐配置
            "autocommit": True,      # 自动提交事务
            # prepare_threshold=0 关闭 prepared statement 复用：
            #   checkpointer 会在多个连接之间来回切换，服务端预编译语句会与之冲突；
            #   若数据库前面还有 pgbouncer（transaction 模式），这一项更是必须为 0
            "prepare_threshold": 0,  # 不做预准备sql
            "row_factory": dict_row,  # 查询结果以dict返回（checkpointer 按字段名取值）
        },
        open=False,  # 不自动创建连接
    )
    # 初始化连接
    await checkpoint_pool.open()
    # 等待连接池就绪：等到 min_size 条连接真正建立并可用为止。
    # 少了这一步，紧接着的第一条 SQL 可能在池还没填满时拿不到连接
    await checkpoint_pool.wait()
    print(f"[信息] 连接池就绪：min_size={checkpoint_pool.min_size}, max_size={checkpoint_pool.max_size}")

    try:
        # 2. 用连接池构造 checkpointer
        #    构造参数是 conn：checkpointer 不自己建连接，而是向池「借」连接用。
        #    因此池的生命周期必须包住 agent 的全部调用，不能提前 close。
        checkpointer = AsyncPostgresSaver(checkpoint_pool)

        # 3. 建表（首次运行必须执行，之后重复执行安全）
        #    会在 public 下创建 4 张表：
        #      checkpoints           —— 每个 thread 每一步的完整 state（主表）
        #      checkpoint_blobs      —— 大字段（如 messages 序列化后的内容），与主表分离存放
        #      checkpoint_writes     —— 待写入/中间写入记录（支持中断后从断点续跑）
        #      checkpoint_migrations —— 建表版本记录，用于库结构升级
        #    这 4 张表由 langgraph 管理，与业务表（products / chat_threads）互不干扰。
        await checkpointer.setup()
        print("[信息] checkpointer.setup() 完成（表已就绪）")

        # 4. 初始化模型
        #    与课程截图的差异：deepseek-v4-flash 在本账号不存在（会 400），改用 deepseek-flash
        model = init_chat_model(
            model="deepseek-flash",
            extra_body={"thinking": {"type": "disabled"}},
        )

        # 5. 创建 Agent（绑定模型、工具、checkpointer）
        #    tools=[]：本例只讲记忆，不需要工具；要接工具就换成 [get_weather] 或 MCP 的 tool 列表
        agent = create_agent(
            model=model,
            tools=[],
            checkpointer=checkpointer,
        )

        # 6. 调用 Agent
        #    thread_id 就是「会话的身份」：同 id 共享记忆，不同 id 互不干扰。
        #    生产里应直接用业务表的会话主键，例如 chat_threads.id（UUID）：
        #      config={"configurable": {"thread_id": str(thread.id)}}
        config = {"configurable": {"thread_id": "thread_01"}}

        #    这里必须用 ainvoke / aget_state 这些「异步方法」，不能用 invoke：
        #    AsyncPostgresSaver 是异步实现，LangGraph 明确拒绝在主线程做同步调用，报
        #      InvalidStateError: Synchronous calls to AsyncPostgresSaver are only allowed
        #      from a different thread. From the main thread, use the async interface.
        #    （上一版用 InMemorySaver 能同步 stream_events，是因为它是同步实现）
        print("\n=== 第 1 轮（写入记忆）===")
        result = await agent.ainvoke(
            {"messages": [HumanMessage("12个苹果分给4个人，每人分几个？")]},
            config=config,
        )
        print(result["messages"][-1].text)

        print("\n=== 第 2 轮（同一 thread_id，读取记忆）===")
        result = await agent.ainvoke(
            {"messages": [HumanMessage("那如果分给3个人呢？")]},
            config=config,
        )
        # 问句里没有「苹果」也没有「12」，仍能算出 12 ÷ 3 = 4，
        # 说明上游历史已被 checkpointer 从数据库读回、拼进了上下文
        print(result["messages"][-1].text)

        # 7. 查这个 thread 的实际历史（async 版是 aget_state）
        #    第 1 轮后 2 条，第 2 轮后 4 条；数据来自数据库，不是内存。
        state = await agent.aget_state(config)
        messages = state.values.get("messages", [])
        print(f"\n=== thread_01 历史共 {len(messages)} 条 ===")
        for m in messages:
            print(f"  {type(m).__name__:14} {str(m.content)[:36]!r}")

        # 8. 反证：换 thread_id，记忆立刻清零
        #    证明记忆是按 thread_id 隔离的，而不是「模型自己记得」——模型本身完全无状态
        other = {"configurable": {"thread_id": "thread_02"}}
        print("\n=== 第 3 轮（thread_02，应无记忆）===")
        result = await agent.ainvoke(
            {"messages": [HumanMessage("刚才一共几个苹果？")]},
            config=other,
        )
        print(result["messages"][-1].text)

    finally:
        # 9. 关闭连接池
        #    必须放在 finally：池不关会留下空闲连接，脚本退出时可能刷出
        #    "Task was destroyed but it is pending" 之类的告警；
        #    常驻服务里则会持续占用 PG 的连接数配额
        await checkpoint_pool.close()
        print("\n[信息] 连接池已关闭")


# ============================================================================
# Windows 专属注意：为什么用 asyncio.Runner 而不是 asyncio.run
#
#   AsyncPostgresSaver 底层是 psycopg 异步驱动，而 psycopg 不支持 Windows 默认的
#   ProactorEventLoop，直接 asyncio.run(main()) 会抛：
#     InterfaceError: Psycopg cannot use the 'ProactorEventLoop' to run in async mode.
#
#   loop_factory=asyncio.SelectorEventLoop 让本次运行改用选择器事件循环，
#   连接与查询即恢复正常。等价的老写法是 set_event_loop_policy(WindowsSelectorEventLoopPolicy())，
#   但该策略在 Python 3.14 已弃用、且对 uvicorn 命令行启动无效，因此统一用 Runner。
#
#   这一条与本文件业务逻辑无关，纯粹是 Windows + psycopg 的平台限制。
# ============================================================================
if __name__ == "__main__":
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(main())


# ============================================================================
# 附：两种 checkpointer 的取舍
#
#   | 维度     | InMemorySaver         | AsyncPostgresSaver               |
#   |----------|-----------------------|----------------------------------|
#   | 存储位置 | 进程内存字典           | PostgreSQL（4 张 checkpoint 表）  |
#   | 进程重启 | 记忆全部丢失           | 记忆保留                         |
#   | 多进程   | 不共享                 | 共享                             |
#   | 调用方式 | 同步 invoke 也可以     | 必须 ainvoke / astream           |
#   | 适用场景 | 单测、教学、临时脚本    | 线上服务、需要断点续跑的场景      |
#
#   清理测试数据（按需执行）：
#     delete from checkpoint_writes where thread_id = 'thread_01';
#     delete from checkpoint_blobs  where thread_id = 'thread_01';
#     delete from checkpoints       where thread_id = 'thread_01';
#
#   提醒：同一 thread_id 反复运行本脚本，历史会持续累加（第 2 次运行后是 8 条），
#   这正是「持久化」的证明；要每次从零开始，改 thread_id 即可。
# ============================================================================
