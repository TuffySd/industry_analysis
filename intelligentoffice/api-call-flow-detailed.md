# POST /{session_id}/messages 接口调用流程详解

## 目录
1. [请求入口](#1-请求入口)
2. [权限校验与风险控制](#2-权限校验与风险控制)
3. [消息存储](#3-消息存储)
4. [流式响应生成器](#4-流式响应生成器)
5. [AI 响应流式获取](#5-ai-响应流式获取)
6. [OneAgent 主链路](#6-oneagent-主链路)
7. [意图引擎处理](#7-意图引擎处理)
8. [Skill 映射](#8-skill-映射)
9. [Agent 构建与工具加载](#9-agent-构建与工具加载)
10. [Agent 执行流式输出](#10-agent-执行流式输出)
11. [事件解析与 SSE 转换](#11-事件解析与-sse-转换)
12. [记忆同步](#12-记忆同步)
13. [完整时序图](#13-完整时序图)

---

## 1. 请求入口

### 1.1 路由定义
```python
# gateway/routes/messages.py:51
@router.post("/{session_id}/messages")
async def create_message(
    session_id: str,
    message_data: MessageCreate,
    current_user: UserResponse = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
```

### 1.2 请求参数
```python
class MessageCreate(BaseModel):
    content: str | list  # 用户消息内容
    backend: str = "agentscope-py"  # 后端类型：agentscope-py / agentscope-java
    fileids: list = []  # 附件文件ID列表
```

### 1.3 后端选择逻辑
```python
# 根据 message_data.backend 选择流式生成器
backend = message_data.backend or "agentscope-py"

if backend == "agentscope-java":
    stream_generator = generate_stream_java  # Java 后端
else:
    stream_generator = generate_stream  # Python 后端（默认）
```

---

## 2. 权限校验与风险控制

### 2.1 权限校验
```python
async def verify_message_access(session_id, current_user, db):
    """验证用户是否有权访问该会话"""
    session = await ChatService.get_session(db, session_id)
    
    if session.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to access this session"
        )
    return session
```

### 2.2 风险控制输入检查
```python
# 提取待检查的文本内容
content_to_check = ""
if isinstance(message_data.content, str):
    content_to_check = message_data.content
elif isinstance(message_data.content, list):
    for item in message_data.content:
        if item.get("type") == "text":
            content_to_check += item.get("text", "")

# 调用风险控制服务检查
risk_service = await get_risk_control_service()
await risk_service.check_input_or_raise(
    content=content_to_check,
    user_id=current_user.id,
    context={"session_id": session_id}
)
```

---

## 3. 消息存储

### 3.1 创建用户消息
```python
user_message = await ChatService.create_message(
    db,
    session_id,
    message_data.content,  # 文本或多模态内容
    "user"  # role
)
```

### 3.2 创建 AI 消息占位符
```python
ai_message = await ChatService.create_message(
    db,
    session_id,
    "",  # 初始为空，流式更新
    "assistant"  # role
)
# ai_message.id 用于后续流式更新
```

### 3.3 ChatService.create_message 实现
```python
@staticmethod
async def create_message(db, session_id, content, role):
    # 如果是列表，序列化为 JSON 字符串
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
```

---

## 4. 流式响应生成器

### 4.1 StreamingResponse 返回
```python
return StreamingResponse(
    stream_generator(),  # 生成器函数
    media_type="text/event-stream",
    headers={
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
)
```

### 4.2 generate_stream 初始化
```python
async def generate_stream():
    full_content = ""
    stream_db = None
    stream_db_gen = None
    message_id = ai_message.id
    run_id = f"run_{session_id}_{message_id}"
    graph_buffer = GraphBuffer()  # 图表解析缓冲区
    
    try:
        # 创建独立的数据库会话用于流式操作
        stream_db_gen = get_db()
        stream_db = await stream_db_gen.__anext__()
        
        # 发送 RUN_STARTED 事件
        yield f"data: {json.dumps({'type': 'RUN_STARTED', 'runId': run_id}, ensure_ascii=False)}\n\n"
        
        # 发送 TEXT_MESSAGE_START 事件
        yield f"data: {json.dumps({'type': 'TEXT_MESSAGE_START', 'messageId': message_id}, ensure_ascii=False)}\n\n"
```

---

## 5. AI 响应流式获取

### 5.1 调用 ChatService.get_ai_response_stream
```python
async for chunk in ChatService.get_ai_response_stream(
    stream_db, session_id, current_user.id
):
    # chunk 是来自 OneAgent.stream_reply 的原始输出
    # 可能包含文本、工具调用标记、图表标记等
```

### 5.2 ChatService.get_ai_response_stream 实现
```python
@staticmethod
async def get_ai_response_stream(db, session_id, user_id):
    # 1. 获取记忆管理器
    memory_service = await get_memory_service()
    memory_manager = await memory_service.get_memory_manager(user_id)
    
    # 2. 获取历史消息
    messages = await ChatService.list_messages(db, session_id)
    valid_messages = [m for m in messages if m.content and str(m.content).strip()]
    
    # 3. 获取最后一条用户消息
    user_messages = [m for m in valid_messages if m.role == "user"]
    if not user_messages:
        yield "Hello! How can I help you today!"
        return
    
    last_message = user_messages[-1]
    history_raw = [m for m in valid_messages if m.id != last_message.id]
    original_text = str(last_message.content)
    
    # 4. 创建 OneAgent 并委托流式输出
    one_agent = OneAgent.create(
        memory_manager=memory_manager,
        user_id=user_id,
        session_id=session_id,
    )
    
    # 5. 流式返回
    async for chunk in one_agent.stream_reply(
        text=original_text,
        history_raw=history_raw,
        session_id=session_id,
    ):
        yield chunk
```

---

## 6. OneAgent 主链路

### 6.1 OneAgent.create 工厂方法
```python
@classmethod
def create(cls, memory_manager=None, user_id=None, session_id=None):
    engine = get_intent_engine()  # 获取意图引擎单例
    return cls(
        intent_engine=engine,
        memory_manager=memory_manager,
        user_id=user_id,
        session_id=session_id,
    )
```

### 6.2 stream_reply 核心流程
```python
async def stream_reply(self, text, history_raw, session_id):
    """
    主链路流程：
    1. 意图引擎前置处理（记忆、改写、意图识别、Skill 映射）
    2. 根据识别的 Skill 构建 Agent（加载对应 MCP 工具和 Agent Skill）
    3. 流式输出回复
    """
    tool_service = await get_tool_service()
    
    # ===== Step 1: 意图引擎前置处理 =====
    intent_result = self.process(text, ...)
    
    # ===== Step 2: 构建 Agent =====
    toolkit = Toolkit()
    
    # 2.1 注册本地工具
    register_local_tools(toolkit)
    
    # 2.2 注册 Agent Skills
    for skill_name in all_skills:
        toolkit.register_agent_skill(skill_dir)
    
    # 2.3 加载 Skill 依赖的 MCP 工具
    for mcp_name in skill_config.mcp_tools:
        client = tool_service.clients[mcp_name]
        await toolkit.register_mcp_client(client)
    
    # ===== Step 3: 创建 ReActAgent =====
    react_agent = AgentFactory.create_chat_agent(...)
    
    # ===== Step 4: 流式输出 =====
    async for msg_chunk, is_last in stream_printing_messages(...):
        # 解析并 yield 各类事件
        ...
    
    # ===== Step 5: 保存到记忆 =====
    await self.memory_manager.add_interaction(...)
```

---

## 7. 意图引擎处理

### 7.1 IntentEngine.process 完整流程
```python
def process(self, text, user_id, session_id, ...):
    result = IntentEngineResult(original_text=text)
    
    # ===== Stage 1: 问题改写 =====
    if self._any_rewrite_enabled():
        rewrite_result = self.rewriter.rewrite(
            text=text,
            user_id=user_id,
            session_id=session_id,
            ...
        )
        result.rewrite_result = rewrite_result
        result.rewritten_text = rewrite_result.final_text
        result.stages_executed.append("REWRITE")
    
    # ===== Stage 2: 构建用户上下文 =====
    user_context = UserContext(
        user_id=user_id,
        risk_level=user_profile.get("risk_tolerance"),
        session_id=session_id,
    )
    
    # ===== Stage 3: 意图识别 =====
    if settings.ENABLE_INTENT_CLASSIFICATION:
        classified = self.intent_classifier.classify(
            rewritten_text, user_context, entities=ner_entities
        )
        result.classified_result = classified
        
        intent_tree = self.intent_builder.build(
            nodes=classified.nodes,
            switch_signal=classified.switch_signal,
            user_ctx=user_context,
            prev_tree=prev_intent_tree,
        )
        result.intent_tree = intent_tree
        result.active_node = intent_tree.get_active_leaf()
        
        result.intent_type = classified.primary_intent_type
        result.is_fallback = classified.is_fallback
        result.stock_entities = ner_entities.get("stock", [])
    
    # ===== Stage 4: Skill 映射 =====
    if settings.ENABLE_STRATEGY_EXECUTION:
        skill_result = self.skill_mapper.map(
            intent_type=result.intent_type,
            stock_code=stock_code,
            stock_name=stock_name,
            stocks=stocks,
        )
        result.strategy_result = skill_result
        result.skill_names = skill_result.get("skills", [])
    
    return result
```

### 7.2 RewriterPipeline 改写管道
```python
class RewriterPipeline:
    def rewrite(self, text, user_id, session_id, ...):
        result = RewriteResult(original_text=text)
        current_text = text
        
        # Stage 1: 实体识别 (NER)
        if self.enable_ner:
            ner_result = self.ner.recognize(current_text, ner_context)
            entities_dict = {entity.type: [e.value for e in ner_result.entities]}
            result.entities = entities_dict
        
        # Stage 2: 语义纠正
        if self.enable_correction:
            corrected_text, corrections = self.corrector.correct(current_text)
            current_text = corrected_text
        
        # Stage 3: 术语标准化
        if self.enable_normalization:
            normalized_text, mappings = self.normalizer.normalize(current_text)
            current_text = normalized_text
        
        # Stage 4: 上下文增强
        if self.enable_enrichment:
            enriched_output = self.enricher.enrich(current_text, ...)
            current_text = enriched_output.final_query
        
        result.final_text = current_text
        return result
```

### 7.3 意图分类器
```python
class IntentClassifier:
    def classify(self, text, user_context, entities=None):
        # 调用 LLM 进行意图分类
        # 返回 ClassifiedIntentResult {
        #     primary_intent_type: str,  # 如 "DIAGNOSIS.VALUATION"
        #     nodes: List[IntentNode],
        #     is_fallback: bool,
        #     switch_signal: ...
        # }
```

### 7.4 意图树构建
```python
class IntentTreeBuilder:
    def build(self, nodes, switch_signal, user_ctx, prev_tree):
        # 根据分类结果构建意图树
        # 支持多轮对话状态保持
        return IntentTree(...)
```

---

## 8. Skill 映射

### 8.1 SkillMapper.map 流程
```python
class SkillMapper:
    def map(self, intent_type, stock_code, stock_name, stocks):
        # 1. 精确匹配或前缀回退查找映射条目
        entry = self._find_entry(intent_type)
        
        # 2. 获取 skill 列表
        skills = entry.get("skills", [])
        core_skills = entry.get("strategy_priority", {}).get("core", [])
        
        # 3. 确定主 skill
        primary_skill = core_skills[0] if core_skills else skills[0]
        
        # 4. 生成 execution_hint
        execution_hint = self._build_execution_hint(...)
        
        return {
            "skill": primary_skill,
            "skills": skills,
            "execution_hint": execution_hint,
            "intent_type": entry.get("intent_type"),
            "stock_code": stock_code,
            "stock_name": stock_name,
            ...
        }
```

### 8.2 前缀回退机制
```
意图类型查找顺序:
1. 精确匹配: "DIAGNOSIS.VALUATION.HISTORY"
2. 回退一级: "DIAGNOSIS.VALUATION"  
3. 回退二级: "DIAGNOSIS"
4. 回退三级: 无匹配 → 返回 None
```

### 8.3 execution_hint 生成示例
```python
def _build_execution_hint(...):
    return """
## 当前任务：估值分析 — 贵州茅台（SH600519）

请对贵州茅台（SH600519）进行分析。
**必须先调用工具获取真实数据，禁止凭训练知识直接回答。**

### 核心技能：估值分析（`valuation_analysis`）
分析维度：
- 估值水平（PE、PB、PS）
- 财务健康度
- 经营护城河
- 成长性

### 整合技能（在单维度分析完成后调用）
- **多技能综合诊断**（`multi_skill_summary`）：...

### 执行要求
1. 优先按照 `valuation_analysis` SKILL.md 中的分析框架逐步执行
2. 每个维度必须调用对应 MCP 工具获取数据后再分析
3. 各维度分析完成后，调用整合技能输出综合结论
4. 输出结构化的专业分析报告
"""
```

---

## 9. Agent 构建与工具加载

### 9.1 创建 Toolkit
```python
toolkit = Toolkit()  # AgentScope 的工具容器
```

### 9.2 注册本地工具
```python
from src.tools.local_tools.file_tools import register_local_tools
register_local_tools(toolkit)
```

### 9.3 注册 Agent Skills
```python
skills_base_dir = "backend/src/tools/skills"
registered_skills = []

for skill_name in all_skills:
    skill_dir = os.path.join(skills_base_dir, skill_name)
    if os.path.exists(skill_dir):
        toolkit.register_agent_skill(skill_dir)
        registered_skills.append(skill_name)
```

### 9.4 加载 Skill 依赖的 MCP 工具
```python
# 使用 ConfigLoader 获取 skill 配置
config_loader = ConfigLoader(tools_dir=tools_dir)
config_loader.load()

# 收集所有 skill 依赖的 MCP 工具（去重）
needed_mcp = set()
for skill_name in registered_skills:
    skill_config = config_loader.skill_configs.get(skill_name)
    if skill_config:
        needed_mcp.update(skill_config.mcp_tools)

# 注册每个 MCP 客户端到 Toolkit
for mcp_name in needed_mcp:
    client = tool_service.clients.get(mcp_name)
    if client:
        await toolkit.register_mcp_client(mcp_client=client, enable_funcs=None)
```

### 9.5 工具数量统计
```python
tool_schemas = toolkit.get_json_schemas()
print(f"Agent 可用工具总数: {len(tool_schemas)}")
```

### 9.6 AgentFactory.create_chat_agent
```python
class AgentFactory:
    @staticmethod
    def create_chat_agent(
        toolkit: Optional[Toolkit] = None,
        memory_manager: Optional[MemoryManager] = None,
        user_id: Optional[str] = None,
        execution_hint: Optional[str] = None,
    ) -> ReActAgent:
        # 构建 system prompt
        base_prompt = """你是专业机构级股票投研分析师..."""
        
        # 注入用户画像
        if memory_manager and memory_manager.user_profile:
            profile_context = memory_manager.user_profile.get_system_prompt_context()
            base_prompt += f"\n\n{profile_context}"
        
        # 注入执行指令
        if execution_hint:
            base_prompt += f"\n\n{execution_hint}"
        
        # 创建 ReActAgent
        agent = ReActAgent(
            name="chat_assistant",
            sys_prompt=base_prompt,
            model=OpenAIChatModel(
                model_name=settings.DASHSCOPE_MODEL,
                api_key="",
                stream=True,
                client_kwargs={
                    "base_url": settings.DASHSCOPE_BASE_URL,
                    "timeout": 60.0,
                    "default_headers": {
                        "Authorization": settings.DASHSCOPE_API_KEY
                    }
                },
            ),
            formatter=StringContentFormatter(),
            toolkit=toolkit or Toolkit(),
            memory=InMemoryMemory(),
        )
        
        return agent
```

---

## 10. Agent 执行流式输出

### 10.1 stream_printing_messages 调用
```python
user_msg = Msg(name="user", content=rewritten_text, role="user")

async for msg_chunk, is_last in stream_printing_messages(
    agents=[react_agent],
    coroutine_task=react_agent(user_msg),
):
    # msg_chunk 是 AgentScope 的消息对象
    # 包含 content 字段，可能是字符串或列表
```

### 10.2 流式消息类型解析
```python
content = msg_chunk.content

if isinstance(content, str):
    # 纯文本增量
    delta = content[len(previous_text):]
    yield delta

elif isinstance(content, list):
    for block in content:
        block_dict = block if isinstance(block, dict) else block.__dict__
        block_type = block_dict.get("type")
        
        if block_type == "text":
            # 文本块
            text_content = block_dict.get("text", "")
            delta = text_content[len(previous_text):]
            yield delta
            
        elif block_type == "tool_use":
            # 工具调用开始
            tool_id = block_dict.get("id")
            tool_name = block_dict.get("name")
            tool_input = block_dict.get("input", {})
            
        elif block_type == "tool_result":
            # 工具执行结果
            result_id = block_dict.get("id")
            output = block_dict.get("output", "")
```

---

## 11. 事件解析与 SSE 转换

### 11.1 特殊标记解析
```python
# 在 generate_stream 中处理 OneAgent 输出
async for chunk in ChatService.get_ai_response_stream(...):
    
    # 处理 __TOOL_USE__ 标记
    if '__TOOL_USE__' in chunk:
        match = re.search(r'__TOOL_USE__(.+?)__', chunk, re.DOTALL)
        if match:
            tool_event = json.loads(match.group(1))
            yield f"data: {json.dumps({
                'type': 'TOOL_CALL_START',
                'toolCallId': tool_event['id'],
                'toolCallName': tool_event.get('displayName', tool_event['name']),
            })}\n\n"
    
    # 处理 __TOOL_RESULT__ 标记
    elif '__TOOL_RESULT__' in chunk:
        ...
    
    # 处理 __CUSTOM__ 标记（如图表事件）
    elif '__CUSTOM__' in chunk:
        ...
```

### 11.2 图表标记解析 (GraphBuffer)
```python
# GraphBuffer 解析 [!graph: {...}] 标记
graph_buffer = GraphBuffer()

cleaned_chunk, graphs = graph_buffer.append(chunk)

# 发送图表事件
for graph in graphs:
    graph_event = CustomEvent.custom_graph(
        message_id=message_id,
        graph_id=graph.pid,
        graph_title=graph.title,
        graph_type=graph.type,
        parameters=graph.parameters
    )
    yield graph_event.to_sse()
```

### 11.3 AG-UI 协议事件类型
| 事件类型 | 触发时机 | 数据结构 |
|---------|---------|---------|
| RUN_STARTED | Agent 开始执行 | `{type, runId, threadId}` |
| TEXT_MESSAGE_START | 文本消息开始 | `{type, messageId, role}` |
| TEXT_MESSAGE_CONTENT | 文本内容块 | `{type, messageId, delta}` |
| TEXT_MESSAGE_END | 文本消息结束 | `{type, messageId}` |
| TOOL_CALL_START | 工具调用开始 | `{type, toolCallId, toolCallName}` |
| TOOL_CALL_ARGS | 工具参数 | `{type, toolCallId, delta}` |
| TOOL_CALL_END | 工具调用结束 | `{type, toolCallId}` |
| TOOL_CALL_RESULT | 工具执行结果 | `{type, messageId, toolCallId, content}` |
| CUSTOM | 自定义事件 | `{type, name, value}` |
| RUN_FINISHED | Agent 执行完成 | `{type, runId, threadId, result}` |
| RUN_ERROR | 执行错误 | `{type, message, code}` |

### 11.4 状态去重
```python
sent_tool_events: set = set()    # 防止重复发送 TOOL_CALL_START
sent_tool_results: set = set()   # 防止重复发送 TOOL_CALL_RESULT

# 处理工具调用
if tool_id and tool_id not in sent_tool_events:
    yield f"__TOOL_USE__{...}__"
    sent_tool_events.add(tool_id)
```

---

## 12. 记忆同步

### 12.1 工具调用结果同步
```python
# 在 OneAgent.stream_reply 中
if self.memory_manager:
    await self.memory_manager.add_tool_result(
        tool_name=tool_name,
        tool_input=tool_input,
        tool_output=actual_output,
        importance=0.7
    )
```

### 12.2 完整交互同步
```python
# 完整交互保存到记忆
if full_assistant_response and self.memory_manager:
    await self.memory_manager.add_interaction(
        user_message=text,
        assistant_message=full_assistant_response,
        metadata={
            "session_id": session_id,
            "tool_calls": tool_calls,
            "rewritten_text": rewritten_text,
            "intent_type": intent_result.intent_type,
            "active_skill": active_skill,
        }
    )
```

### 12.3 MemoryManager.add_interaction 实现
```python
async def add_interaction(self, user_message, assistant_message, metadata):
    # Phase1-1: 立即更新短期记忆（同步）
    self.short_term_memory.add_from_dict("user", user_message, metadata)
    self.short_term_memory.add_from_dict("assistant", assistant_message, metadata)
    
    # Phase1-2: 异步处理长期记忆（不阻塞主流程）
    task = asyncio.create_task(
        self._async_process_long_term_memory(user_message, assistant_message, metadata)
    )
    self.pending_tasks.append(task)
```

---

## 13. 完整时序图

```
┌─────────────┐     ┌──────────────────┐     ┌─────────────────┐     ┌───────────────┐     ┌──────────────┐
│   Frontend  │     │ messages.py      │     │  ChatService    │     │  OneAgent     │     │  IntentEngine│
└──────┬──────┘     └────────┬─────────┘     └────────┬────────┘     └───────┬───────┘     └──────┬───────┘
       │                     │                        │                      │                    │
       │ POST /messages      │                        │                      │                    │
       │────────────────────→│                        │                      │                    │
       │                     │                        │                      │                    │
       │                     │ verify_message_access  │                      │                    │
       │                     │───────────────────────→│                      │                    │
       │                     │                        │                      │                    │
       │                     │ risk_service.check     │                      │                    │
       │                     │───────────────────────→│                      │                    │
       │                     │                        │                      │                    │
       │                     │ create_message(user)   │                      │                    │
       │                     │───────────────────────→│                      │                    │
       │                     │                        │                      │                    │
       │                     │ create_message(asst)   │                      │                    │
       │                     │───────────────────────→│                      │                    │
       │                     │                        │                      │                    │
       │                     │ get_ai_response_stream │                      │                    │
       │                     │───────────────────────→│                      │                    │
       │                     │                        │                      │                    │
       │                     │                        │ get_memory_manager   │                    │
       │                     │                        │─────────────────────→│                    │
       │                     │                        │                      │                    │
       │                     │                        │ list_messages        │                    │
       │                     │                        │─────────────────────→│                    │
       │                     │                        │                      │                    │
       │                     │                        │ OneAgent.create      │                    │
       │                     │                        │─────────────────────→│                    │
       │                     │                        │                      │                    │
       │                     │                        │                      │ process(text,...)  │
       │                     │                        │                      │───────────────────→│
       │                     │                        │                      │                    │
       │                     │                        │                      │         │           │
       │                     │                        │                      │         ▼           │
       │                     │                        │                      │   ┌─────────────┐  │
       │                     │                        │                      │   │ Rewriter    │  │
       │                     │                        │                      │   │ Pipeline    │  │
       │                     │                        │                      │   │ (NER/纠错/  │  │
       │                     │                        │                      │   │  术语/增强) │  │
       │                     │                        │                      │   └─────────────┘  │
       │                     │                        │                      │         │           │
       │                     │                        │                      │         ▼           │
       │                     │                        │                      │   ┌─────────────┐  │
       │                     │                        │                      │   │ Intent      │  │
       │                     │                        │                      │   │ Classifier  │  │
       │                     │                        │                      │   └─────────────┘  │
       │                     │                        │                      │         │           │
       │                     │                        │                      │         ▼           │
       │                     │                        │                      │   ┌─────────────┐  │
       │                     │                        │                      │   │ SkillMapper │  │
       │                     │                        │                      │   │  (map())    │  │
       │                     │                        │                      │   └─────────────┘  │
       │                     │                        │                      │                    │
       │                     │                        │                      │←intent_result─────│
       │                     │                        │                      │                    │
       │                     │                        │                      │ build Agent        │
       │                     │                        │                      │ (加载工具)         │
       │                     │                        │                      │                    │
       │                     │                        │                      │ stream_printing    │
       │                     │                        │                      │ _messages()        │
       │                     │                        │                      │         │           │
       │                     │                        │                      │         ▼           │
       │                     │                        │                      │   ┌─────────────┐  │
       │                     │                        │                      │   │ ReActAgent  │  │
       │                     │                        │                      │   │ (LLM 调用)  │  │
       │                     │                        │                      │   └─────────────┘  │
       │                     │                        │                      │         │           │
       │                     │                        │                      │         ▼           │
       │                     │                        │                      │   ┌─────────────┐  │
       │                     │                        │                      │   │ MCP Server  │  │
       │                     │                        │                      │   │ (工具执行)  │  │
       │                     │                        │                      │   └─────────────┘  │
       │                     │                        │                      │                    │
       │  SSE chunk          │←──────────────────────│←─────────────────────│←chunk──────────────│
       │←────────────────────│                        │                      │                    │
       │                     │                        │                      │                    │
       │  (继续流式传输...)   │                        │                      │                    │
       │←────────────────────│                        │                      │                    │
       │                     │                        │                      │                    │
       │                     │                        │ update_message       │                    │
       │                     │                        │ (ai_message)         │                    │
       │                     │                        │─────────────────────→│                    │
       │                     │                        │                      │                    │
       │  RUN_FINISHED       │←──────────────────────│←─────────────────────│                    │
       │←────────────────────│                        │                      │                    │
       │                     │                        │                      │                    │
       │                     │                        │ memory_manager       │                    │
       │                     │                        │ .add_interaction     │                    │
       │                     │                        │─────────────────────→│                    │
       │                     │                        │                      │                    │
```

---

## 附录：关键函数调用链

```
POST /{session_id}/messages
├── verify_message_access()
├── risk_service.check_input_or_raise()
├── ChatService.create_message() × 2 (user + assistant)
├── generate_stream() / generate_stream_java()
│   ├── get_db().__anext__()
│   ├── RUN_STARTED event
│   ├── TEXT_MESSAGE_START event
│   ├── ChatService.get_ai_response_stream()
│   │   ├── get_memory_service().get_memory_manager()
│   │   ├── ChatService.list_messages()
│   │   ├── OneAgent.create()
│   │   │   └── get_intent_engine()
│   │   └── OneAgent.stream_reply()
│   │       ├── IntentEngine.process()
│   │       │   ├── RewriterPipeline.rewrite()
│   │       │   │   ├── FinancialNER.recognize()
│   │       │   │   ├── SemanticCorrector.correct()
│   │       │   │   ├── TermNormalizer.normalize()
│   │       │   │   └── ContextEnricher.enrich()
│   │       │   ├── IntentClassifier.classify()
│   │       │   ├── IntentTreeBuilder.build()
│   │       │   └── SkillMapper.map()
│   │       │       └── _build_execution_hint()
│   │       │
│   │       ├── get_tool_service()
│   │       ├── register_local_tools()
│   │       ├── toolkit.register_agent_skill()
│   │       ├── ConfigLoader.load()
│   │       ├── toolkit.register_mcp_client() × N
│   │       ├── AgentFactory.create_chat_agent()
│   │       │   └── ReActAgent()
│   │       │
│   │       └── stream_printing_messages()
│   │           └── ReActAgent.__call__()
│   │               ├── model.invoke()
│   │               ├── MCP tool calls
│   │               └── yield msg_chunk
│   │
│   ├── 解析 chunk 中的特殊标记
│   │   ├── __TOOL_USE__ → TOOL_CALL_START/ARGS/END
│   │   ├── __TOOL_RESULT__ → TOOL_CALL_RESULT
│   │   ├── __CUSTOM__ → CUSTOM event
│   │   └── [!graph:...] → GRAPH event
│   │
│   ├── GraphBuffer.append() / flush()
│   ├── AgUiEvent.text_message_content()
│   ├── TEXT_MESSAGE_END event
│   │
│   ├── ChatService.update_message_content()
│   ├── RUN_FINISHED event
│   │
│   └── memory_manager.add_interaction()
│       ├── short_term_memory.add_from_dict()
│       └── _async_process_long_term_memory()
```