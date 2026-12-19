"""构建 RAG 知识库：把 products 表中的产品条款全部解析、切分并写入向量库和数据库。

流程（与 notebooks/rag_pipeline.ipynb 的笔记一致）：
    1. 初始化 EmbeddingModel（DashScope text-embedding-v4，1024 维）
    2. 初始化 Milvus VectorStore（稠密向量 + BM25 中文稀疏向量混合检索）
    3. 初始化 RAGPipeline
    4. 从 products 表查询全部产品
    5. 逐个产品调用 RAGPipeline.ingest：条款解析 → Markdown 优化 → 父子块切分
       → 子块写 Milvus、父块写 PostgreSQL

运行（在 agent-service 目录下）：
    uv run python scripts/ingest_rag.py
"""
from __future__ import annotations
import asyncio
import sys
from pathlib import Path

# 直接以脚本方式运行时，sys.path[0] 是 scripts/ 而不是项目根目录，
# 这里手动把 agent-service 加入 sys.path，保证 `import app` 能找到。
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from langchain_community.embeddings import DashScopeEmbeddings
from langchain_milvus import BM25BuiltInFunction, Milvus

from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.infra.database import AsyncSessionFactory
from app.modules.product.service import ProductService
from app.rag.pipeline import RAGPipeline

logger = get_logger(__name__)

COLLECTION_NAME = "insurance_collection"


def build_embedding_model() -> DashScopeEmbeddings:
    """初始化向量模型：DashScope text-embedding-v4，默认输出 1024 维。"""
    return DashScopeEmbeddings(
        model="text-embedding-v4",
        dashscope_api_key=settings.rag.dashscope_api_key,
    )


def build_vector_store(embeddings: DashScopeEmbeddings) -> Milvus:
    """初始化 Milvus VectorStore，首次写入时会自动创建 Collection。

    - 稠密字段 dense：由 embedding 模型生成
    - 稀疏字段 sparse：Milvus 内置 BM25 全文检索，中文分词
    - 元数据 product_id / parent_id 由第一条文档的 metadata 推断为独立字段
    """
    return Milvus(
        embedding_function=embeddings,
        collection_name=COLLECTION_NAME,
        builtin_function=BM25BuiltInFunction(analyzer_params={"type": "chinese"}),
        vector_field=["dense", "sparse"],
        connection_args={"uri": settings.rag.milvus_url},
        auto_id=True,
    )

async def load_products():
    """查询全部上架产品；Session 用完即关，避免长耗时入库期间占用数据库连接。"""
    async with AsyncSessionFactory() as session:
        service = ProductService(session)
        return await service.list_products(None)

async def main() -> None:
    configure_logging(settings.logging.level)
    logger.info(
        "开始构建 RAG 知识库",
        collection=COLLECTION_NAME,
        milvus=settings.rag.milvus_url,
    )
    # 1~3. 初始化向量模型、向量库与 Pipeline
    embeddings = build_embedding_model()
    vector_store = build_vector_store(embeddings)
    pipeline = RAGPipeline(vector_store)

    try:
        # 4. 查询全部产品
        products = await load_products()
        logger.info("待处理产品数量", count=len(products))
        # 5. 逐个产品构建知识库；单个产品失败不影响其他产品继续
        succeeded = 0
        failed: list[int] = []
        for index, product in enumerate(products, start=1):
            logger.info(
                "开始处理产品",
                index=index,
                total=len(products),
                product_id=product.id,
                name=product.name,
                clause_name=product.clause_name,
            )
            try:
                await pipeline.ingest(product)
                succeeded += 1
                logger.info("产品入库完成", product_id=product.id, name=product.name)
            except Exception:
                failed.append(product.id)
                logger.exception(
                    "产品入库失败，已跳过",
                    product_id=product.id,
                    name=product.name,
                )
        logger.info(
            "RAG 知识库构建结束",
            total=len(products),
            succeeded=succeeded,
            failed=len(failed),
            failed_product_ids=failed,
        )
    finally:
        # 释放 MinerU 客户端连接
        pipeline.close()
if __name__ == "__main__":
    asyncio.run(main())
