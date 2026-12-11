"""客服会话模块的 HTTP 接口层。"""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.database import get_session

from .schemas import ChatHistoryResponse, ChatThreadCreate, ChatThreadResponse
from .service import ChatThreadService

router = APIRouter(prefix="/api/v1/chat-threads", tags=["会话管理的接口"])


def get_service(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> ChatThreadService:
    # agent 不是 Depends 依赖，而是 lifespan 放进 app.state 的全局单例，直接取用。
    # 不能写成 `agent = request.app.state.agent` 这种「参数默认值」：
    # 默认值在函数定义（即模块导入）时就求值，那时 request 还不存在，会抛 NameError。
    agent: CompiledStateGraph = request.app.state.agent
    return ChatThreadService(session, agent)


# 创建会话
@router.post(path="", response_model=ChatThreadResponse)
async def create_chat_thread(
    request: ChatThreadCreate,
    user_id: Annotated[int, Header(alias="x-user-id")],
    service: ChatThreadService = Depends(get_service),
):
    # 创建会话
    return await service.add(user_id, request.title)


# 获取会话列表
@router.get(path="", response_model=list[ChatThreadResponse])
async def list_by_user(
    user_id: Annotated[int, Header(alias="x-user-id")],
    service: ChatThreadService = Depends(get_service),
):
    return await service.list_by_user(user_id)


# 重命名会话（函数名不能与上面的列表接口重名，否则 OpenAPI 的 operationId 会撞车）
@router.patch(path="/{thread_id}", response_model=ChatThreadResponse)
async def rename_chat_thread(
    thread_id: UUID,
    request: ChatThreadCreate,
    user_id: Annotated[int, Header(alias="x-user-id")],
    service: ChatThreadService = Depends(get_service),
):
    return await service.rename(user_id, thread_id, request.title)


# 删除会话（连带清理该会话在 checkpointer 里的全部快照）
@router.delete(path="/{thread_id}", status_code=204)
async def delete_chat_thread(
    thread_id: UUID,
    user_id: Annotated[int, Header(alias="x-user-id")],
    service: ChatThreadService = Depends(get_service),
) -> None:
    # 越权与「会话不存在」统一抛 ChatThreadNotFound → 全局处理器返回 400；
    # 成功时不返回响应体，只给 204（前端 api.ts 的 deleteChatThread 按 204 处理）
    await service.remove(user_id, thread_id)


# 查询会话历史
@router.get(path="/{thread_id}/messages", response_model=ChatHistoryResponse)
async def get_chat_history(
    thread_id: UUID,
    user_id: Annotated[int, Header(alias="x-user-id")],
    service: ChatThreadService = Depends(get_service),
):
    # 历史来自 checkpointer 而非业务库；越权时 service 抛 ChatThreadNotFound，
    # 普通 JSON 接口的异常处理器能正常返回 400（不像 SSE 只能推一条 error 事件）
    return await service.get_chat_history(user_id, thread_id)
