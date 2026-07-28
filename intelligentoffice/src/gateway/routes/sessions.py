from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from src.dao.database import get_db
from src.gateway.routes.auth import get_current_user
from src.common.schemas.session import SessionCreate, SessionResponse
from src.common.schemas.user import UserResponse
from src.executor.chat_service import ChatService
from loguru import logger

router = APIRouter(prefix="/sessions", tags=["sessions"])


class SessionActionRequest(BaseModel):
    action: str  # 'update' or 'delete'
    title: str | None = None


@router.get("", response_model=list[SessionResponse])
async def list_sessions(
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """List all sessions for the current user. Create a default session if none exists."""
    sessions = await ChatService.list_sessions(db, current_user.id)
    
    # 如果用户没有任何会话，自动创建一个默认会话
    if not sessions:
        default_session = await ChatService.create_session(
            db, 
            current_user.id, 
            SessionCreate(title="新会话")
        )
        sessions = [default_session]
    
    return sessions


@router.post("", response_model=SessionResponse)
async def create_session(
    session_data: SessionCreate,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Create a new session."""
    return await ChatService.create_session(db, current_user.id, session_data)


@router.get("/{session_id}", response_model=SessionResponse)
async def get_session(
    session_id: str,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Get a specific session."""
    session = await ChatService.get_session(db, session_id)
    
    if session.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to access this session",
        )
    
    return session


@router.post("/{session_id}/action", response_model=SessionResponse)
async def session_action(
    session_id: str,
    action_data: SessionActionRequest,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Handle session actions (update or delete)."""


    session = await ChatService.get_session(db, session_id)
    
    if session.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to access this session",
        )
    
    if action_data.action == "update":
        if action_data.title is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Title is required for update action",
            )
        return await ChatService.update_session(db, session_id, SessionCreate(title=action_data.title))
    elif action_data.action == "delete":
        await ChatService.delete_session(db, session_id)
        return {"message": "Session deleted successfully"}
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid action: {action_data.action}. Supported actions: update, delete",
        )