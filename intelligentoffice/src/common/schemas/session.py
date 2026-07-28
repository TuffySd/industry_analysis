from pydantic import BaseModel
from datetime import datetime


class SessionCreate(BaseModel):
    title: str


class SessionUpdate(BaseModel):
    title: str


class SessionResponse(BaseModel):
    id: str
    user_id: str
    title: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True