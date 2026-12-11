"""客服会话模块的 ORM 模型，对应数据库 ``chat_threads`` 表。"""
from uuid import UUID, uuid4
from sqlalchemy import BigInteger, String
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.common.models import Base, CreateAtMixin, UpdateAtMixin

class ChatThread(Base, CreateAtMixin, UpdateAtMixin):
    """客服会话"""
    __tablename__ = "chat_threads"
    id: Mapped[UUID] = mapped_column(
        PG_UUID[UUID](as_uuid=True),
        primary_key=True,
        default=uuid4,
    )
    user_id: Mapped[int] = mapped_column(BigInteger)
    title: Mapped[str] = mapped_column(
        String(200),
        default="新会话",
        server_default="新会话",
    )
