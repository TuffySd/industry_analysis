## server start

```
source /home/peter/Projects/ai-huiwen/backend/.venv/bin/activate
 /usr/bin/env /home/peter/Projects/ai-huiwen/backend/.venv/bin/python /home/peter/.qoder/extensions/ms-python.debugpy-2025.14.0-linux-x64/bundled/libs/debugpy/adapter/../../debugpy/launcher 39427 -- /home/peter/Projects/ai-huiwen/backend/server.py 
peter@peter-ubuntu20:~/Projects/ai-huiwen$ source /home/peter/Projects/ai-huiwen/backend/.venv/bin/activate
(backend) peter@peter-ubuntu20:~/Projects/ai-huiwen$  /usr/bin/env /home/peter/Projects/ai-huiwen/backend/.venv/bin/python /home/peter/.qoder/extensions/ms-python.debugpy-2025.14.0-linux-x64/bundled/libs/debugpy/adapter/../../debugpy/launcher 39427 -- /home/peter/Projects/ai-huiwen/backend/server.py 
2026-03-17 14:43:16.288 | INFO     | src.app.config:<module>:109 - Settings: dict_keys(['APP_PATH', 'BASE_PATH', 'API_V1_PREFIX', 'SECRET_KEY', 'ALGORITHM', 'ACCESS_TOKEN_EXPIRE_MINUTES', 'DATABASE_URL', 'MYSQL_HOST', 'MYSQL_PORT', 'MYSQL_DATABASE', 'MYSQL_USER', 'MYSQL_PASSWORD', 'REDIS_HOST', 'REDIS_PORT', 'REDIS_PASSWORD', 'REDIS_DB', 'MEMORY_DATABASE_URL', 'MEMORY_SAVE_MODE', 'LLM_PROVIDER', 'DASHSCOPE_API_KEY', 'DASHSCOPE_MODEL', 'DASHSCOPE_BASE_URL', 'LLM_URL', 'LLM_BAILIAN_KEY', 'LLM_BAILIAN_APP_ID', 'LLM_WORDRECOGNITION_OSS_URL', 'OPENAI_API_KEY', 'OPENAI_MODEL', 'OPENAI_BASE_URL', 'OLLAMA_BASE_URL', 'OLLAMA_MODEL', 'AGENTSCOPE_JAVA_URL', 'AGENTSCOPE_JAVA_TOKEN', 'CORS_ORIGINS', 'ENABLE_ENTITY_RECOGNITION', 'ENABLE_SEMANTIC_REWRITE', 'ENABLE_TERM_NORMALIZATION', 'ENABLE_CONTEXT_ENRICHMENT', 'ENABLE_INTENT_CLASSIFICATION', 'ENABLE_STRATEGY_EXECUTION', 'RISK_CONTROL_ENABLED', 'RISK_MAX_INPUT_LENGTH', 'RISK_RATE_LIMIT_GUEST', 'RISK_RATE_LIMIT_USER', 'RISK_RATE_LIMIT_VIP', 'SHUMEI_API_URL', 'SHUMEI_APP_ID', 'SHUMEI_ACCESS_KEY', 'SHUMEI_TEXT_API', 'SHUMEI_IMAGE_API', 'SHUMEI_TIMEOUT'])
2026-03-17 14:43:16.288 | INFO     | src.app.config:<module>:110 - APP PATH /home/peter/Projects/ai-huiwen/backend/src
2026-03-17 14:43:16.289 | DEBUG    | src.app.config:<module>:111 - BASE PATH /home/peter/Projects/ai-huiwen/backend
2026-03-17 14:43:16.289 | INFO     | src.app.config:<module>:112 - ====================================================================================================
✓ Database exists at /tmp/chatbot.db
✓ Database permissions updated to writable
🗄️  Using database: sqlite+aiosqlite:////tmp/chatbot.db
🚀 Starting FastAPI server on http://0.0.0.0:9000
📝 API docs available at http://0.0.0.0:9000/docs
/home/peter/Projects/ai-huiwen/backend/.venv/lib/python3.13/site-packages/websockets/legacy/__init__.py:6: DeprecationWarning: websockets.legacy is deprecated; see https://websockets.readthedocs.io/en/stable/howto/upgrade.html for upgrade instructions
  warnings.warn(  # deprecated in 14.0 - 2024-11-09
/home/peter/Projects/ai-huiwen/backend/.venv/lib/python3.13/site-packages/uvicorn/protocols/websockets/websockets_impl.py:17: DeprecationWarning: websockets.server.WebSocketServerProtocol is deprecated
  from websockets.server import WebSocketServerProtocol
INFO:     Started server process [15082]
INFO:     Waiting for application startup.
2026-03-17 14:43:20,155 INFO sqlalchemy.engine.Engine BEGIN (implicit)
2026-03-17 14:43:20,155 INFO sqlalchemy.engine.Engine PRAGMA main.table_info("users")
2026-03-17 14:43:20,155 INFO sqlalchemy.engine.Engine [raw sql] ()
2026-03-17 14:43:20,165 INFO sqlalchemy.engine.Engine PRAGMA main.table_info("sessions")
2026-03-17 14:43:20,165 INFO sqlalchemy.engine.Engine [raw sql] ()
2026-03-17 14:43:20,166 INFO sqlalchemy.engine.Engine PRAGMA main.table_info("messages")
2026-03-17 14:43:20,166 INFO sqlalchemy.engine.Engine [raw sql] ()
2026-03-17 14:43:20,167 INFO sqlalchemy.engine.Engine COMMIT
2026-03-17 14:43:20,168 INFO sqlalchemy.engine.Engine BEGIN (implicit)
2026-03-17 14:43:20,176 INFO sqlalchemy.engine.Engine SELECT users.id, users.username, users.email, users.hashed_password, users.created_at, users.updated_at 
FROM users 
WHERE users.username = ?
2026-03-17 14:43:20,176 INFO sqlalchemy.engine.Engine [generated in 0.00017s] ('admin',)
✓ Admin user already exists
2026-03-17 14:43:20,177 INFO sqlalchemy.engine.Engine ROLLBACK
⚠️  Token 即将过期或不存在，正在刷新...
✓ Token 获取成功，过期时间: 2026-03-18 00:43:19
✓ Token 自动刷新任务已启动
🔧 Registering MCP tools on startup...
✓ Loaded MCP config: market-cmapi00065924 from market_data.json
✓ Loaded MCP config: market-cmapi010845 from market_data.json
✓ Loaded MCP config: WebSearch from web_search.json
✓ Loaded MCP config: AllInternalMCP from all_internal_mcp.json
📡 Creating HttpStatelessClient for 'market-cmapi00065924' (transport: streamable_http, url: https://dashscope.aliyuncs.com/api/v1/mcps/market-cmapi00065924/mcp, auth: static)...
/home/peter/.local/share/uv/python/cpython-3.13-linux-x86_64-gnu/lib/python3.13/contextlib.py:109: DeprecationWarning: Use `streamable_http_client` instead.
  self.gen = func(*args, **kwds)
2026-03-17 14:43:21,867 | INFO    | _toolkit:register_mcp_client:888 - Registered 21 tool functions from MCP: 港股排行, 美股K线, 美股品种, 港股报价, 内盘期货报价, 外盘期货报价, A股K线, 外汇报价, 外汇K线, 美股报价, 内盘期货合约, A股K线复权, A股报价, A股排行, 港股K线, 全球指数K线, 内盘期货K线, 外盘期货K线, 全球指数报价, 外盘期货合约, 美股排行.
✓ Registered MCP client 'market-cmapi00065924' with 21 total tools
📡 Creating HttpStatelessClient for 'market-cmapi010845' (transport: streamable_http, url: https://dashscope.aliyuncs.com/api/v1/mcps/market-cmapi010845/mcp, auth: static)...
2026-03-17 14:43:22,486 | INFO    | _toolkit:register_mcp_client:888 - Registered 13 tool functions from MCP: 查询港股板块中的股票列表, 沪深日均线, 沪深RSI数据查询, 股票信息查询, 沪深MACD数据查询, 股票列表查询, 大盘周月线历史, 沪深KDJ查询, 科创板股票列表, 大盘历史查询, 沪深股票列表, 大盘股指列表, 沪深港股历史行情_日线_.
✓ Registered MCP client 'market-cmapi010845' with 34 total tools
📡 Creating HttpStatelessClient for 'WebSearch' (transport: streamable_http, url: https://dashscope.aliyuncs.com/api/v1/mcps/WebSearch/mcp, auth: static)...
✗ Error during MCP client registration: unhandled errors in a TaskGroup (1 sub-exception)
  + Exception Group Traceback (most recent call last):
  |   File "/home/peter/Projects/ai-huiwen/backend/src/tools/service/tool_service.py", line 269, in register_mcp_client
  |     await self.toolkit.register_mcp_client(
  |     ...<2 lines>...
  |     )
  |   File "/home/peter/Projects/ai-huiwen/backend/.venv/lib/python3.13/site-packages/agentscope/tool/_toolkit.py", line 857, in register_mcp_client
  |     for mcp_tool in await mcp_client.list_tools():
  |                     ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  |   File "/home/peter/Projects/ai-huiwen/backend/.venv/lib/python3.13/site-packages/agentscope/mcp/_http_stateless_client.py", line 146, in list_tools
  |     async with self.get_client() as cli:
  |                ~~~~~~~~~~~~~~~^^
  |   File "/home/peter/.local/share/uv/python/cpython-3.13-linux-x86_64-gnu/lib/python3.13/contextlib.py", line 235, in __aexit__
  |     await self.gen.athrow(value)
  |   File "/home/peter/Projects/ai-huiwen/backend/.venv/lib/python3.13/site-packages/mcp/client/streamable_http.py", line 717, in streamablehttp_client
  |     async with streamable_http_client(
  |                ~~~~~~~~~~~~~~~~~~~~~~^
  |         url,
  |         ^^^^
  |         http_client=client,
  |         ^^^^^^^^^^^^^^^^^^^
  |         terminate_on_close=terminate_on_close,
  |         ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  |     ) as streams:
  |     ^
  |   File "/home/peter/.local/share/uv/python/cpython-3.13-linux-x86_64-gnu/lib/python3.13/contextlib.py", line 235, in __aexit__
  |     await self.gen.athrow(value)
  |   File "/home/peter/Projects/ai-huiwen/backend/.venv/lib/python3.13/site-packages/mcp/client/streamable_http.py", line 647, in streamable_http_client
  |     async with anyio.create_task_group() as tg:
  |                ~~~~~~~~~~~~~~~~~~~~~~~^^
  |   File "/home/peter/Projects/ai-huiwen/backend/.venv/lib/python3.13/site-packages/anyio/_backends/_asyncio.py", line 783, in __aexit__
  |     raise BaseExceptionGroup(
  |         "unhandled errors in a TaskGroup", self._exceptions
  |     ) from None
  | ExceptionGroup: unhandled errors in a TaskGroup (1 sub-exception)
  +-+---------------- 1 ----------------
    | Traceback (most recent call last):
    |   File "/home/peter/Projects/ai-huiwen/backend/.venv/lib/python3.13/site-packages/mcp/client/streamable_http.py", line 565, in handle_request_async
    |     await self._handle_post_request(ctx)
    |   File "/home/peter/Projects/ai-huiwen/backend/.venv/lib/python3.13/site-packages/mcp/client/streamable_http.py", line 358, in _handle_post_request
    |     response.raise_for_status()
    |     ~~~~~~~~~~~~~~~~~~~~~~~~~^^
    |   File "/home/peter/Projects/ai-huiwen/backend/.venv/lib/python3.13/site-packages/httpx/_models.py", line 829, in raise_for_status
    |     raise HTTPStatusError(message, request=request, response=self)
    | httpx.HTTPStatusError: Server error '500 Internal Server Error' for url 'https://dashscope.aliyuncs.com/api/v1/mcps/WebSearch/mcp'
    | For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/500
    +------------------------------------
✗ Failed to register WebSearch: Failed to register MCP client 'WebSearch': unhandled errors in a TaskGroup (1 sub-exception)
🔑 Token 有效，剩余时间: 9h 59m
✓ 使用 OAuth2 token 认证: AllInternalMCP
📡 Creating HttpStatelessClient for 'AllInternalMCP' (transport: streamable_http, url: http://10.15.108.126:9228/mcp, auth: oauth2)...
2026-03-17 14:43:22,847 | INFO    | _toolkit:register_mcp_client:888 - Registered 57 tool functions from MCP: ai-mcp-finance_tools_findStockCodeByBalanceSheetMetrics, ai-mcp-finance_tools_findStockCodeByDjcwParam, ai-mcp-finance_tools_findStockCodeByTtmcwParam, ai-mcp-finance_tools_findStockCodeByXjllParam, ai-mcp-finance_tools_findStockCodeByZbjgfxParam, ai-mcp-finance_tools_findStockCodesByCenznlfx, ai-mcp-finance_tools_findStockCodesByCorpProfitParam, ai-mcp-finance_tools_findStockCodesByCznlfx, ai-mcp-finance_tools_findStockCodesByFinance, ai-mcp-finance_tools_findStockCodesByInsProfitParam, ai-mcp-finance_tools_findStockCodesByPrgbincstatement, ai-mcp-finance_tools_findStockCodesBySecuProfitParam, ai-mcp-finance_tools_findStockCodesBySyzlfx, ai-mcp-finance_tools_findStockCodesByYlnlfx, ai-mcp-finance_tools_findStockCodesByYynlfx, ai-mcp-finance_tools_getBalanceSheetMetrics, ai-mcp-finance_tools_getDjcwData, ai-mcp-finance_tools_getStockCenznlfx, ai-mcp-finance_tools_getStockCorpProfit, ai-mcp-finance_tools_getStockCznlfx, ai-mcp-finance_tools_getStockFinanceData, ai-mcp-finance_tools_getStockInsProfit, ai-mcp-finance_tools_getStockPrgbincstatement, ai-mcp-finance_tools_getStockSecuProfit, ai-mcp-finance_tools_getStockSyzlfx, ai-mcp-finance_tools_getStockXjllData, ai-mcp-finance_tools_getStockYlnlfx, ai-mcp-finance_tools_getStockYynlfx, ai-mcp-finance_tools_getTtmcwData, ai-mcp-finance_tools_getZbjgfx, ai-mcp-stock-profile_tools_getF10LhbGpmxData, ai-mcp-stock-profile_tools_getF10BusiinfoData, ai-mcp-stock-profile_tools_getF10GsjsData, ai-mcp-stock-profile_tools_getF10JggdzbData, ai-mcp-stock-profile_tools_getF10BlocktradeXwtj, ai-mcp-stock-profile_tools_getF10Information, ai-mcp-stock-profile_tools_getGgYlycData, ai-mcp-stock-profile_tools_getFfjgrgYbmxData, ai-mcp-stock-profile_tools_getTrs0031Data, ai-mcp-stock-profile_tools_getF10TbGgMoData, ai-mcp-stock-profile_tools_getF10TnwData, ai-mcp-stock-profile_tools_findStockCodesByF10Dividents, ai-mcp-stock-profile_tools_findStockCodesByF10FhrzGxl, ai-mcp-stock-profile_tools_getF10DividentsData, ai-mcp-stock-profile_tools_getF10FhrzGxlData, ai-mcp-stock-profile_tools_getF10JgccmxData, ai-mcp-stock-profile_tools_getF10ShareHolderNumData, ai-mcp-stock-profile_tools_getF10ShareStruchgData, ai-mcp-market-quote_tools_getCapitalinflowMin, ai-mcp-market-quote_tools_getNorthboundStockInfo, ai-mcp-market-quote_tools_getFinanceRzrq, ai-mcp-market-quote_tools_getQuoteDyna, ai-mcp-market-quote_tools_getQuoteTick, ai-mcp-market-quote_tools_getBlockDyna, ai-mcp-market-quote_tools_getIndexevaluation, ai-mcp-market-quote_tools_getIndicatorCalc, ai-mcp-market-quote_tools_getIndicatorCalcNew.
✓ Registered MCP client 'AllInternalMCP' with 91 total tools

⚠️  1 个 MCP 工具注册失败:
  - WebSearch: Failed to register MCP client 'WebSearch': unhandled errors in a TaskGroup (1 su...
✓ Registered 3 MCP clients
📚 Registering RAG knowledge base tools on startup...
✓ Loaded RAG config: finance_docs from bailian_example.json
  ⏭️  Skipped inactive RAG config: fannual_report from dianjin_example.json
✓ Registered RAG tool: retrieve_finance_docs (企业年报信息查询)
✓ Registered 1 RAG knowledge base tools
🔧 Loading entity recognition tool (models will be loaded)...
<frozen importlib._bootstrap>:488: DeprecationWarning: builtin type SwigPyPacked has no __module__ attribute
<frozen importlib._bootstrap>:488: DeprecationWarning: builtin type SwigPyObject has no __module__ attribute
<frozen importlib._bootstrap>:488: DeprecationWarning: builtin type swigvarlink has no __module__ attribute
🔄 Loading SentenceTransformer model (m3e-small)...
Loading weights: 100%|█████████████████████████████████████████████████████████████████████████████████████████████████████████████████████████████| 71/71 [00:00<00:00, 22658.11it/s]
BertModel LOAD REPORT from: /home/peter/Projects/ai-huiwen/backend/src/intent/rewriter/entity-recognition/m3e-small
Key                     | Status     |  | 
------------------------+------------+--+-
embeddings.position_ids | UNEXPECTED |  | 

Notes:
- UNEXPECTED    :can be ignored when loading from different task/architecture; not ok if you expect identical arch.
✓ SentenceTransformer model loaded
Loading weights: 100%|█████████████████████████████████████████████████████████████████████████████████████████████████████████████████████████████| 71/71 [00:00<00:00, 19196.52it/s]
BertModel LOAD REPORT from: /home/peter/Projects/ai-huiwen/backend/src/intent/rewriter/entity-recognition/src/faiss_lib/../../m3e-small
Key                     | Status     |  | 
------------------------+------------+--+-
embeddings.position_ids | UNEXPECTED |  | 

Notes:
- UNEXPECTED    :can be ignored when loading from different task/architecture; not ok if you expect identical arch.
✓ EntityRecognitionTool initialized
✓ Registered entity recognition tool: entity_recognition
✓ Entity recognition tool registered with models preloaded
✓ Config loaded: 13 skills, 1 agents

🔗 Building agent registry (lazy-loading mode)...
  📦 Registering skill metadata to SkillBox...
  ✓ SkillBox: 13 skills registered (metadata only)
  ✓ Agent 'chat_assistant': skills=['data_graph', 'valuation_analysis', 'financial_analysis', 'business_analysis', 'industry_analysis', 'sentiment_analysis', 'technical_analysis', 'capital_analysis', 'dragon_tiger_analysis', 'research_report_analysis', 'event_analysis', 'multi_skill_summary', 'multi_skill_strategy'] (lazy), extra_mcp=[]
✓ Agent registry built: ['chat_assistant']
  Note: Skill MCP tools will be loaded on-demand based on intent recognition

✓ Tool service initialized (lazy-loading mode):
  - MCP Clients: 93 tools from 3 servers
  - SkillBox: 13 skills registered (metadata only)
  - Agent Registry: ['chat_assistant']
  - Note: Skill tools loaded on-demand based on intent recognition
INFO:     Application startup complete.
INFO:     Uvicorn running on http://0.0.0.0:9000 (Press CTRL+C to quit)
```