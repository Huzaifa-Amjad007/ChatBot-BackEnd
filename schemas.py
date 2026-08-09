# backend/schemas.py
from pydantic import BaseModel
from uuid import UUID

class ChatRequest(BaseModel):
    session_id: UUID
    message: str

class SessionOut(BaseModel):
    id: UUID
    title: str

    class Config:
        from_attributes = True

class MessageOut(BaseModel):
    role: str
    content: str

    class Config:
        from_attributes = True