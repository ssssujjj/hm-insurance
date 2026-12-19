"""保险顾问 Agent：全局唯一的智能体实例（模型 + 工具 + 会话记忆）。

设计要点：
1. 单例。Agent 的构造要读配置、装配工具、绑定 checkpointer，属于进程级资源，
   每个请求都重建既浪费又会让已建立的会话状态对不上，因此全进程只建一次。
2. 依赖外部传入 checkpointer，而不是在本模块里自行创建。
   这样「连接池的生命周期」仍由 app/infra/checkpointer.py 与 lifespan 统一管理，
   Agent 只做使用者，避免两处都去 open/close 同一个池。
3. 只支持异步调用。绑定的是 AsyncPostgresSaver，同步 invoke 会抛 InvalidStateError，
   路由层必须用 ainvoke / astream。
"""
from __future__ import annotations

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from app.agents.tools import query_candidate_products,query_product_clause
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

SYSTEM_PROMPT = """
你是“安心保”的智能保险顾问。
你需要使用专业、准确、容易理解的语言回答用户的保险问题。
当信息不足时，应先向用户追问，不要编造保险产品或保障内容。
- 给用户推荐保险方案时，必须先查询候选产品，根据用户画像，推荐合适的保险组合，再调用工具保存方案。
- 回答保险产品的条款问题时，必须先调用query_product_clause查询对应产品的保险条款，再根据检索结果回答。
- 你的回答必须是基于检索到的保险条款，不要编造保险条款中没有的信息。如果没有相关条款，如实告知用户。
- 回答要简短、精确，不要长篇大论。
"""

# 模块级单例：init 时写入，get 时读取；进程内只保存一份
_insurance_agent: CompiledStateGraph | None = None


# agent在整个系统中，只初始化一次，
async def init_insurance_agent(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    """初始化保险顾问 Agent，返回绑定好 model / tools / checkpointer 的图。
    checkpointer 由调用方（lifespan）传入，通常来自 app.infra.checkpointer.init_checkpointer()。
    """
    # 幂等：重复进入 lifespan（测试里常见）直接复用，避免重复构造
    global _insurance_agent
    if _insurance_agent is not None:
        logger.debug("保险顾问 Agent 已初始化，跳过重复构造")
        return _insurance_agent
    # 1. 初始化模型
    model = init_chat_model(
        model=settings.llm.chat_model,
        api_key=settings.llm.api_key,
        extra_body={"thinking": {"type": "disabled"}}
    )
    # 2. 创建Agent，绑定model，tools，Checkpointer
    agent = create_agent(
        model=model,
        tools=[query_candidate_products,query_product_clause],
        checkpointer=checkpointer,
        system_prompt=SYSTEM_PROMPT
    )
    _insurance_agent = agent
    logger.info("保险顾问Agent初始化完毕~✅")
    return agent


def get_insurance_agent() -> CompiledStateGraph:
    """供路由依赖注入使用；未初始化直接报错，避免 None 流到深层代码才暴露。"""
    if _insurance_agent is None:
        raise RuntimeError("保险顾问 Agent 尚未初始化，请先执行 init_insurance_agent()")
    return _insurance_agent
