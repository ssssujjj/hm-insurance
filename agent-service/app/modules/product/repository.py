"""保险产品模块的数据访问层，所有 SQL 都收敛在这里。"""
from decimal import Decimal
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.modules.product.models import Product
class ProductRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def query_by_category(self, category: str | None) -> list[Product]:
        # 1. 动态条件：产品必须是上架状态
        conditions = [Product.status == "active"]
        # 如果 category 不为空，则追加到条件中
        if category:
            conditions.append(Product.category == category)
        # 2. 查询
        result = await self.session.execute(
            select(Product).where(*conditions).order_by(Product.id.asc())
        )
        return list(result.scalars().all())

    async def query_page(
        self,
        category: str | None,
        product_name: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[Product], int]:
        """分页查询产品。

        :return: ``(当前页数据, 满足条件的总条数)``
        """
        # 1. 动态条件：上架中 + 可选分类 + 可选名称模糊匹配
        conditions = [Product.status == "active"]
        if category:
            conditions.append(Product.category == category)
        if product_name:
            conditions.append(Product.name.ilike(f"%{product_name}%"))

        # 2. 先查总数（用于前端算总页数），与列表使用同一组条件
        total = await self.session.scalar(
            select(func.count()).select_from(Product).where(*conditions)
        )

        # 3. 再查当前页数据；offset 做下界保护，避免 page<=0 时生成负偏移
        offset = max(0, (page - 1) * page_size)
        result = await self.session.execute(
            select(Product)
            .where(*conditions)
            .order_by(Product.id.asc())
            .offset(offset)
            .limit(page_size)
        )
        return list(result.scalars().all()), int(total or 0)

    #查询候选产品
    async def find_candidates(
        self,
        categories: list[str],  # ['life', 'medical']
        premium_min: Decimal | None,
        limit_per_category: int,
    ) -> list[Product]:
        # 每个险种查 limit_per_category 条，所以先定义 list，收集结果
        candidate_products: list[Product] = []

        # 利用dict去重，并保留调用方传入的险种顺序，然后遍历逐个查询
        # WHERE category = 'life' AND status = 'active' AND min_premium <= 5000
        #根据用户传入的查询产品的分类,分别遍历这个列表去查,所以得用for循环,比如用户需要查两个分类,一个分类5条,那么一共需要返回给用户10条
        #所以需要用for循环,然后每个分类查5条,然后返回给用户,分别用两个sql语句去查
        for category in dict.fromkeys(categories):
            conditions = [
                Product.status == "active",
                Product.category == category,
            ]
            if premium_min is not None:
                conditions.append(Product.min_premium <= premium_min)
            products = await self.session.scalars(
                select(Product)
                .where(*conditions)
                .order_by(
                    Product.min_premium.asc().nullslast(),
                    Product.id.asc(),
                )
                .limit(limit_per_category)
            )
            candidate_products.extend(products.all())
        return candidate_products
