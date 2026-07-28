from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from contextlib import asynccontextmanager
from src.app.config import settings
from src.gateway.routes import auth, sessions, messages
from src.gateway.routes import upload
from src.dao.database import init_db, failover_manager
from src.dao import redis_client
from src.tools.service.tool_service import get_tool_service
from src.tools.service.token_service import stop_all_token_managers, init_all_token_managers
from src.tools.service.config_loader import ConfigLoader
from src.rag import get_rag_service
import os


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    # Startup
    from src.app.logging_setup import init_logging
    init_logging()

    try:
        await init_db()
    except Exception as e:
        print(f"⚠️ Database initialization failed (skipping): {e}")

    # 🔁 启动数据库主备健康探测（未配置备库时静默跳过）
    try:
        await failover_manager.start_health_check()
    except Exception as e:
        print(f"⚠️ DB failover health check start failed: {e}")

    # 🔄 初始化 Redis 连接(可选,失败不阻塞启动)
    try:
        await redis_client.connect()
    except Exception as e:
        print(f"⚠️ Redis connect failed: {e}")

    # 🔑 初始化 Token 管理器（在 MCP 注册前）
    # print("🔑 Initializing OAuth2 token managers...")
    # await init_all_token_managers()

    # Initialize Tool service
    tool_service = await get_tool_service()

    # ── Step 1：注册所有 MCP 工具（应用启动时初始化）──────────────────────
    print("🔧 Registering MCP tools on startup...")
    registered_mcp_count = await tool_service.register_mcp_from_configs()
    print(f"✓ Registered {registered_mcp_count} MCP clients")

    # 注册 RAG 知识库检索工具
    print("📚 Registering RAG knowledge base tools on startup...")
    rag_service = await get_rag_service()
    registered_rag_count = await rag_service.register_rag_from_configs(
        toolkit=tool_service.get_toolkit()
    )
    print(f"✓ Registered {registered_rag_count} RAG knowledge base tools")

    # 注册实体识别工具（模型随应用启动加载）
    print("🔧 Loading entity recognition tool (models will be loaded)...")
    try:
        from src.tools.tools import EntityRecognitionTool
        entity_tool = EntityRecognitionTool.get_instance()
        # entity_tool.initialize()
        tool_service.register_entity_recognition_tool(entity_tool)
        print("✓ Entity recognition tool registered with models preloaded")
    except Exception as e:
        print(f"⚠️ Entity recognition tool registration failed (skipping): {e}")

    # ── Step 2：从配置文件加载 Skill / Agent 绑定关系 ─────────────────────
    # 获取 skills 目录的绝对路径
    backend_dir = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    tools_dir = os.path.join(backend_dir, "src", "tools")

    config_loader = ConfigLoader(tools_dir=tools_dir)
    config_loader.load()
    print(
        f"✓ Config loaded: {len(config_loader.skill_configs)} skills, "
        f"{len(config_loader.agent_configs)} agents"
    )

    # ── Step 3：根据配置构建 Agent 注册表（懒加载模式）────────────────
    # 只注册 Skill 元数据到 SkillBox，不预加载 MCP 工具
    await tool_service.build_agent_registry(config_loader)

    # 打印注册结果
    registered_info = tool_service.list_registered_tools()
    agent_registry_info = tool_service.list_agent_registry()
    skills_info = tool_service.list_skills()
    print(f"✓ Tool service initialized (lazy-loading mode):")
    print(f"  - MCP Clients: {registered_info['total_mcp_tools']} tools from {registered_mcp_count} servers")
    print(f"  - SkillBox: {len(skills_info)} skills registered (metadata only)")
    print(f"  - Agent Registry: {list(agent_registry_info.keys())}")
    print(f"  - Note: Skill tools loaded on-demand based on intent recognition")
    
    yield

    # Shutdown: Close all clients and stop token refresh tasks
    await rag_service.close_all_providers()
    await tool_service.close_all_clients()
    await stop_all_token_managers()

    # 🔁 停止数据库主备健康探测
    await failover_manager.stop_health_check()

    # 🔄 关闭 Redis 连接
    await redis_client.close()

app = FastAPI(
    title="AI Chatbot API",
    description="Chatbot backend with AgentScope ReactAgent and MCP integration",
    version="0.1.0",
    lifespan=lifespan,
)

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers (API routes must be defined before static files)
app.include_router(auth.router, prefix=settings.API_V1_PREFIX)
app.include_router(sessions.router, prefix=settings.API_V1_PREFIX)
app.include_router(messages.router, prefix=settings.API_V1_PREFIX)
app.include_router(upload.router, prefix=settings.API_V1_PREFIX)

# Mount uploads directory for serving uploaded images
uploads_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "uploads")
if not os.path.exists(uploads_dir):
    os.makedirs(uploads_dir, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=uploads_dir), name="uploads")

# Health Check
@app.get("/health")
async def health():
    """Health check endpoint."""
    return {"status": "healthy"}

# Mount static files at root path (for SPA)
public_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "presentation", "public")
if os.path.exists(public_dir):
    app.mount("/assets", StaticFiles(directory=os.path.join(public_dir, "assets")), name="assets")
    
    # Root path handler
    @app.get("/")
    async def root():
        """Serve index.html for root path"""
        index_path = os.path.join(public_dir, "index.html")
        if os.path.exists(index_path):
            return FileResponse(index_path)
        return {"error": "index.html not found"}
    
    # SPA fallback for all non-API routes
    @app.get("/api/entity/update-metadata")
    async def update_entity_metadata():
        """手动更新实体识别元数据（从 OSS 下载并重建 FAISS 索引）"""
        from src.tools.tools import EntityRecognitionTool
        import asyncio
        
        entity_tool = EntityRecognitionTool.get_instance()
        
        def run_update():
            return entity_tool.update_metadata()
        
        result = await asyncio.to_thread(run_update)
        return result

    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str):
        """Fallback to index.html for SPA routes (like /login, /chat, etc.)"""
        # Skip API routes
        if full_path.startswith("api/"):
            return {"error": "Not found"}
        
        # Return index.html for all other routes
        index_path = os.path.join(public_dir, "index.html")
        if os.path.exists(index_path):
            return FileResponse(index_path)
        return {"error": "index.html not found"}



@app.get("/health")
async def health():
    """Health check endpoint."""
    return {"status": "healthy"}


@app.get("/api/config-check")
async def config_check():
    """Check configuration (for debugging)."""
    return {
        "llm_provider": settings.LLM_PROVIDER,
        "dashscope_model": settings.DASHSCOPE_MODEL,
        "dashscope_api_key_configured": bool(settings.DASHSCOPE_API_KEY),
        "dashscope_api_key_prefix": settings.DASHSCOPE_API_KEY[:8] if settings.DASHSCOPE_API_KEY else None,
        "openai_model": settings.OPENAI_MODEL,
        "ollama_model": settings.OLLAMA_MODEL,
    }


@app.get("/api/tools-check")
async def tools_check():
    """Check registered tools and skills (for debugging)."""
    from src.tools.service.tool_service import get_tool_service
    tool_service = await get_tool_service()
    
    # Get detailed info
    registered_info = tool_service.list_registered_tools()
    agent_registry_info = tool_service.list_agent_registry()
    
    print(f"=== Tools Check ===")
    print(f"Tool Service clients: {list(tool_service.clients.keys())}")
    print(f"Total MCP tools: {registered_info['total_mcp_tools']}")
    print(f"Total Skills: {registered_info['total_skills']}")
    
    # Try to list tools directly from AllInternalMCP
    internal_mcp_tools = []
    if "AllInternalMCP" in tool_service.clients:
        client = tool_service.clients["AllInternalMCP"]
        try:
            tools_list = await client.list_tools()
            print(f"AllInternalMCP tools: {len(tools_list)}")
            internal_mcp_tools = [{"name": t.name, "description": t.description[:80] if t.description else ""} for t in tools_list]
        except Exception as e:
            print(f"Error listing AllInternalMCP tools: {e}")
            internal_mcp_tools = [{"error": str(e)}]
    else:
        internal_mcp_tools = [{"error": "AllInternalMCP not registered"}]
    
    # Try to list tools from market MCP
    mcp_direct_tools = []
    if "market-cmapi00065924" in tool_service.clients:
        client = tool_service.clients["market-cmapi00065924"]
        try:
            tools_list = await client.list_tools()
            print(f"Direct MCP client tools: {len(tools_list)}")
            mcp_direct_tools = [{"name": t.name, "description": t.description} for t in tools_list]
        except Exception as e:
            print(f"Error listing tools from MCP client: {e}")
            import traceback
            traceback.print_exc()
    
    # Get agent skill prompt
    skill_prompt = tool_service.get_agent_skill_prompt()

    # Per-agent toolkit stats (懒加载模式下，返回空 toolkit，工具按需加载)
    chat_assistant_toolkit = tool_service.get_agent_toolkit("chat_assistant")
    chat_assistant_tools = chat_assistant_toolkit.get_json_schemas() if chat_assistant_toolkit else []
    
    # 获取 SkillBox 信息
    skills_info = tool_service.list_skills()
    
    return {
        "mcp_clients_registered": list(tool_service.clients.keys()),
        "all_internal_mcp_tools": internal_mcp_tools,
        "market_mcp_tools": mcp_direct_tools,
        "global_mcp_tools": registered_info["mcp_tools"],
        "total_mcp_tools": registered_info["total_mcp_tools"],
        "skills_legacy": registered_info["skills"],  # 旧版全局注册的 skills
        "skill_box": skills_info,  # 新版 SkillBox 懒加载信息
        "agent_skill_prompt": skill_prompt,
        "agent_registry": agent_registry_info,
        "chat_assistant_toolkit_tools_count": len(chat_assistant_tools),
        "chat_assistant_toolkit_tool_names": [t["function"]["name"] for t in chat_assistant_tools],
        "lazy_loading_enabled": True,
    }


@app.get("/api/agent-prompt-check")
async def agent_prompt_check():
    """查看指定 Agent 完整的系统提示词（包括 skill 注入）"""
    from src.tools.service.tool_service import get_tool_service
    from src.intent.one_agent import AgentFactory

    agent_name = "chat_assistant"
    tool_service = await get_tool_service()

    # 从注册表获取该 Agent 的专属 toolkit
    toolkit = tool_service.get_agent_toolkit(agent_name)
    agent_registry = tool_service.list_agent_registry()

    # 创建临时 Agent 查看 prompt
    agent = await AgentFactory.create_agent_by_name(agent_name)
    skill_prompt = toolkit.get_agent_skill_prompt() if toolkit else ""

    return {
        "agent_name": agent_name,
        "full_system_prompt": agent.sys_prompt,
        "prompt_length": len(agent.sys_prompt),
        "agent_skill_prompt": skill_prompt,
        "skill_injected": bool(skill_prompt and skill_prompt[:50] in agent.sys_prompt),
        "total_mcp_tools": len(toolkit.get_json_schemas()) if toolkit else 0,
        "agent_registry": agent_registry,
    }