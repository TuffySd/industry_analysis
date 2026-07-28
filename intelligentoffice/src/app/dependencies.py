from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import AsyncSession
from src.dao.database import AsyncSessionLocal


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Dependency for getting database session."""
    async with AsyncSessionLocal() as session:
        yield session