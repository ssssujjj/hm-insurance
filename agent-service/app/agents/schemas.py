from typing import Literal
from langgraph.graph import MessagesState
from pydantic import BaseModel, Field
#补充意图类型、路由结果和主Graph的State
# 路由意图常量
Intent = Literal[
    "chitchat",   #闲聊
    "recommendation_plan",    #保险方案推荐
    "claim",     #理赔
    "human_handoff",    #转人工
    "fallback",   #意图识别失败
]
class RouteResult(BaseModel):
    """意图识别结果"""
    intent: Intent = Field(description="本轮消息应该进入的工作流")
    reason: str = Field(description="判断该意图的理由")
class InsuranceAgentState(MessagesState):
    """保险顾问主Graph状态"""
    previous_workflow: Intent
    active_workflow: Intent