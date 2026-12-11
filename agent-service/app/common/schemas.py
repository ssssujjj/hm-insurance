"""通用的 Pydantic 基础模型与分页结果封装。"""

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class BaseSchema(BaseModel):
    """所有响应模型的基类：允许直接从 ORM 对象构造"""

    model_config = ConfigDict(from_attributes=True)


class PageResult(BaseSchema, Generic[T]):
    """分页查询的通用返回结构。

    ``T`` 为单条记录的类型，例如 ``PageResult[ProductResponse]``。
    """

    items: list[T]      # 当前页的数据
    page: int           # 当前页码，从 1 开始
    page_size: int      # 每页条数
    total: int          # 满足条件的总条数（不是当前页条数）
