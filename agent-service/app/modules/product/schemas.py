"""保险产品模块的 Pydantic 模型（DTO）。
与数据库 ``products`` 表一一对应，用于接口层的响应序列化。
"""
from __future__ import annotations
from decimal import Decimal
from pydantic import BaseModel, ConfigDict
from app.common.schemas import BaseSchema
class ProductResponse(BaseSchema):
    """保险产品响应结果"""
    id: int
    name: str
    clause_name: str
    category: str
    insurer: str
    image_url: str | None
    description: str | None
    min_premium: Decimal | None
    max_premium: Decimal | None
    target_group: str | None
    highlights: list[str] | None
    status: str
