from pydantic import Field
from uuid import UUID
from app.common.schemas import BaseSchema

class ChatRequest(BaseSchema):
    thread_id:UUID
    message:str = Field(min_length=1)