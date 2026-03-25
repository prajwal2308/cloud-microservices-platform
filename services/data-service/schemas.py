from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import List, Optional
from uuid import UUID

class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: UUID
    email: str
    name: Optional[str]
    created_at: datetime

class DataRecordCreate(BaseModel):
    category: str
    value: float

class DataRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: UUID
    user_id: UUID
    category: str
    value: float
    created_at: datetime

class HealthCheckResponse(BaseModel):
    status: str
    service: str
    timestamp: datetime
    version: str

class PaginatedResponse(BaseModel):
    items: List[UserResponse] | List[DataRecordResponse]
    total: int
    skip: int
    limit: int
