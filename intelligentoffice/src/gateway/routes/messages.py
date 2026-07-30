from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from src.dao.database import get_db,failover_manager
from src.gateway.routes.auth import get_current_user
from src.common.schemas.message import MessageCreate, MessageResponse
from src.common.schemas.user import UserResponse
from src.executor.chat_service import ChatService
from src.intent.memory_service import get_memory_service
from src.app.config import settings
from src.risk.service import get_risk_control_service
from src.risk.exceptions import RiskBlockedException
from src.risk.schema import RiskAction
from src.executor.graph_parser import GraphBuffer
from src.executor.ag_ui_event import AgUiEvent, CustomEvent
from loguru import logger
import asyncio
import httpx
import json
import re
from datetime import datetime

router = APIRouter(prefix="/sessions", tags=["messages"])

def _replace_special_quotes(text: str) -> str:
    """替换历史遗留的右引号占位符；保留 ★，避免破坏合法评级符号。"""
    return text.replace("✿", "”") if "✿" in text else text


async def verify_message_access(
        session_id: str,
        current_user: UserResponse = Depends(get_current_user),
        db: AsyncSession = Depends(get_db)
):
    """Verify user has access to the session."""
    session = await ChatService.get_session(db, session_id)

    if session.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to access this session",
        )

    return session


@router.get("/{session_id}/messages", response_model=list[MessageResponse])
async def list_messages(
        session_id: str,
        current_user: UserResponse = Depends(get_current_user),
        db: AsyncSession = Depends(get_db)
):
    """List all messages in a session."""
    await verify_message_access(session_id, current_user, db)
    return await ChatService.list_messages(db, session_id)


@router.post("/{session_id}/messages")
async def create_message(
        session_id: str,
        message_data: MessageCreate,
        current_user: UserResponse = Depends(get_current_user),
        db: AsyncSession = Depends(get_db)
):
    task_start_time = datetime.now()
    current_time = task_start_time.strftime("%Y-%m-%d %H:%M:%S")
    print("current_time: ", current_time)
    """Create a new message (user message) and get AI response with streaming."""
    await verify_message_access(session_id, current_user, db)

    # Get backend type from message data
    backend = message_data.backend or "agentscope-py"
    print(f"[DEBUG] backend parameter: {backend}")
    print(f"[DEBUG] message_data.backend: {message_data.backend}")

    # ========== Risk Control: Input Check ==========
    risk_service = await get_risk_control_service()

    # Extract text content from message (handle both text and multimodal content)
    content_to_check = ""
    if isinstance(message_data.content, str):
        content_to_check = message_data.content
    elif isinstance(message_data.content, list):
        # Extract text from multimodal content
        for item in message_data.content:
            if isinstance(item, dict) and item.get("type") == "text":
                content_to_check += item.get("text", "")
            elif isinstance(item, str):
                content_to_check += item

    # Check input content for violations
    try:
        await risk_service.check_input_or_raise(
            content=content_to_check,
            user_id=current_user.id,
            context={"session_id": session_id}
        )
    except RiskBlockedException as e:
        # Return blocked response immediately
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "content_blocked",
                "message": e.message,
                "category": e.category.value if e.category else None,
                "level": e.level.value if e.level else None,
            }
        )
    # ========== End Risk Control Input Check ==========

    # Save user message first
    user_message = await ChatService.create_message(
        db,
        session_id,
        message_data.content,
        "user"
    )

    # Create AI message placeholder (will be updated during streaming)
    ai_message = await ChatService.create_message(
        db,
        session_id,
        "",
        "assistant"
    )

    async def generate_stream():
        """Generate streaming response following AG-UI Protocol specification.

        Event Types (AG-UI Protocol):
        - RUN_STARTED: Start of agent run
        - TEXT_MESSAGE_START: Start of text message
        - TEXT_MESSAGE_CONTENT: Text content chunk (delta)
        - TEXT_MESSAGE_END: End of text message
        - TOOL_CALL_START: Tool call initiated
        - TOOL_CALL_ARGS: Tool call arguments (streaming)
        - TOOL_CALL_END: Tool call arguments complete
        - TOOL_CALL_RESULT: Tool execution result
        - CUSTOM_GRAPH: Graph data event
        - CUSTOM/industry_report_chart: Structured industry report chart
        - RUN_FINISHED: Successful completion
        - RUN_ERROR: Error occurred
        """
        full_content = ""
        stream_db = None
        stream_db_gen = None
        message_id = ai_message.id
        run_id = f"run_{session_id}_{message_id}"
        graph_buffer = GraphBuffer()  # 图表解析缓冲区

        try:
            # Create a new database session for streaming operations
            from src.dao.database import get_db
            # stream_db_gen = get_db()
            # stream_db = await stream_db_gen.__anext__()

            # Send RUN_STARTED event
            yield f"data: {json.dumps({'type': 'RUN_STARTED', 'runId': run_id, 'threadId': session_id}, ensure_ascii=False)}\n\n"

            # Send TEXT_MESSAGE_START event
            yield f"data: {json.dumps({'type': 'TEXT_MESSAGE_START', 'messageId': message_id, 'role': 'assistant'}, ensure_ascii=False)}\n\n"

            async for chunk in ChatService.get_ai_response_stream(None, session_id, current_user.id):
                # Check if chunk contains special event markers
                if '__INTENT__' in chunk:
                    # \u610f\u56fe\u5f15\u64ce\u8f93\u51fa \u2014 \u8f6c\u4e3a\u4e00\u4e2a\u72ec\u7acb\u7684 INTENT_RECOGNIZED \u4e8b\u4ef6\u4f9b\u524d\u7aef\u72ec\u7acb\u6e32\u67d3
                    match = re.search(r'__INTENT__(.+?)__', chunk, re.DOTALL)
                    if match:
                        try:
                            intent_event = json.loads(match.group(1))
                            from src.executor.ag_ui_event import AgUiEvent
                            yield AgUiEvent.intent_recognized(
                                message_id=message_id,
                                intent_type=intent_event.get('intentType', ''),
                                intent_name=intent_event.get('intentName', ''),
                                skills=intent_event.get('skills', []),
                                is_fallback=intent_event.get('isFallback', False),
                                rewritten_text=intent_event.get('rewrittenText'),
                                parent_message_id=message_id,
                            ).to_sse()
                        except json.JSONDecodeError:
                            pass
                    continue

                elif '__TOOL_USE__' in chunk:
                    # Extract tool use event
                    match = re.search(r'__TOOL_USE__(.+?)__', chunk, re.DOTALL)
                    if match:
                        try:
                            tool_event = json.loads(match.group(1))
                            tool_call_id = tool_event.get('id', '')
                            tool_name = tool_event.get('name', '')
                            tool_display_name = tool_event.get('displayName', tool_name)  # 使用中文名称
                            tool_input = tool_event.get('input', {})

                            # Send TOOL_CALL_START with display name
                            yield f"data: {json.dumps({'type': 'TOOL_CALL_START', 'toolCallId': tool_call_id, 'toolCallName': tool_display_name, 'parentMessageId': message_id}, ensure_ascii=False)}\n\n"

                            # Send TOOL_CALL_ARGS (complete arguments as single chunk)
                            if tool_input:
                                yield f"data: {json.dumps({'type': 'TOOL_CALL_ARGS', 'toolCallId': tool_call_id, 'delta': json.dumps(tool_input, ensure_ascii=False)}, ensure_ascii=False)}\n\n"

                            # Send TOOL_CALL_END
                            yield f"data: {json.dumps({'type': 'TOOL_CALL_END', 'toolCallId': tool_call_id}, ensure_ascii=False)}\n\n"
                        except json.JSONDecodeError:
                            pass
                    continue
                elif '__REPORT_CHART__' in chunk:
                    match = re.search(r'__REPORT_CHART__(.+?)__', chunk, re.DOTALL)
                    if match:
                        try:
                            chart_event = json.loads(match.group(1))
                            chart = chart_event.get('chart') or {}
                            contract = chart_event.get(
                                'contract', 'industry-report-chart/v1'
                            )
                            yield CustomEvent.industry_report_chart(
                                message_id=message_id,
                                contract=contract,
                                chart=chart,
                            ).to_sse()
                            full_content += (
                                "\n\n```industry-chart\n"
                                + json.dumps(
                                    chart,
                                    ensure_ascii=False,
                                    separators=(',', ':'),
                                )
                                + "\n```\n\n"
                            )
                        except (json.JSONDecodeError, TypeError):
                            pass
                    continue
                elif '__REASONING_CONTENT__' in chunk:
                    match = re.search(r'__REASONING_CONTENT__(.+?)__', chunk, re.DOTALL)
                    if match:
                        try:
                            reasoning_event = json.loads(match.group(1))
                            yield AgUiEvent.reasoning_message_content(
                                message_id=reasoning_event.get('messageId', message_id),
                                delta=reasoning_event.get('delta', '')
                            ).to_sse()
                        except json.JSONDecodeError:
                            pass
                    continue
                elif '__REASONING_START__' in chunk:
                    match = re.search(r'__REASONING_START__(.+?)__', chunk, re.DOTALL)
                    if match:
                        try:
                            reasoning_event = json.loads(match.group(1))
                            yield AgUiEvent.reasoning_message_start(
                                message_id=reasoning_event.get('messageId', message_id)
                            ).to_sse()
                        except json.JSONDecodeError:
                            pass
                    continue
                elif '__REASONING_END__' in chunk:
                    match = re.search(r'__REASONING_END__(.+?)__', chunk, re.DOTALL)
                    if match:
                        try:
                            reasoning_event = json.loads(match.group(1))
                            yield AgUiEvent.reasoning_message_end(
                                message_id=reasoning_event.get('messageId', message_id)
                            ).to_sse()
                        except json.JSONDecodeError:
                            pass
                    continue
                elif '__TOOL_RESULT__' in chunk:
                    # Extract tool result event
                    match = re.search(r'__TOOL_RESULT__(.+?)__', chunk, re.DOTALL)
                    if match:
                        try:
                            result_event = json.loads(match.group(1))
                            tool_call_id = result_event.get('id', '')
                            output = result_event.get('output', [])

                            # Extract text content from output
                            result_text = ""
                            if isinstance(output, list):
                                for item in output:
                                    if isinstance(item, dict) and item.get('type') == 'text':
                                        result_text = item.get('text', '')
                                        break
                            elif isinstance(output, str):
                                result_text = output
                            result_text = _replace_special_quotes(result_text)
                            # Send TOOL_CALL_RESULT
                            yield f"data: {json.dumps({'type': 'TOOL_CALL_RESULT', 'messageId': message_id, 'toolCallId': tool_call_id, 'content': result_text, 'role': 'tool'}, ensure_ascii=False)}\n\n"
                        except json.JSONDecodeError:
                            pass
                    continue

                elif '__CUSTOM__' in chunk:
                    # Handle CUSTOM events (like stock selection results)
                    match = re.search(r'__CUSTOM__(.+?)__', chunk, re.DOTALL)
                    if match:
                        try:
                            custom_event = json.loads(match.group(1))
                            # Forward CUSTOM event directly
                            yield f"data: {json.dumps({'type': 'CUSTOM', 'name': custom_event.get('name'), 'value': custom_event.get('value')}, ensure_ascii=False)}\n\n"
                        except json.JSONDecodeError as e:
                            pass
                    else:
                        pass
                    continue

                # Parse graph markers from chunk
                cleaned_chunk, graphs = graph_buffer.append(chunk)
                cleaned_chunk = _replace_special_quotes(cleaned_chunk)
                # Send CUSTOM events for detected graphs
                for graph in graphs:
                    graph_event = CustomEvent.custom_graph(
                        message_id=message_id,
                        graph_id=graph.pid,
                        graph_title=graph.title,
                        graph_type=graph.type,
                        parameters=graph.parameters
                    )
                    yield graph_event.to_sse()

                # Send cleaned text as TEXT_MESSAGE_CONTENT
                if cleaned_chunk:
                    full_content += cleaned_chunk
                    # sse_event = AgUiEvent.text_message_content(message_id, cleaned_chunk).to_sse()
                    # logger.info(f"[SSE][session={session_id}] {sse_event}")
                    yield AgUiEvent.text_message_content(message_id, cleaned_chunk).to_sse()

            # Flush any remaining buffer content
            final_text, final_graphs = graph_buffer.flush()
            final_text = _replace_special_quotes(final_text)
            if final_text:
                full_content += final_text
                # sse_event = AgUiEvent.text_message_content(message_id, cleaned_chunk).to_sse()
                # logger.info(f"[SSE][session={session_id}] {sse_event}")
                yield AgUiEvent.text_message_content(message_id, final_text).to_sse()

            # Send any remaining graphs from flush
            for graph in final_graphs:
                graph_event = CustomEvent.custom_graph(
                    message_id=message_id,
                    graph_id=graph.pid,
                    graph_title=graph.title,
                    graph_type=graph.type,
                    parameters=graph.parameters
                )
                yield graph_event.to_sse()

            # Send TEXT_MESSAGE_END
            yield f"data: {json.dumps({'type': 'TEXT_MESSAGE_END', 'messageId': message_id}, ensure_ascii=False)}\n\n"

            # Filter sensitive words in the output content need to OPT.
            # full_content = await risk_service.process_output(
            #     content=full_content,
            #     user_id=current_user.id,
            #     context={"session_id": session_id}
            # )

            # Update AI message with full content
            if full_content:
                logger.info(
                    f"AI reply | session_id={session_id} message_id={ai_message.id} "
                    f"user_id={current_user.id} length={len(full_content)} "
                    f"content={full_content}"
                )
                async with failover_manager.session_maker() as fresh_db:
                    await ChatService.update_message_content(fresh_db, ai_message.id, full_content)

            # Send RUN_FINISHED event
            yield f"data: {json.dumps({'type': 'RUN_FINISHED', 'runId': run_id, 'threadId': session_id, 'result': {'messageId': message_id, 'content': full_content}}, ensure_ascii=False)}\n\n"

            # 日志回流（fire-and-forget，不阻塞响应；失败仅记录 warning）
            try:
                from src.observability.log_backflow_service import report_log_backflow
                asyncio.create_task(report_log_backflow(
                    message_id=message_id,
                    employee_no=current_user.username,
                    task_request_body=message_data.model_dump_json(),
                    task_response_body=full_content,
                    start_time=task_start_time,
                    end_time=datetime.now(),
                ))
            except Exception as e:
                logger.warning(f"日志回流调度失败: {e}")

        except Exception as e:
            import traceback
            error_msg = f"Error: {str(e)}"
            print(f"Stream error: {error_msg}")
            print(traceback.format_exc())

            # Update message with error info
            # Update message with error info（使用短连接）
            if full_content:
                try:
                    async with failover_manager.session_maker() as fresh_db:
                        await ChatService.update_message_content(fresh_db, ai_message.id, full_content)
                except Exception:
                    print(f"full_content ChatService.update_message_content: {e}")
                    pass

            # Send RUN_ERROR event
            yield f"data: {json.dumps({'type': 'RUN_ERROR', 'message': error_msg, 'code': 'STREAM_ERROR'}, ensure_ascii=False)}\n\n"


    async def generate_stream_java():
        """Generate streaming response from Java backend (AgentScope-Java).

        This function makes an HTTP request to the remote Java service and streams
        the response directly without processing AG-UI Protocol.
        """
        full_content = ""
        stream_db = None
        stream_db_gen = None
        message_id = ai_message.id
        run_id = f"run_{session_id}_{message_id}"

        # Get Java service URL and token from settings
        java_service_url = settings.AGENTSCOPE_JAVA_URL
        java_service_token = settings.AGENTSCOPE_JAVA_TOKEN

        try:
            # Create a new database session for streaming operations
            from src.dao.database import get_db
            stream_db_gen = get_db()
            stream_db = await stream_db_gen.__anext__()

            # Make HTTP request to Java service
            async with httpx.AsyncClient(timeout=3000.0) as client:
                request_url = f"{java_service_url}/api/one-agent/sessions/{session_id}/messages"

                # 处理多模态消息：提取文本和 fileIds
                content_for_java = message_data.content
                fileids_for_java = message_data.fileids  # 前端可能传的 fileids

                # [DEBUG] Print initial message data
                print(f"[DEBUG] type(message_data.content): {type(message_data.content)}")
                print(f"[DEBUG] message_data.content: {message_data.content}")
                print(f"[DEBUG] message_data.fileids: {message_data.fileids}")

                if isinstance(message_data.content, list):
                    text_parts = []
                    file_urls = []  # 保留完整 URL 路径（含类型前缀）

                    # [DEBUG] Print each item in content list
                    for idx, item in enumerate(message_data.content):
                        print(f"[DEBUG] content[{idx}]: {item}")

                    for item in message_data.content:
                        if isinstance(item, dict):
                            if item.get("type") == "text":
                                text_parts.append(item.get("text", ""))
                            elif item.get("type") == "image_url":
                                image_url = item.get("image_url", {})
                                if isinstance(image_url, dict):
                                    url = image_url.get("url", "")
                                else:
                                    url = str(image_url)
                                if url:
                                    file_urls.append(url)  # 保留完整 URL，如 /api/image/view/uuid
                            elif item.get("type") in ("video_url", "video"):
                                video_url_data = item.get("video_url", item.get("video", {}))
                                if isinstance(video_url_data, dict):
                                    url = video_url_data.get("url", "")
                                else:
                                    url = str(video_url_data)
                                if url:
                                    file_urls.append(url)  # 保留完整 URL，如 /api/video/view/uuid
                            elif item.get("type") in ("audio_url", "audio"):
                                audio_url_data = item.get("audio_url", item.get("audio", {}))
                                if isinstance(audio_url_data, dict):
                                    url = audio_url_data.get("url", "")
                                else:
                                    url = str(audio_url_data)
                                if url:
                                    file_urls.append(url)

                    # 文本内容：合并所有文本部分
                    content_for_java = " ".join(text_parts) if text_parts else json.dumps(message_data.content,
                                                                                          ensure_ascii=False)

                    # fileids：用 @ 分隔完整 URL（Java 端用 @ 分割）
                    if file_urls:
                        fileids_for_java = "@".join(file_urls)

                    # [DEBUG] Print file_urls and fileids_for_java
                    print(f"[DEBUG] file_urls list: {file_urls}")
                    print(f"[DEBUG] fileids_for_java: {fileids_for_java}")

                request_data = {
                    "content": content_for_java,
                }

                # 如果有 fileids，添加到请求中
                if fileids_for_java:
                    request_data["fileids"] = fileids_for_java

                # [DEBUG] Print complete request_data being sent to Java
                print(f"[DEBUG] Complete request_data to Java: {request_data}")

                # Prepare headers with Bearer token
                headers = {"Content-Type": "application/json"}
                if java_service_token:
                    headers["Authorization"] = f"Bearer {java_service_token}"
                print(request_url)
                async with client.stream(
                        "POST",
                        request_url,
                        json=request_data,
                        headers=headers
                ) as response:
                    if response.status_code != 200:
                        error_msg = f"Java service error: {response.status_code}"
                        yield f"data: {json.dumps({'type': 'RUN_ERROR', 'message': error_msg, 'code': 'JAVA_SERVICE_ERROR'}, ensure_ascii=False)}\n\n"
                        return

                    # Stream the response directly and extract content from RUN_FINISHED
                    found_run_finished = False
                    async for chunk in response.aiter_text():
                        if len(chunk) > 5:
                            print(chunk)
                            yield f"{chunk}\n\n"
                            # Extract content from RUN_FINISHED event
                            if 'RUN_FINISHED' in chunk and not found_run_finished:
                                try:
                                    # Find all data: lines
                                    try:
                                        event = json.loads(chunk.replace('data: ', ''))
                                        if event.get('type') == 'RUN_FINISHED' and 'result' in event:
                                            result_content = event['result'].get('content', '')
                                            full_content = result_content  # Use content even if empty
                                            found_run_finished = True
                                            break
                                    except (json.JSONDecodeError, KeyError):
                                        print(f"Error parsing JSON: {chunk}")
                                        pass
                                except Exception:
                                    pass

            # Update AI message with full content
            if full_content:
                # ========== Risk Control: Output Filtering ==========
                full_content = await risk_service.process_output(
                    content=full_content,
                    user_id=current_user.id,
                    context={"session_id": session_id}
                )
                # ========== End Risk Control Output Filtering ==========
                logger.info(
                    f"AI reply (java) | session_id={session_id} message_id={ai_message.id} "
                    f"user_id={current_user.id} length={len(full_content)} "
                    f"content={full_content}"
                )
                await ChatService.update_message_content(stream_db, ai_message.id, full_content)

        except httpx.RequestError as e:
            import traceback
            error_msg = f"Failed to connect to Java service: {str(e)}"
            print(f"Java service connection error: {error_msg}")
            print(traceback.format_exc())

            # Send RUN_ERROR event
            yield f"data: {json.dumps({'type': 'RUN_ERROR', 'message': error_msg, 'code': 'CONNECTION_ERROR'}, ensure_ascii=False)}\n\n"

        except Exception as e:
            import traceback
            error_msg = f"Error: {str(e)}"
            print(f"Stream error: {error_msg}")
            print(traceback.format_exc())

            # Update message with error info
            if stream_db and full_content:
                try:
                    await ChatService.update_message_content(stream_db, ai_message.id, full_content)
                except Exception:
                    pass

            # Send RUN_ERROR event
            yield f"data: {json.dumps({'type': 'RUN_ERROR', 'message': error_msg, 'code': 'STREAM_ERROR'}, ensure_ascii=False)}\n\n"

        finally:
            # Close the streaming database session
            if stream_db_gen:
                try:
                    await stream_db_gen.aclose()
                except Exception as e:
                    print(f"Error closing stream db: {e}")

    # Choose streaming function based on backend type
    print(f"[DEBUG] Choosing stream generator, backend={backend}")
    if backend == "agentscope-java":
        print(f"[DEBUG] Using generate_stream_java, AGENTSCOPE_JAVA_URL={settings.AGENTSCOPE_JAVA_URL}")
        stream_generator = generate_stream_java
    else:
        print(f"[DEBUG] Using generate_stream (Python)")
        stream_generator = generate_stream

    return StreamingResponse(
        stream_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
    )


@router.get("/{session_id}/memory-stats")
async def get_memory_stats(
        session_id: str,
        current_user: UserResponse = Depends(get_current_user),
        db: AsyncSession = Depends(get_db)
):
    """获取用户的记忆统计信息。"""
    await verify_message_access(session_id, current_user, db)

    # Get memory service
    memory_service = await get_memory_service()

    # Get memory stats
    stats = await memory_service.get_memory_stats(current_user.id, session_id)

    return {
        "user_id": current_user.id,
        "session_id": session_id,
        "memory_stats": stats
    }


@router.post("/{session_id}/archive")
async def archive_session(
        session_id: str,
        current_user: UserResponse = Depends(get_current_user),
        db: AsyncSession = Depends(get_db)
):
    """归档当前会话到长期记忆。"""
    await verify_message_access(session_id, current_user, db)

    # Get memory service
    memory_service = await get_memory_service()

    # Archive session
    await memory_service.archive_user_session(current_user.id, session_id)

    return {
        "status": "success",
        "message": f"Session {session_id} archived to long-term memory"
    }
