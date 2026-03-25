from fastapi import FastAPI, HTTPException, Depends, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from contextlib import asynccontextmanager
import os
import structlog
from datetime import datetime
from typing import List, Optional

from database import init_db, get_db, engine
from models import User, DataRecord
from schemas import (
    UserResponse, 
    DataRecordCreate, 
    DataRecordResponse,
    HealthCheckResponse,
    PaginatedResponse
)
from auth import get_current_user, verify_token
from cache import CacheManager

logger = structlog.get_logger()

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("Starting up data service...")
    await init_db()
    yield
    # Shutdown
    logger.info("Shutting down data service...")
    await engine.dispose()

app = FastAPI(
    title="Data Service API",
    description="Microservice for data management and retrieval",
    version="1.0.0",
    lifespan=lifespan
)

# Middleware
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("ALLOWED_ORIGINS", "*").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize cache
cache = CacheManager()

@app.get("/health", response_model=HealthCheckResponse)
async def health_check():
    """Health check endpoint for load balancers"""
    return HealthCheckResponse(
        status="healthy",
        service="data-service",
        timestamp=datetime.utcnow(),
        version="1.0.0"
    )

@app.get("/ready")
async def readiness_check():
    """Readiness check for Kubernetes"""
    try:
        # Check database connection
        from sqlalchemy import text
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return {"status": "ready"}
    except Exception as e:
        logger.error("Readiness check failed", error=str(e))
        raise HTTPException(status_code=503, detail="Not ready")

@app.get("/data/users", response_model=PaginatedResponse)
async def get_users(
    skip: int = 0,
    limit: int = 100,
    current_user: dict = Depends(get_current_user),
    db = Depends(get_db)
):
    """Get paginated list of users with caching"""
    cache_key = f"users:{skip}:{limit}"
    
    # Try cache first
    cached = await cache.get(cache_key)
    if cached:
        logger.info("Cache hit", key=cache_key)
        return cached
    
    # Query database
    users = await db.query(User).offset(skip).limit(limit).all()
    total = await db.query(User).count()
    
    result = PaginatedResponse(
        items=[UserResponse.model_validate(u) for u in users],
        total=total,
        skip=skip,
        limit=limit
    )
    
    # Cache for 5 minutes
    await cache.set(cache_key, result, ttl=300)
    
    return result

@app.get("/data/users/{user_id}", response_model=UserResponse)
async def get_user(
    user_id: str,
    current_user: dict = Depends(get_current_user),
    db = Depends(get_db)
):
    """Get specific user by ID"""
    cache_key = f"user:{user_id}"
    
    # Try cache first
    cached = await cache.get(cache_key)
    if cached:
        return UserResponse.model_validate(cached)
    
    user = await db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Cache for 10 minutes
    await cache.set(cache_key, user, ttl=600)
    
    return UserResponse.model_validate(user)

@app.post("/data/records", response_model=DataRecordResponse, status_code=201)
async def create_record(
    record: DataRecordCreate,
    current_user: dict = Depends(get_current_user),
    db = Depends(get_db)
):
    """Create a new data record"""
    db_record = DataRecord(
        **record.model_dump(),
        created_by=current_user.get("user_id")
    )
    
    db.add(db_record)
    await db.commit()
    await db.refresh(db_record)
    
    # Invalidate cache
    await cache.delete_pattern("records:*")
    
    logger.info("Record created", record_id=str(db_record.id), user=current_user.get("user_id"))
    
    return DataRecordResponse.model_validate(db_record)

@app.get("/data/records", response_model=PaginatedResponse)
async def get_records(
    skip: int = 0,
    limit: int = 100,
    category: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
    db = Depends(get_db)
):
    """Get paginated data records with optional filtering"""
    cache_key = f"records:{skip}:{limit}:{category or 'all'}"
    
    cached = await cache.get(cache_key)
    if cached:
        return cached
    
    query = db.query(DataRecord)
    
    if category:
        query = query.filter(DataRecord.category == category)
    
    records = await query.offset(skip).limit(limit).all()
    total = await query.count()
    
    result = PaginatedResponse(
        items=[DataRecordResponse.model_validate(r) for r in records],
        total=total,
        skip=skip,
        limit=limit
    )
    
    await cache.set(cache_key, result, ttl=300)
    
    return result

@app.get("/data/metrics")
async def get_metrics():
    """Service metrics for monitoring"""
    from prometheus_client import generate_latest, CONTENT_TYPE_LATEST, Counter, Histogram
    
    return generate_latest()

@app.get("/")
async def root():
    return {
        "service": "data-service",
        "version": "1.0.0",
        "docs": "/docs"
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
