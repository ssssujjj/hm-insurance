"""Agent 可调用的工具集合。
每个工具都是「薄壳」：只负责把模型的入参翻译成一次 Service 调用，再把结果转成
可序列化的结构返回。业务规则、SQL 一律留在 modules 层，工具本身不做查询、不做校验，
这样同一个能力既能被 HTTP 路由复用，也能被 Agent 复用，两边行为不会分叉。
"""
from decimal import Decimal

from langchain.tools import tool
from fastapi.encoders import jsonable_encoder

from app.infra.database import AsyncSessionFactory
from app.modules.product.models import Product
from app.modules.product.service import ProductService


@tool
async def query_candidate_products(
    categories: list[str],
    premium_min: Decimal | None = None,
    limit_per_category: int = 5,
):
    """
    根据险种和保费条件查询可用于推荐的候选保险产品。当用户咨询具体保险产品或需要保险产品推荐时使用。

    Args:
        categories: 产品分类列表，可选值为 medical、critical_illness、life、accident。
        premium_min: 最低保费上限，可选参数，只返回最低保费小于该值的产品。
        limit_per_category: 每个险种最多返回的产品数量，可选参数，默认5。
    """
    async with AsyncSessionFactory() as session:
        # 1.初始化Service
        service = ProductService(session)
        # 2.调用Service，得到候选产品
        products: list[Product] = await service.list_candidates(
            categories,
            premium_min,
            limit_per_category,
        )
        # 3.返回给AI，最好把Product处理成json返回
        return jsonable_encoder(products)


@tool
async def query_product_clause(
    query: str,
    k: int = 3,
    product_id: int | None = None,
    product_name: str | None = None,
) -> str:
    """查询指定保险产品的条款内容。

    Args:
        query: 需要从保险条款中查询的问题。
        k: 返回的文档数量，默认 3。
        product_id: 保险产品ID；已知ID时优先传。
        product_name: 保险产品名称；不知道ID时直接传产品名称。
    """
    # 1. 没给 product_id 时，按产品名称解析出 ID
    if product_id is None:
        if not product_name:
            return "请提供产品名称或产品ID，才能查询对应的保险条款。"
        async with AsyncSessionFactory() as session:
            service = ProductService(session)
            products, _ = await service.query_product_page(
                category=None,
                product_name=product_name,
                page=1,
                page_size=5,
            )
        # 精确同名优先；只有一个模糊匹配也直接用
        exact = [p for p in products if p.name == product_name]
        if exact:
            product_id = exact[0].id
        elif len(products) == 1:
            product_id = products[0].id
        elif not products:
            return f"没有找到名称包含「{product_name}」的保险产品，请确认产品名称。"
        else:
            options = "\n".join(f"- id={p.id}：{p.name}" for p in products)
            return f"找到多个匹配产品，请确认具体是哪一个：\n{options}"

    # 2. 用 product_id 检索条款
    from app.rag import retriever
    chunks = await retriever.retrieve(query, k, product_id)
    if not chunks:
        return "没有查询到相关保险条款。"
    return "\n\n".join(
        f"章节：{' > '.join(chunk.section_path)}\n"
        f"内容：{chunk.content}"
        for chunk in chunks
    )
