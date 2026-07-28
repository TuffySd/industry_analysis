from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from src.dao.user import User
from src.common.schemas.user import UserCreate, UserResponse
from src.common.core.security import verify_password, get_password_hash, create_access_token
from uuid import uuid4


class AuthService:
    """Service for authentication operations."""

    @staticmethod
    async def register(db: AsyncSession, user_data: UserCreate) -> UserResponse:
        """Register a new user."""
        # Check if user exists
        result = await db.execute(
            select(User).where(User.username == user_data.username)
        )
        if result.scalar_one_or_none():
            raise ValueError("Username already exists")

        result = await db.execute(
            select(User).where(User.email == user_data.email)
        )
        if result.scalar_one_or_none():
            raise ValueError("Email already exists")

        # Create new user
        user = User(
            id=str(uuid4()),
            username=user_data.username,
            email=user_data.email,
            hashed_password=get_password_hash(user_data.password),
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)

        return UserResponse.model_validate(user)

    @staticmethod
    async def login(
        db: AsyncSession,
        username: str,
        password: str
    ) -> tuple[UserResponse, str]:
        """Login user and return access token."""
        result = await db.execute(
            select(User).where(User.username == username)
        )
        user = result.scalar_one_or_none()

        if not user or not verify_password(password, user.hashed_password):
            raise ValueError("Invalid username or password")

        # Create access token
        access_token = create_access_token(data={"sub": user.id})

        return UserResponse.model_validate(user), access_token

    @staticmethod
    async def get_user(db: AsyncSession, user_id: str) -> UserResponse:
        """Get user by ID."""
        result = await db.execute(
            select(User).where(User.id == user_id)
        )
        user = result.scalar_one_or_none()

        if not user:
            raise ValueError("User not found")

        return UserResponse.model_validate(user)