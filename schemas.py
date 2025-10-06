from pydantic import BaseModel, EmailStr
from datetime import datetime
from typing import Optional, List

class UserBase(BaseModel):
    username: str
    email: str

class UserCreate(UserBase):
    password: str

class UserLogin(BaseModel):
    username: str
    password: str

class UserResponse(UserBase):
    id: int
    created_at: datetime
    
    class Config:
        from_attributes = True

class MessageBase(BaseModel):
    content: str

class MessageCreate(MessageBase):
    sender_id: int

class MessageResponse(MessageBase):
    id: int
    sender_id: int
    created_at: datetime
    sender: Optional[UserResponse] = None
    
    class Config:
        from_attributes = True

class ChatMessage(BaseModel):
    content: str

class RecentMessagesResponse(BaseModel):
    messages: List[MessageResponse]
    count: int
    source: str = "database"