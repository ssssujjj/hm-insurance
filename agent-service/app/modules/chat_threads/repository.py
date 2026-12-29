"""客服会话模块的数据访问层，所有 SQL 都收敛在这里。"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from .models import ChatThread
class ChatThreadRepository:
    def __init__(self, session: AsyncSession):
        self.session = session
    #新增会话
    async def add(self, chat_thread: ChatThread):
        self.session.add(chat_thread)
    #根据用户id查询会话
    async def list_by_user_id(self, user_id: int) -> list[ChatThread]:
        # 1.根据user_id查询会话
        threads = await self.session.scalars(
            # SELECT * FROM chat_threads WHERE user_id = 1
            select(ChatThread).where(ChatThread.user_id == user_id)
            .order_by(ChatThread.updated_at.desc(),
                      ChatThread.created_at.desc()
                      )
        )
        # 2.返回列表
        return threads.all()

    #删除会话
    async def delete(self, chat_thread: ChatThread):
        # 只标记删除，真正的 DELETE 在事务提交时才发出去
        await self.session.delete(chat_thread)

    #校验会话拥有者,重命名会话
    async def required_owner(self,user_id : int,id : str):
        return await self.session.scalar(
            select(ChatThread).where(ChatThread.user_id == user_id, ChatThread.id == id)
        )

    
