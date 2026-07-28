from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from src.dao.database import get_db,failover_manager
from src.dao.session import Session as SessionModel
from src.dao.message import Message as MessageModel
from src.common.schemas.session import SessionCreate, SessionResponse
from src.common.schemas.message import MessageResponse
from src.intent.one_agent import OneAgent
from src.intent.memory_service import get_memory_service
from uuid import uuid4
from typing import AsyncGenerator
import json

# 默认 Agent 名称（与 agent-config.yml 中 name 字段一致）
DEFAULT_AGENT_NAME = "chat_assistant"


class ChatService:
    """Service for chat operations."""

    @staticmethod
    async def create_session(
        db: AsyncSession,
        user_id: str,
        session_data: SessionCreate
    ) -> SessionResponse:
        """Create a new chat session."""
        session = SessionModel(
            id=str(uuid4()),
            user_id=user_id,
            title=session_data.title,
        )
        db.add(session)
        await db.commit()
        await db.refresh(session)

        return SessionResponse.model_validate(session)

    @staticmethod
    async def list_sessions(db: AsyncSession, user_id: str) -> list[SessionResponse]:
        """List all sessions for a user."""
        result = await db.execute(
            select(SessionModel)
            .where(SessionModel.user_id == user_id)
            .order_by(SessionModel.updated_at.desc())
        )
        sessions = result.scalars().all()
        return [SessionResponse.model_validate(s) for s in sessions]

    @staticmethod
    async def get_session(db: AsyncSession, session_id: str) -> SessionResponse:
        """Get a specific session."""
        result = await db.execute(
            select(SessionModel).where(SessionModel.id == session_id)
        )
        session = result.scalar_one_or_none()

        if not session:
            raise ValueError("Session not found")

        return SessionResponse.model_validate(session)

    @staticmethod
    async def update_session(
        db: AsyncSession,
        session_id: str,
        session_data: SessionCreate
    ) -> SessionResponse:
        """Update a session."""
        result = await db.execute(
            select(SessionModel).where(SessionModel.id == session_id)
        )
        session = result.scalar_one_or_none()

        if not session:
            raise ValueError("Session not found")

        session.title = session_data.title
        await db.commit()
        await db.refresh(session)

        return SessionResponse.model_validate(session)

    @staticmethod
    async def delete_session(db: AsyncSession, session_id: str) -> None:
        """Delete a session."""
        result = await db.execute(
            select(SessionModel).where(SessionModel.id == session_id)
        )
        session = result.scalar_one_or_none()

        if not session:
            raise ValueError("Session not found")

        await db.delete(session)
        await db.commit()

    @staticmethod
    async def list_messages(
        db: AsyncSession,
        session_id: str
    ) -> list[MessageResponse]:
        """List all messages in a session. Parse JSON content if needed."""
        result = await db.execute(
            select(MessageModel)
            .where(MessageModel.session_id == session_id)
            .order_by(MessageModel.created_at.asc())
        )
        messages = result.scalars().all()
        
        # Parse content: if it's a JSON string starting with [, try to deserialize
        parsed_messages = []
        for m in messages:
            content = m.content
            if isinstance(content, str) and content.strip().startswith('['):
                try:
                    content = json.loads(content)
                except (json.JSONDecodeError, ValueError):
                    pass  # Keep as string if parsing fails
            
            parsed_messages.append(
                MessageResponse(
                    id=m.id,
                    session_id=m.session_id,
                    role=m.role,
                    content=content,
                    created_at=m.created_at,
                )
            )
        
        return parsed_messages

    @staticmethod
    async def create_message(
        db: AsyncSession,
        session_id: str,
        content: str | list,  # Support both text and multimodal list
        role: str = "user"
    ) -> MessageResponse:
        """Create a new message.
        
        Args:
            db: Database session
            session_id: Session ID
            content: Text content or multimodal list
            role: Message role (user / assistant)
        """
        # If content is a list, serialize to JSON string for storage
        if isinstance(content, list):
            content_str = json.dumps(content, ensure_ascii=False)
        else:
            content_str = content
        
        message = MessageModel(
            id=str(uuid4()),
            session_id=session_id,
            role=role,
            content=content_str,
        )
        db.add(message)
        await db.commit()
        await db.refresh(message)

        return MessageResponse.model_validate(message)

    @staticmethod
    async def update_message_content(db: AsyncSession, message_id: str, content: str) -> None:
        """Update message content."""
        await db.execute(
            update(MessageModel)
            .where(MessageModel.id == message_id)
            .values(content=content)
        )
        await db.commit()

    @staticmethod
    async def get_ai_response_stream(db: AsyncSession, session_id: str, user_id: str) -> AsyncGenerator[str, None]:
        """流式返回 AI 回复。

        ChatService 只负责：消息存取 + 构建 OneAgent + 委托流式输出。
        意图识别、策略加载、Skill 懒加载、记忆管理全部封装在 OneAgent.stream_reply() 中。
        """
        try:
            memory_service = await get_memory_service()
            memory_manager = await memory_service.get_memory_manager(user_id, session_id)

# 使用短连接查询历史消息，查完即还，不在整个流式过程中持有连接
            async with failover_manager.session_maker() as short_db:
                messages = await ChatService.list_messages(short_db, session_id)
            valid_messages = [m for m in messages if m.content and str(m.content).strip()]

            user_messages = [m for m in valid_messages if m.role == "user"]
            if not user_messages:
                yield "Hello! How can I help you today!"
                return

            last_message = user_messages[-1]
            history_raw = [m for m in valid_messages if m.id != last_message.id]
            original_text = str(last_message.content)

            # 构建 OneAgent 并委托流式输出
            one_agent = OneAgent.create(
                memory_manager=memory_manager,
                user_id=user_id,
                session_id=session_id,
            )
            async for chunk in one_agent.stream_reply(
                text=original_text,
                history_raw=history_raw,
                session_id=session_id,
            ):
                yield chunk

        except Exception as e:
            error_msg = f"Error: {str(e)}"
            print(f"Stream error: {error_msg}")
            import traceback
            traceback.print_exc()
            yield error_msg
