"""对话模块的业务逻辑层：会话归属校验 + 调用 Agent 生成回复。
分层职责：
- 校验「这个 thread_id 是否属于当前用户」属于业务规则，放在这里；
- SQL 收敛在 ChatThreadRepository，Agent 只是被调用方，避免 service 直接碰模型细节；
- SSE 事件在这里组装好（ServerSentEvent），路由只负责把事件原样转给客户端。
"""
from __future__ import annotations
from collections.abc import AsyncIterator
from fastapi.sse import ServerSentEvent
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.logging import get_logger
from app.modules.chat_threads.exceptions import ChatThreadNotFound
from app.modules.chat_threads.repository import ChatThreadRepository
from .schemas import ChatRequest
logger = get_logger(__name__)

class ChatService:
    """对话服务。一次请求一个实例：session 管连接，agent 是全进程单例。
    agent 由路由层从 get_insurance_agent() 取来注入，不在本类里创建，
    否则会绕开 lifespan 对 checkpointer 生命周期的统一管理。
    """
    def __init__(self, session: AsyncSession, agent: CompiledStateGraph) -> None:
        self.agent = agent
        self.repository = ChatThreadRepository(session)
    async def chat_stream(self, user_id: int, request: ChatRequest) -> AsyncIterator[ServerSentEvent]:
        """实现 Agent 流式对话的函数，逐段产出 SSE 事件。
        注意仍然是异步生成器（内部 yield），调用方要用 `async for` 消费；
        直接 await 只能拿到生成器对象本身，不会有任何内容产出。
        """
        # 1. 校验，判断当前 thread_id 是否属于当前用户
        chat_thread = await self.repository.required_owner(user_id, request.thread_id)
        if not chat_thread:
            # 指定会话不属于当前用户（或压根不存在）——两种情况合并报同一个错，
            # 避免通过错误信息探测他人是否存在某个会话。
            raise ChatThreadNotFound()
        # 2. 组织消息
        # create_agent 的输入约定是 {"messages": [...]}；历史消息由 checkpointer 按 thread_id 自动补齐，
        # 这里只放本次用户新说的这一句。
        _input = {"messages": [HumanMessage(request.message)]}
        # 3. 组织 config，实现会话记忆
        # checkpointer 用 thread_id 区分会话；这里直接传 UUID，交给驱动层做序列化。
        config = {"configurable": {"thread_id": request.thread_id}}
        # 4. 调用 Agent,流式调用
        # astream_events(version="v3") 返回一个 AsyncGraphRunStream（需 await 才拿到），
        # 它把「事件流」拆成若干投影（projection）：messages / values / lifecycle ...
        # 这里只订阅 messages，即每次模型调用的流式消息对象。
        stream = await self.agent.astream_events(
            _input,
            config,
            version="v3"
        )
        # 5. 返回结果,用sse格式返回
        # 两层 async for 不能写成普通 for：
        # v3 的投影在异步模式下被绑定为异步迭代器，用同步 for 会直接抛
        # TypeError: 'async for' required / 该通道只能异步迭代。
        # 外层 messages：每次 LLM 调用一个 AsyncChatModelStream；
        # 内层 message.text：该次调用的文本增量（token 片段）。
        # async for message in stream.messages:
        #     async for chunk in message.text:
        #         yield ServerSentEvent(data=chunk, event="message")
        async for event in stream:
            method = event['method']
            # 判断事件类型，可以是messages、interrupts等等
            if method == 'messages':
                data = event['params']['data'][0]
                if isinstance(data, AIMessage):
                    yield ServerSentEvent(data=data.text, event="message")
                elif data.get('delta') and data['delta'].get('text'):
                    yield ServerSentEvent(data=data['delta'].get('text'), event="message")
        # 结束标记：前端据此收尾，避免 EventSource 一直挂着等下一帧
        yield ServerSentEvent(data="END", event="done")
