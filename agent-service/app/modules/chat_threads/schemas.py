"""客服会话模块的请求与响应模型。"""
from datetime import datetime
from typing import Literal
from uuid import UUID
from pydantic import Field, field_validator
from app.common.schemas import BaseSchema

class ChatThreadCreate(BaseSchema):
    """创建会话请求"""
    title: str = Field(default="新会话", min_length=1, max_length=200)
    @field_validator("title", mode="before")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        # 非字符串（None、数字等）原样交给后续类型校验，避免 strip 抛 AttributeError
        if isinstance(value, str):
            return value.strip()
        return value

class ChatThreadResponse(BaseSchema):
    """会话响应"""
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime

class ChatMessageResponse(BaseSchema):
    """历史消息"""
    # role 用 Literal 限定取值：OpenAPI 里会显示成枚举，前端能直接照着分支渲染气泡
    # （user 靠右、assistant 靠左），也避免把模型侧的 system/tool 消息误传给前端
    role: Literal["user", "assistant"]
    content: str

class ChatHistoryResponse(BaseSchema):
    """会话历史响应"""
    thread_id: UUID
    # 按时间正序排列的对话记录，前端直接顺序渲染即可
    messages: list[ChatMessageResponse]
