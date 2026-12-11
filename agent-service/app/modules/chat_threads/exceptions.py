from app.core.exceptions import ApplicationError
class ChatThreadNotFound(ApplicationError):
    status_code: int = 400
    code: str = "CHAT_THREAD_NOT_FOUND"
    message: str = "当前会话不存在或者不属于当前用户"