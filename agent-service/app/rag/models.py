"""RAG 模块的 ORM 模型，对应数据库 ``parent_chunks`` 表。"""
from uuid import UUID
from sqlalchemy import ARRAY, BigInteger, String, Text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.common.models import Base, CreateAtMixin
class ParentChunk(Base, CreateAtMixin):
    """父知识块"""
    __tablename__ = "parent_chunks"
    id: Mapped[UUID] = mapped_column(
        PG_UUID[UUID](as_uuid=True),
        primary_key=True,
    )
    product_id: Mapped[int] = mapped_column(BigInteger)
    clause_name: Mapped[str] = mapped_column(String(300))
    section_path: Mapped[list[str]] = mapped_column(
        ARRAY[str](Text),
        default=list,
    )
    content: Mapped[str] = mapped_column(Text)
