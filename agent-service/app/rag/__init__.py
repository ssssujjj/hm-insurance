from langchain_milvus import BM25BuiltInFunction, Milvus
from app.core.config import settings
from app.rag.pipeline import RAGPipeline
from app.rag.retriever import ParentChunkRetriever
from langchain_community.embeddings import DashScopeEmbeddings
# 1.初始化向量模型（沿用 DashScope text-embedding-v4，默认 1024 维）
embeddings = DashScopeEmbeddings(
    model="text-embedding-v4",
    dashscope_api_key=settings.rag.dashscope_api_key,
)
# 2、初始化 VectorStore，会自动创建Collection
vector_store = Milvus(
    embedding_function=embeddings,
    collection_name="insurance_collection",
    builtin_function=BM25BuiltInFunction(analyzer_params={"type": "chinese"}),
    vector_field=["dense", "sparse"],
    connection_args={"uri": settings.rag.milvus_url},
    auto_id=True,
)
# 3.创建模块级Pipeline和Retriever
pipeline = RAGPipeline(vector_store)
retriever = ParentChunkRetriever(vector_store)

def close_rag() -> None:
    """关闭RAG组件"""
    pipeline.close()
    vector_store.client.close()
__all__ = ['pipeline', 'retriever', 'vector_store', 'close_rag']