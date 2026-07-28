# POST /{session_id}/messages 接口深度分析

## 目录
1. [接口概述](#1-接口概述)
2. [请求处理流程](#2-请求处理流程)
3. [工具统一注册体系](#3-工具统一注册体系)
4. [工具管理机制](#4-工具管理机制)
5. [工具使用流程](#5-工具使用流程)
6. [状态同步机制](#6-状态同步机制)
7. [关键设计模式](#7-关键设计模式)
8. [数据流总结](#8-数据流总结)

---

## 1. 接口概述

**路由**: `POST /{session_id}/messages`

**核心功能**:
- 接收用户消息并创建对话
- 流式返回 AI 响应
- 支持 AG-UI 协议的事件推送
- 支持多后端（Python AgentScope / Java AgentScope）

**请求参数**:
```python
class MessageCreate:
    content: str | list  # 文本或多模态内容
    backend: str = "agentscope-py"  # 后端类型
    fileids: list = []  # 文件ID列表
```

**响应**: `StreamingResponse` (text/event-stream)

---

## 2. 请求处理流程

```
┌─────────────────────────────────────────────────────────────────────┐
│                        请求处理流程                                   │
└─────────────────────────────────────────────────────────────────────┘

  HTTP Request
       │
       ▼
┌──────────────────┐
│ verify_message_access │  ←── 权限校验 (session_id + user_id)
└──────────────────┘
       │
       ▼
┌──────────────────┐
│  Risk Control    │  ←── 输入内容安全检查
│  check_input     │
└──────────────────┘
       │
       ▼
┌──────────────────┐
│ ChatService      │
│ create_message   │  ←── 保存用户消息
│ (user)           │
└──────────────────┘
       │
       ▼
┌──────────────────┐
│ ChatService      │
│ create_message   │  ←── 创建 AI 消息占位符
│ (assistant)      │
└──────────────────┘
       │
       ▼
┌─────────────────────────────────────────────────────────────────────┐
│                    generate_stream() 生成器                          │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐               │
│  │ RUN_STARTED  │→│TEXT_MESSAGE_ │→│ 流式内容块   │→ ... → RUN_FINISHED│
│  └──────────────┘  │ START        │  └──────────────┘               │
│                    └──────────────┘                                 │
└─────────────────────────────────────────────────────────────────────┘
       │
       ▼
┌──────────────────────────────┐
│ ChatService.update_message   │  ←── 更新 AI 消息完整内容
│ _content                     │
└──────────────────────────────┘
```

---

## 3. 工具统一注册体系

### 3.1 注册架构图

```
┌─────────────────────────────────────────────────────────────────────────┐
│                           工具注册体系                                   │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                         │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │                     ToolService (全局单例)                        │   │
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────────┐  │   │
│  │  │ MCP Clients │  │Local Tools  │  │ Agent Skills Registry   │  │   │
│  │  │ Registry    │  │ Registry    │  │                         │  │   │
│  │  │             │  │             │  │ _registered_skills: Set │  │   │
│  │  │ clients:    │  │_local_tools │  │ _agent_registry: Dict   │  │   │
│  │  │ Dict[str,   │  │_registry:   │  │                         │  │   │
│  │  │ HttpStatel- │  │ Dict[str,   │  │                         │  │   │
│  │  │ essClient]  │  │ Dict]       │  │                         │  │   │
│  │  └──────┬──────┘  └──────┬──────┘  └───────────┬─────────────┘  │   │
│  │         │                │                     │                 │   │
│  │         └────────────────┼─────────────────────┘                 │   │
│  │                          ▼                                       │   │
│  │                 ┌────────────────┐                               │   │
│  │                 │  global Toolkit │ ←── AgentScope Toolkit      │   │
│  │                 │  (统一工具集)    │                              │   │
│  │                 └────────┬───────┘                               │   │
│  └──────────────────────────┼───────────────────────────────────────┘   │
│                             │                                          │
│         ┌───────────────────┼───────────────────┐                     │
│         ▼                   ▼                   ▼                      │
│  ┌─────────────┐    ┌─────────────┐    ┌─────────────┐               │
│  │ MCP Tools   │    │Local Tools  │    │Agent Skills │               │
│  │ (远程服务)   │    │ (本地函数)   │    │ (SKILL.md)  │               │
│  │             │    │             │    │             │               │
│  │ HttpStatel- │    │ register_   │    │ register_   │               │
│  │ essClient   │    │ tool_       │    │ agent_skill │               │
│  │             │    │ function    │    │             │               │
│  └─────────────┘    └─────────────┘    └─────────────┘               │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘
```

### 3.2 三类工具注册方式

#### 3.2.1 MCP 工具注册 (远程工具)

**配置文件位置**: `backend/src/tools/mcp_configs/*.json`

**示例配置** (web_search.json):
```json
{
  "mcpServers": {
    "WebSearch": {
      "type": "streamableHttp",
      "baseUrl": "https://dashscope.aliyuncs.com/...",
      "headers": {
        "Authorization": "Bearer ${DASHSCOPE_API_KEY}"
      }
    }
  }
}
```

**注册流程**:
```python
# 1. ToolService 启动时批量注册
await tool_service.register_mcp_from_configs()

# 2. 核心注册方法
async def register_mcp_client(self, server_name: str, server_config: dict):
    # 创建 HttpStatelessClient
    client = HttpStatelessClient(
        name=server_name,
        transport="streamable_http",  # 或 "sse"
        url=mcp_url,
        headers=headers,
    )
    
    # 存储到 clients 字典
    self.clients[server_name] = client
    
    # 注册到全局 Toolkit
    await self.toolkit.register_mcp_client(mcp_client=client)
```

**关键特性**:
- 支持 OAuth2 动态 Token 自动刷新
- 支持静态 API Key 认证
- 支持 SSE / StreamableHTTP 两种传输协议
- 线程安全的客户端管理 (`_client_lock`)

#### 3.2.2 本地 Python 工具注册

**工具目录**: `backend/src/tools/local_tools/`

**自动发现机制**:
```python
def discover_local_tools(self):
    # 1. 扫描 local_tools/*.py 文件
    # 2. 查找 TOOL_METADATA 字典
    # 3. 查找返回 ToolResponse 的函数
    # 4. 注册到 _local_tools_registry
```

**注册方法**:
```python
def register_local_tools_to_toolkit(self, toolkit, tool_names):
    for tool_name in tool_names:
        tool_info = self._local_tools_registry[tool_name]
        toolkit.register_tool_function(
            tool_func=tool_info['func'],
            func_name=tool_name,
            func_description=tool_info['description'],
        )
```

#### 3.2.3 Agent Skill 注册

**Skill 目录**: `backend/src/tools/skills/{skill_name}/`

**必需文件**: `SKILL.md` (包含 YAML frontmatter)

**SKILL.md 示例**:
```markdown
---
name: valuation_analysis
description: 股票估值分析技能...
trigger_keywords:
  - 估值
  - 基本面
  - 财务分析
---

# 估值分析技能

这里是技能的完整提示词内容...
```

**注册流程**:
```python
def register_agent_skills(self, skill_dirs: list[str]):
    for skill_dir in skill_dirs:
        # 1. 读取 SKILL.md frontmatter
        # 2. 检查是否已注册
        # 3. 调用 toolkit.register_agent_skill(skill_dir)
        # 4. 添加到 _registered_skills set
```

### 3.3 SkillBox 懒加载机制

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         SkillBox 懒加载机制                              │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                         │
│  启动阶段 (只加载元数据):                                                │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │ SkillBox._metadata: Dict[str, SkillMetadata]                    │   │
│  │                                                                   │   │
│  │ "valuation_analysis" → SkillMetadata(name, description, mcp_tools)│   │
│  │ "stock_selection"    → SkillMetadata(...)                        │   │
│  └─────────────────────────────────────────────────────────────────┘   │
│                              │                                          │
│                              ▼                                          │
│  运行阶段 (按需加载 Toolkit):                                            │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │ IntentEngine 识别到 skill: "valuation_analysis"                 │   │
│  │                                                                   │   │
│  │ SkillBox.get_skill_toolkit(skill_name, clients)                  │   │
│  │   ├── 检查缓存 _loaded_toolkits                                  │   │
│  │   ├── 获取 SkillMetadata.mcp_tools                               │   │
│  │   ├── 创建新 Toolkit                                             │   │
│  │   ├── 注册所需的 MCP 客户端                                       │   │
│  │   ├── 缓存 Toolkit                                               │   │
│  │   └── 返回 Toolkit                                               │   │
│  └─────────────────────────────────────────────────────────────────┘   │
│                                                                         │
│  提示词加载 (按需读取完整内容):                                           │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │ SkillBox.get_skill_prompt(skill_name)                            │   │
│  │   ├── 检查缓存 _loaded_prompts                                   │   │
│  │   ├── 读取 SKILL.md 完整内容                                     │   │
│  │   ├── 缓存到 _loaded_prompts                                     │   │
│  │   └── 返回内容 (不含 frontmatter)                                │   │
│  └─────────────────────────────────────────────────────────────────┘   │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 4. 工具管理机制

### 4.1 核心管理类

```
┌─────────────────────────────────────────────────────────────────────────┐
│                            工具管理类关系                                 │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                         │
│  ┌─────────────────┐         ┌─────────────────┐                       │
│  │  ConfigLoader   │         │   ToolService   │                       │
│  ├─────────────────┤         ├─────────────────┤                       │
│  │ skill_configs   │────────→│ skill_box       │                       │
│  │ agent_configs   │         │ (懒加载管理器)   │                       │
│  │                 │         │                 │                       │
│  │ load()          │         │ clients         │ ←── MCP 客户端       │
│  │ _load_skill_    │         │ toolkit         │ ←── 全局工具集       │
│  │   config()      │         │ _local_tools    │ ←── 本地工具         │
│  │ _load_agent_    │         │   _registry     │                      │
│  │   config()      │         │ _registered_    │                      │
│  └─────────────────┘         │   skills        │                      │
│         │                    │ _agent_registry │                      │
│         │                    └─────────────────┘                       │
│         │                           │                                  │
│         │                           ▼                                  │
│         │              ┌────────────────────────┐                     │
│         └─────────────→│      SkillBox         │                     │
│                        ├────────────────────────┤                     │
│                        │ _metadata: Dict       │ ←── Skill 元数据    │
│                        │ _loaded_toolkits: Dict│ ←── 缓存的 Toolkit  │
│                        │ _loaded_prompts: Dict │ ←── 缓存的提示词    │
│                        └────────────────────────┘                     │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘
```

### 4.2 配置驱动管理

**skill-config.yml**:
```yaml
agentscope:
  config:
    skills:
      - name: valuation_analysis
        skill_dir: valuation_analysis
        mcp_tools:
          - AllInternalMCP
      
      - name: stock_selection
        skill_dir: stock_selection
        mcp_tools: []  # 无 MCP 依赖
```

**ConfigLoader 解析**:
```python
class ConfigLoader:
    def load(self):
        self._load_skill_config()   # 解析 skill-config.yml
        self._load_agent_config()   # 解析 agent-config.yml
        self._validate()            # 验证引用完整性
```

### 4.3 工具服务初始化

```python
async def init_tool_service():
    tool_service = await get_tool_service()
    
    # 1. 注册所有 MCP 客户端
    await tool_service.register_mcp_from_configs()
    
    # 2. 发现本地工具
    tool_service.discover_local_tools()
    
    # 3. 构建 Agent 注册表
    config_loader = ConfigLoader(tools_dir=...)
    config_loader.load()
    await tool_service.build_agent_registry(config_loader)
```

---

## 5. 工具使用流程

### 5.1 完整调用链路

```
┌─────────────────────────────────────────────────────────────────────────┐
│                        工具使用完整流程                                   │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                         │
│  Step 1: 意图识别                                                        │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │ OneAgent.stream_reply()                                          │   │
│  │   │                                                              │   │
│  │   ▼                                                              │   │
│  │ IntentEngine.process()                                           │   │
│  │   ├── RewriterPipeline.rewrite()     → 语义改写/NER              │   │
│  │   ├── IntentClassifier.classify()    → 意图分类                  │   │
│  │   └── SkillMapper.map()              → Skill 映射                │   │
│  │                                                                 │   │
│  │ 返回: IntentEngineResult {                                     │   │
│  │   skill_names: ["valuation_analysis", "technical_analysis"],   │   │
│  │   strategy_result: {skill, skills, execution_hint, ...}        │   │
│  │ }                                                              │   │
│  └─────────────────────────────────────────────────────────────────┘   │
│                              │                                          │
│                              ▼                                          │
│  Step 2: 工具按需加载                                                    │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │ for skill_name in all_skills:                                    │   │
│  │   # 加载 Agent Skill                                             │   │
│  │   toolkit.register_agent_skill(skill_dir)                        │   │
│  │                                                                   │   │
│  │   # 加载 Skill 依赖的 MCP 工具                                    │   │
│  │   for mcp_name in skill_config.mcp_tools:                        │   │
│  │     client = tool_service.clients[mcp_name]                      │   │
│  │     await toolkit.register_mcp_client(client)                    │   │
│  └─────────────────────────────────────────────────────────────────┘   │
│                              │                                          │
│                              ▼                                          │
│  Step 3: 创建 Agent                                                     │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │ react_agent = AgentFactory.create_chat_agent(                    │   │
│  │   toolkit=toolkit,                                               │   │
│  │   memory_manager=memory_manager,                                  │   │
│  │   execution_hint=execution_hint,                                  │   │
│  │ )                                                                │   │
│  └─────────────────────────────────────────────────────────────────┘   │
│                              │                                          │
│                              ▼                                          │
│  Step 4: Agent 执行流式回复                                              │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │ async for msg_chunk, is_last in stream_printing_messages(        │   │
│  │   agents=[react_agent],                                          │   │
│  │   coroutine_task=react_agent(user_msg),                          │   │
│  │ ):                                                               │   │
│  │                                                                   │   │
│  │   if block_type == "text":                                       │   │
│  │     yield delta  # 文本增量                                       │   │
│  │                                                                   │   │
│  │   elif block_type == "tool_use":                                 │   │
│  │     # 工具调用事件                                                │   │
│  │     yield f"__TOOL_USE__{json.dumps(tool_event)}__"              │   │
│  │                                                                   │   │
│  │   elif block_type == "tool_result":                              │   │
│  │     # 工具结果事件                                                │   │
│  │     yield f"__TOOL_RESULT__{json.dumps(result_event)}__"         │   │
│  └─────────────────────────────────────────────────────────────────┘   │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘
```

### 5.2 OneAgent.stream_reply 核心实现

```python
async def stream_reply(self, text, history_raw, session_id):
    tool_service = await get_tool_service()
    
    # ===== Step 1: 意图引擎处理 =====
    intent_result = self.process(text, ...)
    all_skills = intent_result.strategy_result.get("skills", [])
    
    # ===== Step 2: 构建 Agent（根据 Skill 加载工具） =====
    toolkit = Toolkit()
    
    # 2.1 加载全局 MCP 工具
    global_toolkit = tool_service.get_toolkit()
    
    # 2.2 注册本地工具
    register_local_tools(toolkit)
    
    # 2.3 注册 Agent Skills
    for skill_name in all_skills:
        skill_dir = os.path.join(skills_base_dir, skill_name)
        toolkit.register_agent_skill(skill_dir)
    
    # 2.4 加载 Skill 依赖的 MCP 工具
    config_loader = ConfigLoader(...)
    for skill_name in registered_skills:
        skill_config = config_loader.skill_configs[skill_name]
        for mcp_name in skill_config.mcp_tools:
            client = tool_service.clients[mcp_name]
            await toolkit.register_mcp_client(client)
    
    # ===== Step 3: 创建 ReActAgent =====
    react_agent = AgentFactory.create_chat_agent(
        toolkit=toolkit,
        memory_manager=self.memory_manager,
    )
    
    # ===== Step 4: 流式输出 =====
    async for msg_chunk, is_last in stream_printing_messages(...):
        # 解析 chunk 类型并 yield 对应事件
        ...
```

### 5.3 工具名称映射

```python
# 工具名称中英文映射
_TOOL_NAME_MAPPING_FILE = "tools/tool_name_mapping.json"

def get_tool_display_name(tool_name: str) -> str:
    """获取工具的显示名称（中文名）"""
    mapping = _load_tool_name_mapping()
    return mapping.get(tool_name, tool_name)
```

---

## 6. 状态同步机制

### 6.1 多层状态追踪

```
┌─────────────────────────────────────────────────────────────────────────┐
│                          状态同步机制                                    │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                         │
│  Layer 1: 数据库持久化                                                    │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │ Message (user) ──────────────────→ Message (assistant)           │   │
│  │                                                                   │   │
│  │ session.messages[] ←── ChatService.list_messages()              │   │
│  └─────────────────────────────────────────────────────────────────┘   │
│                              │                                          │
│  Layer 2: 内存状态追踪                                                    │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │ MemoryManager                                                   │   │
│  │   ├── user_profile      ←── 用户画像                            │   │
│  │   ├── short_term_memory ←── 短期记忆                            │   │
│  │   └── tool_results      ←── 工具调用历史                        │   │
│  │                                                                 │   │
│  │ add_tool_result(tool_name, tool_input, tool_output, importance) │   │
│  └─────────────────────────────────────────────────────────────────┘   │
│                              │                                          │
│  Layer 3: 流式事件状态                                                    │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │ generate_stream() 中维护:                                        │   │
│  │                                                                   │   │
│  │ sent_tool_events: set    ←── 已发送的 TOOL_CALL_START 事件       │   │
│  │ sent_tool_results: set   ←── 已发送的 TOOL_CALL_RESULT 事件     │   │
│  │ tool_calls: List[Dict]   ←── 工具调用详情 {tool_id, name, ...}   │   │
│  └─────────────────────────────────────────────────────────────────┘   │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘
```

### 6.2 工具调用状态机

```
┌─────────────────────────────────────────────────────────────────────────┐
│                       工具调用状态机 (AG-UI Protocol)                     │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                         │
│  Agent Model                      SSE Stream                    Frontend │
│  ──────────                       ──────────                    ──────── │
│                                                                         │
│  tool_use ───────────────────────────→  TOOL_CALL_START ───────────→   │
│  {id, name, input}                    {toolCallId, toolCallName, ...}  │
│                                              │                          │
│  (模型思考中...)                               │                          │
│                                              ▼                          │
│                                         TOOL_CALL_ARGS ───────────→   │
│                                         {toolCallId, delta: {...}}     │
│                                              │                          │
│                                              ▼                          │
│                                         TOOL_CALL_END ──────────────   │
│                                                                         │
│  tool_result ←── MCP Server ─── TOOL_CALL_RESULT ←────────────────   │
│  {id, output}   (执行完成)       {messageId, toolCallId, content}       │
│                                              │                          │
│                                              ▼                          │
│                                         TEXT_MESSAGE_CONTENT           │
│                                              │                          │
│                                              ▼                          │
│                                         RUN_FINISHED                   │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘
```

### 6.3 状态去重机制

```python
# 在流式输出中，使用 Set 进行状态去重
sent_tool_events: set = set()    # 防止重复发送 TOOL_CALL_START
sent_tool_results: set = set()   # 防止重复发送 TOOL_CALL_RESULT

# 处理工具调用
if block_type == "tool_use":
    tool_id = block_dict.get("id")
    if tool_id and tool_id not in sent_tool_events:  # 去重检查
        yield f"__TOOL_USE__{...}__"
        sent_tool_events.add(tool_id)

# 处理工具结果
if block_type == "tool_result":
    result_id = block_dict.get("id")
    if result_id and result_id not in sent_tool_results:  # 去重检查
        yield f"__TOOL_RESULT__{...}__"
        sent_tool_results.add(result_id)
```

### 6.4 记忆与状态同步

```python
# 工具调用完成后，同步到记忆管理器
for tc in tool_calls:
    if tc["tool_id"] == result_id:
        tc["tool_output"] = output
        break

if self.memory_manager:
    await self.memory_manager.add_tool_result(
        tool_name=tool_name,
        tool_input=tool_input,
        tool_output=output,
        importance=0.7
    )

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

---

## 7. 关键设计模式

### 7.1 单例模式

```python
# ToolService 全局单例
_tool_service: Optional[ToolService] = None

async def get_tool_service() -> ToolService:
    global _tool_service
    if _tool_service is None:
        _tool_service = ToolService()
    return _tool_service

# IntentEngine 全局单例
_intent_engine: Optional[IntentEngine] = None

def get_intent_engine() -> IntentEngine:
    global _intent_engine
    if _intent_engine is None:
        _intent_engine = IntentEngine(...)
    return _intent_engine
```

### 7.2 工厂模式

```python
class AgentFactory:
    @staticmethod
    def create_chat_agent(
        toolkit: Optional[Toolkit] = None,
        memory_manager: Optional[MemoryManager] = None,
        ...
    ) -> ReActAgent:
        """工厂方法创建配置好的 ReActAgent"""
        agent = ReActAgent(
            name="chat_assistant",
            sys_prompt=base_prompt,
            model=OpenAIChatModel(...),
            formatter=StringContentFormatter(),
            toolkit=toolkit or Toolkit(),
            memory=InMemoryMemory(),
        )
        return agent
```

### 7.3 策略模式

```python
# 意图引擎支持多种策略
class IntentEngine:
    def process(self, text, ...):
        # Stage 1: 改写策略
        rewrite_result = self.rewriter.rewrite(...)
        
        # Stage 2: 分类策略
        classified = self.intent_classifier.classify(...)
        
        # Stage 3: Skill 映射策略
        skill_result = self.skill_mapper.map(...)
```

### 7.4 懒加载模式

```python
class SkillBox:
    def get_skill_toolkit(self, skill_name, mcp_clients):
        # 检查缓存
        if skill_name in self._loaded_toolkits:
            return self._loaded_toolkits[skill_name]
        
        # 按需加载
        toolkit = Toolkit()
        for mcp_name in metadata.mcp_tools:
            await toolkit.register_mcp_client(mcp_client)
        
        # 缓存结果
        self._loaded_toolkits[skill_name] = toolkit
        return toolkit
```

### 7.5 配置驱动模式

```python
# 通过 YAML 配置文件声明式定义工具与 Skill 的绑定关系
# skill-config.yml
skills:
  - name: valuation_analysis
    mcp_tools:
      - AllInternalMCP

# agent-config.yml
agents:
  - name: chat_assistant
    skills:
      - valuation_analysis
      - technical_analysis
    extra_mcp_tools:
      - WebSearch
```

---

## 8. 数据流总结

### 8.1 端到端数据流

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         端到端数据流                                     │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                         │
│  Frontend                                                               │
│     │                                                                   │
│     │  POST /sessions/{session_id}/messages                             │
│     │  Content: {content: "分析贵州茅台的估值"}                           │
│     ▼                                                                   │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │ messages.py: create_message()                                    │   │
│  │                                                                   │   │
│  │ 1. 权限校验 → verify_message_access()                            │   │
│  │ 2. 风险检查 → risk_service.check_input_or_raise()                │   │
│  │ 3. 消息存储 → ChatService.create_message(user/assistant)         │   │
│  │ 4. 流式响应 → generate_stream()                                   │   │
│  └─────────────────────────────────────────────────────────────────┘   │
│     │                                                                   │
│     │  SSE Stream                                                      │
│     │  data: {"type": "RUN_STARTED", ...}                             │
│     │  data: {"type": "TOOL_CALL_START", "toolCallName": "估值分析"}   │
│     │  data: {"type": "TOOL_CALL_END", ...}                           │
│     │  data: {"type": "TEXT_MESSAGE_CONTENT", "content": "..."}        │
│     │  data: {"type": "TOOL_CALL_RESULT", ...}                        │
│     │  data: {"type": "RUN_FINISHED", ...}                            │
│     ▼                                                                   │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │ chat_service.py: get_ai_response_stream()                        │   │
│  │                                                                   │   │
│  │ 1. 获取记忆管理器 → memory_service.get_memory_manager()          │   │
│  │ 2. 获取历史消息 → ChatService.list_messages()                    │   │
│  │ 3. 创建 OneAgent → OneAgent.create()                              │   │
│  │ 4. 流式响应 → one_agent.stream_reply()                            │   │
│  └─────────────────────────────────────────────────────────────────┘   │
│     │                                                                   │
│     ▼                                                                   │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │ one_agent.py: OneAgent.stream_reply()                            │   │
│  │                                                                   │   │
│  │ Step 1: 意图识别                                                 │   │
│  │   intent_result = self.process(text, ...)                        │   │
│  │   ├── 语义改写 (RewriterPipeline)                                │   │
│  │   ├── 意图分类 (IntentClassifier)                                │   │
│  │   └── Skill 映射 (SkillMapper)                                   │   │
│  │                                                                   │   │
│  │ Step 2: 工具按需加载                                             │   │
│  │   ├── SkillBox 懒加载 MCP 工具                                   │   │
│  │   └── toolkit.register_agent_skill()                             │   │
│  │                                                                   │   │
│  │ Step 3: 创建 Agent                                               │   │
│  │   react_agent = AgentFactory.create_chat_agent()                 │   │
│  │                                                                   │   │
│  │ Step 4: 流式执行                                                 │   │
│  │   async for msg_chunk in stream_printing_messages(...):          │   │
│  │     ├── text → yield delta                                       │   │
│  │     ├── tool_use → yield __TOOL_USE__                            │   │
│  │     └── tool_result → yield __TOOL_RESULT__                      │   │
│  │                                                                   │   │
│  │ Step 5: 记忆同步                                                 │   │
│  │   memory_manager.add_interaction(...)                            │   │
│  └─────────────────────────────────────────────────────────────────┘   │
│     │                                                                   │
│     ▼                                                                   │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │ intent_engine.py: IntentEngine.process()                         │   │
│  │                                                                   │   │
│  │ Stage 1: 问题改写                                                 │   │
│  │   rewritten_text = rewriter.rewrite(text, ...)                   │   │
│  │                                                                   │   │
│  │ Stage 2: 意图识别                                                 │   │
│  │   classified = intent_classifier.classify(rewritten_text, ...)   │   │
│  │   intent_tree = intent_builder.build(classified.nodes, ...)      │   │
│  │                                                                   │   │
│  │ Stage 3: Skill 映射                                              │   │
│  │   skill_result = skill_mapper.map(intent_type, stock_code, ...)  │   │
│  │   return IntentEngineResult(skill_names=[...], ...)              │   │
│  └─────────────────────────────────────────────────────────────────┘   │
│     │                                                                   │
│     ▼                                                                   │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │ tool_service.py: ToolService                                     │   │
│  │                                                                   │   │
│  │ clients: Dict[str, HttpStatelessClient]  ← MCP 客户端池          │   │
│  │ toolkit: Toolkit                         ← 全局工具集             │   │
│  │ skill_box: SkillBox                      ← Skill 懒加载管理       │   │
│  │                                                                   │   │
│  │ get_tool_service() → 返回全局单例                                 │   │
│  │ register_mcp_client() → 注册 MCP 工具                             │   │
│  │ get_skill_toolkit() → 按需获取 Skill 工具集                        │   │
│  └─────────────────────────────────────────────────────────────────┘   │
│     │                                                                   │
│     ▼                                                                   │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │ MCP Server (外部服务)                                             │   │
│  │   AllInternalMCP / WebSearch / ...                               │   │
│  │                                                                   │   │
│  │ ←── HTTP SSE / StreamableHTTP                                    │   │
│  │ ──→ 工具执行结果                                                  │   │
│  └─────────────────────────────────────────────────────────────────┘   │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘
```

### 8.2 状态存储位置

| 状态类型 | 存储位置 | 说明 |
|---------|---------|------|
| 会话消息 | PostgreSQL `messages` 表 | 持久化存储 |
| 用户画像 | MemoryManager.user_profile | 内存，持久化到 DB |
| 短期记忆 | MemoryManager.short_term_memory | 内存，按策略压缩 |
| 工具调用历史 | MemoryManager.tool_results | 内存，持久化到 DB |
| 当前技能列表 | OneAgent._prev_intent_tree | 内存，用于多轮对话 |
| 流式事件状态 | generate_stream() 局部变量 | 单次请求内 |
| MCP 客户端连接 | ToolService.clients | 进程内单例 |
| Skill 元数据 | SkillBox._metadata | 进程内单例 |

---

## 附录：关键文件索引

| 文件路径 | 职责 |
|---------|------|
| `gateway/routes/messages.py` | HTTP 路由、流式响应生成 |
| `executor/chat_service.py` | 消息服务、OneAgent 封装 |
| `intent/one_agent.py` | 意图处理、工具加载、Agent 执行 |
| `intent/intent_engine.py` | 意图识别引擎、Skill 映射 |
| `tools/service/tool_service.py` | 工具服务核心、MCP 客户端管理 |
| `tools/service/config_loader.py` | YAML 配置解析 |
| `tools/service/skill_box.py` | Skill 懒加载管理 |
| `tools/local_tools/*.py` | 本地 Python 工具 |
| `tools/skills/*/SKILL.md` | Agent Skill 定义 |
| `tools/mcp_configs/*.json` | MCP 服务器配置 |