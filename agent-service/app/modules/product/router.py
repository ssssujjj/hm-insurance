"""保险产品模块的 HTTP 接口层。"""

from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.schemas import PageResult
from app.infra.database import get_session
from app.modules.product.schemas import ProductResponse
from app.modules.product.service import ProductService

router = APIRouter(prefix="/api/v1/products", tags=["产品管理的相关接口"])


# 1. 抽取公共函数，来生成 service
def get_service(session: AsyncSession = Depends(get_session)):
    return ProductService(session)


# 2. 需要什么，就让 FastAPI 注入什么，把这个依赖的东西作为参数
# 3. 在参数列表中，指定这个依赖的内容的来源：Depends(来源函数名)


@router.get(path="", response_model=PageResult[ProductResponse])
async def query_product_page(
    category: str | None = None,
    product_name: str | None = None,
    page: int = 1,
    page_size: int = 20,
    service: ProductService = Depends(get_service),
):
    # 2. 查询，返回 tuple[list[Product], int]
    products, total = await service.query_product_page(
        category, product_name, page, page_size
    )
    # 3. 封装结果返回
    return PageResult(
        items=products,  # list[Product] → list[ProductResponse] 由 response_model 完成转换
        page=page,
        page_size=page_size,
        total=total,
    )

#查询候选产品
@router.get("/candidates", response_model=list[ProductResponse])
async def list_candidates(
    categories: list[str] = Query(min_length=1),
    premium_min: Decimal | None = None,
    limit_per_category: int = 5,
    session: AsyncSession = Depends(get_session),
) -> list[ProductResponse]:
    # 1.获取Service
    service = ProductService(session)
    # 2.查询结果
    return await service.list_candidates(
        categories=categories,
        premium_min=premium_min,
        limit_per_category=limit_per_category,
    )
