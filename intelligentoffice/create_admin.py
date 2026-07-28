#!/usr/bin/env python3
"""Script to create or update the admin user."""

import asyncio
import sys
import os

# Add src to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy import select
from core.security import get_password_hash
from models.user import User
from uuid import uuid4

# Database URL
DATABASE_URL = "postgresql+asyncpg://alyuser:Aliyun123456@pgm-bp13wdvk09c68zlewo.pg.rds.aliyuncs.com:5432/agentscope"

async def create_admin():
    """Create admin user if not exists."""
    engine = create_async_engine(DATABASE_URL, echo=True)
    AsyncSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with AsyncSessionLocal() as session:
        # Check if admin exists
        result = await session.execute(select(User).where(User.username == "admin"))
        existing_admin = result.scalar_one_or_none()
        
        if existing_admin:
            # Update password
            existing_admin.hashed_password = get_password_hash("000000")
            await session.commit()
            print("✓ Admin user password updated")
            print(f"  ID: {existing_admin.id}")
            print(f"  Username: {existing_admin.username}")
            print(f"  Email: {existing_admin.email}")
        else:
            # Create new admin user
            admin_user = User(
                id=str(uuid4()),
                username="admin",
                email="admin@example.com",
                hashed_password=get_password_hash("000000"),
            )
            session.add(admin_user)
            await session.commit()
            print("✓ Admin user created")
            print(f"  ID: {admin_user.id}")
            print(f"  Username: admin")
            print(f"  Password: 000000")
            print(f"  Email: admin@example.com")
    
    await engine.dispose()

if __name__ == "__main__":
    asyncio.run(create_admin())