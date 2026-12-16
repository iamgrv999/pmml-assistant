import asyncio
import time
from typing import AsyncGenerator
from fastapi import Request, Depends, HTTPException, status
from app.config import Settings, get_settings
from app.database.engine import AsyncSessionLocal
from sqlalchemy.ext.asyncio import AsyncSession
from app.providers.factory import create_provider
from app.providers.base import AIProvider

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session

def get_ai_provider(settings: Settings = Depends(get_settings)) -> AIProvider:
    return create_provider(settings)

class RateLimiter:
    def __init__(self):
        self.requests = {}
        self.lock = asyncio.Lock()
        
    async def check(self, key: str, max_requests: int, window: int):
        now = time.time()
        async with self.lock:
            if key in self.requests:
                window_start, count = self.requests[key]
                if now - window_start < window:
                    if count >= max_requests:
                        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many requests")
                    self.requests[key] = (window_start, count + 1)
                else:
                    self.requests[key] = (now, 1)
            else:
                self.requests[key] = (now, 1)

rate_limiter = RateLimiter()

async def rate_limit(request: Request, settings: Settings = Depends(get_settings)):
    key = request.client.host if request.client else "unknown"
    # To improve, you can extract session_id from request body/headers if needed
    await rate_limiter.check(key, settings.RATE_LIMIT_REQUESTS, settings.RATE_LIMIT_WINDOW_SECONDS)

def get_correlation_id(request: Request) -> str:
    return request.state.correlation_id if hasattr(request.state, "correlation_id") else "unknown"
