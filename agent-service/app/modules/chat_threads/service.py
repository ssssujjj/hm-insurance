"""客服会话模块的业务逻辑层，负责编排 repository 与事务边界。"""
from uuid import UUID
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy.ext.asyncio import AsyncSession
from .exceptions import ChatThreadNotFound
from .models import ChatThread
from .repository import ChatThreadRepository
from .schemas import ChatHistoryResponse, ChatMessageResponse
def _extract_text(content: object) -> str:
    """从消息内容里取出纯文本。

    langchain 1.x 的 content 可能是 str，也可能是内容块列表
    （如 [{"type": "text", "text": "..."}]）；两种都要兼容，
    否则历史接口要么报错，要么把结构体原样吐给前端。
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
        return "".join(parts)
    return str(content)


class ChatThreadService:
    def __init__(self, session: AsyncSession, agent: CompiledStateGraph):
        self.session = session
        self.repository = ChatThreadRepository(session)
        self.agent = agent

    async def add(self, user_id: int, title: str):
        # 用上下文管理，开启事务，运行完成，自动commit，出现异常，自动rollback
        async with self.session.begin():
            # 创建对象，对象 映射 到数据库 一条数据
            chat_thread = ChatThread(user_id=user_id, title=title)
            # 新增对象，就是插入一条数据
            await self.repository.add(chat_thread)
            return chat_thread

    async def list_by_user(self, user_id: int):
        return await self.repository.list_by_user_id(user_id)

    # 重命名会话
    async def rename(self, user_id: int, id: UUID, title: str):
        async with self.session.begin():
            # 1.查询会话,校验会话是否属于当前用户
            chat_thread = await self.repository.required_owner(user_id, id)
            if not chat_thread:
                raise ChatThreadNotFound()
            # 2.修改标题
            chat_thread.title = title
            # 3.刷新数据
            await self.session.flush()
            await self.session.refresh(chat_thread)
            return chat_thread

    # 查询会话历史
    async def get_chat_history(self, user_id: int, thread_id: UUID) -> ChatHistoryResponse:
        # 1. 校验当前会话是否属于当前用户
        chat_thread = await self.repository.required_owner(user_id, thread_id)
        if not chat_thread:
            # raise：抛出异常，代码立刻终止，把异常交给调用者（router / 全局异常处理器）处理
            raise ChatThreadNotFound()

        # 2. 查询会话历史
        # 与写入时保持同一个 key：写入用的 UUID 会被 checkpointer 按字符串落库，这里统一转 str
        config = {"configurable": {"thread_id": str(thread_id)}}
        state_snapshot = await self.agent.aget_state(config)

        # 3. 封装历史消息
        messages: list[ChatMessageResponse] = []
        # StateSnapshot 是命名元组，历史消息在 .values 里；会话刚建立、尚未对话时 values 可能为空
        for message in state_snapshot.values.get("messages") or []:
            # 判断类型，决定 role
            if isinstance(message, HumanMessage):
                role = "user"
            elif isinstance(message, AIMessage):
                role = "assistant"
            else:
                # ToolMessage / SystemMessage 属 Agent 内部流程，不暴露给前端
                continue

            if message.text:
                messages.append(
                    ChatMessageResponse(role=role, content=_extract_text(message.text))
                )

        return ChatHistoryResponse(
            thread_id=thread_id,
            messages=messages,
        )

    # 删除会话
    async def remove(self, user_id: int, id: UUID):
        async with self.session.begin():
            # 1. 查询会话，校验会话是否属于当前用户
            chat_thread = await self.repository.required_owner(user_id, id)
            if not chat_thread:
                raise ChatThreadNotFound()
            # 2. 删除会话的历史消息（State 的所有的快照）
            # 走 checkpointer 的连接池，与业务库事务无关，内部按 str(thread_id) 清理
            # checkpoints / checkpoint_blobs / checkpoint_writes 三张表
            await self.agent.checkpointer.adelete_thread(id)
            # 3. 删除会话
            await self.repository.delete(chat_thread)
