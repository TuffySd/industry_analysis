"""
工具服务配置
用于配置和管理 AgentScope 工具，包括 MCP 客户端、Agent Skills 和本地 Python 工具
"""
import os
import json
import importlib
import inspect
from typing import Dict, Optional, List, Any, Callable
from agentscope.mcp import HttpStatelessClient
from agentscope.tool import Toolkit, ToolResponse
from agentscope.message import TextBlock
from src.app.config import settings
# from src.tools.service.token_service import get_token_manager
from src.tools.service.config_loader import ConfigLoader, AgentConfig
from src.tools.service.skill_box import SkillBox, SkillMetadata
import asyncio
import logging
from datetime import datetime

logger = logging.getLogger(__name__)


def get_test_stock_price(symbol: str) -> ToolResponse:
    """获取测试股票价格（模拟工具）
    
    Args:
        symbol (str): 股票代码，例如：600519.SH（贵州茅台）
    """
    # 模拟返回股票信息
    mock_data = {
        "600519.SH": {"name": "贵州茅台", "price": 1728.50, "change": "+0.85%"},
        "000858.SZ": {"name": "五粮液", "price": 128.30, "change": "+1.20%"},
    }
    
    stock_info = mock_data.get(symbol, {"name": "未知股票", "price": 0.0, "change": "0%"})
    
    result_text = f"""股票查询结果：
股票代码：{symbol}
股票名称：{stock_info['name']}
最新价格：¥{stock_info['price']}
涨跌幅：{stock_info['change']}
"""
    
    return ToolResponse(
        content=[TextBlock(type="text", text=result_text)]
    )


class ToolService:
    """工具服务管理类 - 统一管理 MCP 客户端、Agent Skills 和本地 Python 工具"""

    def __init__(self):
        self.clients = {}
        self.toolkit = Toolkit()
        self._client_lock = asyncio.Lock()
        self._registered_skills = set()  # 追踪已注册的 skills
        self._mcp_configs_dir = os.path.join(
            os.path.dirname(os.path.dirname(__file__)), 
            "mcp_configs"
        )
        # 本地 Python 工具目录
        self._local_tools_dir = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "local_tools"
        )
        # 本地工具注册表：tool_name → {"func": callable, "description": str, "metadata": dict}
        self._local_tools_registry: Dict[str, Dict[str, Any]] = {}
        # per-agent 注册表：agent_name → {"toolkit": Toolkit, "sys_prompt": str, "skill_dirs": list}
        self._agent_registry: Dict[str, dict] = {}
        # SkillBox 懒加载管理器 - 只在需要时加载 Skill 的 MCP 工具
        self.skill_box = SkillBox()

    def _resolve_skill_script_path(self, script_path: str, skills_base_dir: str) -> Optional[str]:
        """
        解析 Skill 脚本路径
        
        支持两种格式：
        1. 绝对路径：直接返回（如果文件存在）
        2. 相对路径：相对于 skills_base_dir 解析
        
        Args:
            script_path: 配置中的脚本路径
            skills_base_dir: skills 目录的绝对路径
            
        Returns:
            解析后的绝对路径，文件不存在则返回 None
        """
        if os.path.isabs(script_path):
            if os.path.exists(script_path):
                return script_path
            return None
        
        # 相对路径：相对于 skills 目录
        abs_path = os.path.join(skills_base_dir, script_path)
        if os.path.exists(abs_path):
            return abs_path
        
        # 尝试相对于 tools 目录
        tools_dir = os.path.dirname(os.path.dirname(__file__))
        abs_path = os.path.join(tools_dir, script_path)
        if os.path.exists(abs_path):
            return abs_path
        
        return None

    # ------------------------------------------------------------------
    # 本地 Python 工具发现与注册
    # ------------------------------------------------------------------

    def discover_local_tools(self) -> None:
        """
        自动发现 local_tools 目录下的所有 Python 工具并注册

        发现规则：
        1. 扫描 local_tools/*.py 文件（排除 __init__.py）
        2. 查找模块中的 TOOL_METADATA 字典
        3. 查找所有返回 ToolResponse 类型的函数
        """
        if not os.path.exists(self._local_tools_dir):
            print(f"⚠️  Local tools directory not found: {self._local_tools_dir}, creating...")
            os.makedirs(self._local_tools_dir, exist_ok=True)
            # 创建 __init__.py 使其成为 Python 包
            init_file = os.path.join(self._local_tools_dir, "__init__.py")
            if not os.path.exists(init_file):
                with open(init_file, "w", encoding="utf-8") as f:
                    f.write('"""\nLocal Python Tools Package\n\nAuto-generated package for local tool modules.\n"""\n')
            print(f"✓ Created local tools directory: {self._local_tools_dir}")
            return

        for filename in os.listdir(self._local_tools_dir):
            if filename.endswith('.py') and filename != '__init__.py':
                module_name = filename[:-3]  # 去掉 .py 后缀

                try:
                    # 动态导入模块
                    module = importlib.import_module(
                        f"src.tools.local_tools.{module_name}"
                    )

                    # 一个 Skill 通常需要一组工具。模块可通过 TOOL_BUNDLES 暴露
                    # bundle key → 注册函数，避免把多工具模块误识别成单个函数。
                    for bundle_name, bundle_info in getattr(
                        module, 'TOOL_BUNDLES', {}
                    ).items():
                        register_func = bundle_info.get('register')
                        if callable(register_func):
                            self._local_tools_registry[bundle_name] = {
                                'register_func': register_func,
                                'description': bundle_info.get('description', ''),
                                'metadata': bundle_info,
                                'module': module_name,
                            }
                            print(
                                f"✓ Discovered local tool bundle: {bundle_name} "
                                f"(from {module_name}.py)"
                            )

                    # 获取工具元数据
                    metadata = getattr(module, 'TOOL_METADATA', {})
                    tool_name = metadata.get('name', module_name)
                    tool_description = metadata.get('description', '')

                    # 查找主工具函数（与 tool_name 同名或模块中第一个返回 ToolResponse 的函数）
                    tool_func = None

                    # 优先查找与 tool_name 同名的函数
                    if hasattr(module, tool_name):
                        candidate = getattr(module, tool_name)
                        if callable(candidate):
                            tool_func = candidate
                    else:
                        # 查找第一个返回 ToolResponse 的函数
                        for name, obj in inspect.getmembers(module, inspect.isfunction):
                            if hasattr(obj, '__annotations__'):
                                return_annotation = obj.__annotations__.get('return')
                                if return_annotation:
                                    # 检查返回类型是否是 ToolResponse
                                    type_str = str(return_annotation)
                                    if 'ToolResponse' in type_str:
                                        tool_func = obj
                                        break

                    if tool_func:
                        # 如果没有描述，使用函数 docstring
                        if not tool_description and tool_func.__doc__:
                            tool_description = tool_func.__doc__.split('\n')[0].strip()

                        self._local_tools_registry[tool_name] = {
                            'func': tool_func,
                            'description': tool_description,
                            'metadata': metadata,
                            'module': module_name,
                        }
                        print(f"✓ Discovered local tool: {tool_name} (from {module_name}.py)")
                    else:
                        print(f"⚠️  No valid tool function found in {module_name}.py")

                except Exception as e:
                    print(f"✗ Error discovering local tool '{module_name}': {e}")
                    import traceback
                    traceback.print_exc()

        print(f"✓ Total local tools discovered: {len(self._local_tools_registry)}")

    def get_local_tool(self, tool_name: str) -> Optional[Dict[str, Any]]:
        """获取指定名称的本地工具"""
        return self._local_tools_registry.get(tool_name)

    def list_local_tools(self) -> List[str]:
        """列出所有已发现的本地工具名称"""
        return list(self._local_tools_registry.keys())

    def register_local_tools_to_toolkit(
        self,
        toolkit: Toolkit,
        tool_names: List[str]
    ) -> int:
        """
        将指定的本地工具注册到 Toolkit

        Args:
            toolkit: 目标 Toolkit 实例
            tool_names: 要注册的工具名称列表

        Returns:
            int: 成功注册的工具数量
        """
        registered_count = 0

        for tool_name in tool_names:
            tool_info = self._local_tools_registry.get(tool_name)
            if not tool_info:
                print(f"⚠️  Local tool '{tool_name}' not found in registry")
                continue

            try:
                if tool_info.get('register_func'):
                    before = len(toolkit.get_json_schemas())
                    tool_info['register_func'](toolkit)
                    added = len(toolkit.get_json_schemas()) - before
                    registered_count += max(added, 1)
                    print(
                        f"✓ Registered local tool bundle '{tool_name}' "
                        f"to toolkit ({added} tools)"
                    )
                else:
                    toolkit.register_tool_function(
                        tool_func=tool_info['func'],
                        func_name=tool_name,
                        func_description=tool_info['description'],
                    )
                    registered_count += 1
                    print(f"✓ Registered local tool '{tool_name}' to toolkit")
            except Exception as e:
                print(f"✗ Error registering local tool '{tool_name}': {e}")

        return registered_count

    # ------------------------------------------------------------------
    # 本地 Python 工具发现与注册
    # ------------------------------------------------------------------

    def discover_local_tools(self) -> None:
        """
        自动发现 local_tools 目录下的所有 Python 工具并注册

        发现规则：
        1. 扫描 local_tools/*.py 文件（排除 __init__.py）
        2. 查找模块中的 TOOL_METADATA 字典
        3. 查找所有返回 ToolResponse 类型的函数
        """
        if not os.path.exists(self._local_tools_dir):
            print(f"⚠️  Local tools directory not found: {self._local_tools_dir}")
            return

        for filename in os.listdir(self._local_tools_dir):
            if filename.endswith('.py') and filename != '__init__.py':
                module_name = filename[:-3]  # 去掉 .py 后缀

                try:
                    # 动态导入模块
                    module = importlib.import_module(
                        f"src.tools.local_tools.{module_name}"
                    )

                    # 一个 Skill 通常需要一组工具。模块可通过 TOOL_BUNDLES 暴露
                    # bundle key → 注册函数，避免把多工具模块误识别成单个函数。
                    for bundle_name, bundle_info in getattr(
                        module, 'TOOL_BUNDLES', {}
                    ).items():
                        register_func = bundle_info.get('register')
                        if callable(register_func):
                            self._local_tools_registry[bundle_name] = {
                                'register_func': register_func,
                                'description': bundle_info.get('description', ''),
                                'metadata': bundle_info,
                                'module': module_name,
                            }
                            print(
                                f"✓ Discovered local tool bundle: {bundle_name} "
                                f"(from {module_name}.py)"
                            )

                    # 获取工具元数据
                    metadata = getattr(module, 'TOOL_METADATA', {})
                    tool_name = metadata.get('name', module_name)
                    tool_description = metadata.get('description', '')

                    # 查找主工具函数（与 tool_name 同名或模块中第一个返回 ToolResponse 的函数）
                    tool_func = None

                    # 优先查找与 tool_name 同名的函数
                    if hasattr(module, tool_name):
                        candidate = getattr(module, tool_name)
                        if callable(candidate):
                            tool_func = candidate
                    else:
                        # 查找第一个返回 ToolResponse 的函数
                        for name, obj in inspect.getmembers(module, inspect.isfunction):
                            if hasattr(obj, '__annotations__'):
                                return_annotation = obj.__annotations__.get('return')
                                if return_annotation:
                                    # 检查返回类型是否是 ToolResponse
                                    type_str = str(return_annotation)
                                    if 'ToolResponse' in type_str:
                                        tool_func = obj
                                        break

                    if tool_func:
                        # 如果没有描述，使用函数 docstring
                        if not tool_description and tool_func.__doc__:
                            tool_description = tool_func.__doc__.split('\n')[0].strip()

                        self._local_tools_registry[tool_name] = {
                            'func': tool_func,
                            'description': tool_description,
                            'metadata': metadata,
                            'module': module_name,
                        }
                        print(f"✓ Discovered local tool: {tool_name} (from {module_name}.py)")
                    else:
                        print(f"⚠️  No valid tool function found in {module_name}.py")

                except Exception as e:
                    print(f"✗ Error discovering local tool '{module_name}': {e}")
                    import traceback
                    traceback.print_exc()

        print(f"✓ Total local tools discovered: {len(self._local_tools_registry)}")

    def get_local_tool(self, tool_name: str) -> Optional[Dict[str, Any]]:
        """获取指定名称的本地工具"""
        return self._local_tools_registry.get(tool_name)

    def list_local_tools(self) -> List[str]:
        """列出所有已发现的本地工具名称"""
        return list(self._local_tools_registry.keys())

    def register_local_tools_to_toolkit(
        self,
        toolkit: Toolkit,
        tool_names: List[str]
    ) -> int:
        """
        将指定的本地工具注册到 Toolkit

        Args:
            toolkit: 目标 Toolkit 实例
            tool_names: 要注册的工具名称列表

        Returns:
            int: 成功注册的工具数量
        """
        registered_count = 0

        for tool_name in tool_names:
            tool_info = self._local_tools_registry.get(tool_name)
            if not tool_info:
                print(f"⚠️  Local tool '{tool_name}' not found in registry")
                continue

            try:
                if tool_info.get('register_func'):
                    before = len(toolkit.get_json_schemas())
                    tool_info['register_func'](toolkit)
                    added = len(toolkit.get_json_schemas()) - before
                    registered_count += max(added, 1)
                    print(
                        f"✓ Registered local tool bundle '{tool_name}' "
                        f"to toolkit ({added} tools)"
                    )
                else:
                    toolkit.register_tool_function(
                        tool_func=tool_info['func'],
                        func_name=tool_name,
                        func_description=tool_info['description'],
                    )
                    registered_count += 1
                    print(f"✓ Registered local tool '{tool_name}' to toolkit")
            except Exception as e:
                print(f"✗ Error registering local tool '{tool_name}': {e}")

        return registered_count

    async def load_mcp_configs_from_dir(self) -> list[dict]:
        """
        从 mcp_configs 目录加载所有 MCP 配置文件
        
        Returns:
            list[dict]: MCP 服务器配置列表
        """
        configs = []
        
        if not os.path.exists(self._mcp_configs_dir):
            print(f"⚠️  MCP configs directory not found: {self._mcp_configs_dir}")
            return configs
        
        for filename in os.listdir(self._mcp_configs_dir):
            if filename.endswith('.json'):
                filepath = os.path.join(self._mcp_configs_dir, filename)
                try:
                    with open(filepath, 'r', encoding='utf-8') as f:
                        config = json.load(f)
                        if 'mcpServers' in config:
                            for server_name, server_config in config['mcpServers'].items():
                                if server_config.get('isActive', True):
                                    configs.append({
                                        'name': server_name,
                                        'config': server_config
                                    })
                                    print(f"✓ Loaded MCP config: {server_name} from {filename}")
                except Exception as e:
                    print(f"✗ Error loading {filename}: {e}")
        
        return configs

    async def register_mcp_from_configs(self, config_names: list[str] = None) -> int:
        """
        从配置文件注册 MCP 客户端
        
        Args:
            config_names: 要注册的配置名称列表，如果为 None 则注册所有激活的配置
        
        Returns:
            int: 成功注册的客户端数量
        """
        configs = await self.load_mcp_configs_from_dir()
        
        if config_names:
            # 过滤指定的配置
            configs = [c for c in configs if c['name'] in config_names]
        
        registered_count = 0
        failed_configs = []
        
        for config_item in configs:
            server_name = config_item['name']
            server_config = config_item['config']
            
            try:
                await self.register_mcp_client(server_name, server_config)
                registered_count += 1
            except Exception as e:
                error_msg = str(e)
                print(f"✗ Failed to register {server_name}: {error_msg}")
                failed_configs.append({
                    'name': server_name,
                    'error': error_msg
                })
                # 继续注册其他工具，不中断
        
        # 打印总结
        if failed_configs:
            print(f"\n⚠️  {len(failed_configs)} 个 MCP 工具注册失败:")
            for failed in failed_configs:
                print(f"  - {failed['name']}: {failed['error'][:80]}...")
        
        return registered_count

    async def register_mcp_client(self, server_name: str, server_config: dict) -> HttpStatelessClient:
        """
        注册单个 MCP 客户端
        
        Args:
            server_name: 服务器名称
            server_config: 服务器配置
        """
        async with self._client_lock:
            # 如果已经注册，直接返回
            if server_name in self.clients:
                print(f"✓ MCP client '{server_name}' already registered")
                return self.clients[server_name]
            
            # 处理认证配置
            auth_config = server_config.get('auth', {})
            auth_type = auth_config.get('type', 'static')
            
            # 准备 headers
            headers = server_config.get('headers', {}).copy()
            
            # OAuth2 token manager 局部引用（用于客户端创建后注册）
            _oauth2_token_manager = None
            
            if auth_type == 'oauth2':
                # OAuth2 动态 token 认证
                token_manager_name = auth_config.get('tokenManagerName', server_name)
                client_id = auth_config.get('clientId')
                client_secret = auth_config.get('clientSecret')
                token_url = auth_config.get('tokenUrl', 'http://10.15.108.126:5626/oauth2/token')
                
                if not client_id or not client_secret:
                    raise ValueError(f"OAuth2 认证需要 clientId 和 clientSecret: {server_name}")
                
                # 获取或创建 token 管理器
                token_manager = get_token_manager(
                    name=token_manager_name,
                    client_id=client_id,
                    client_secret=client_secret,
                    token_url=token_url,
                )
                _oauth2_token_manager = token_manager
                
                # 启动自动刷新（如果未启动）
                await token_manager.start_auto_refresh()
                
                # 获取当前有效 token（失败时使用占位符，由后台任务刷新后同步）
                try:
                    token = await asyncio.wait_for(token_manager.get_valid_token(), timeout=5.0)
                except (asyncio.TimeoutError, Exception) as e:
                    print(f"⚠️  {server_name}: OAuth2 token 获取失败，将由后台任务刷新后自动同步: {type(e).__name__}: {e}")
                    token = ""  # 占位符，后台任务成功后通过 header_refs 自动更新
                # 注意：内网 MCP 服务使用 access_token 作为 header 名，不是 Authorization
                headers['access_token'] = token
                
                # 注册 headers dict 引用到 token manager，确保 token 刷新时自动同步
                token_manager.register_header_dict(headers, key='access_token')
                
                print(f"✓ 使用 OAuth2 token 认证: {server_name}")
                
            elif auth_type == 'static' or not auth_type:
                # 静态认证（DashScope API Key）
                if not settings.DASHSCOPE_API_KEY:
                    # 如果没有配置 DashScope key 且是静态认证，跳过此检查（允许内网服务）
                    if 'Authorization' not in headers:
                        print(f"⚠️  警告: {server_name} 未配置认证信息")
                else:
                    # 替换配置中的环境变量
                    processed_headers = {}
                    for key, value in headers.items():
                        if isinstance(value, str) and '${DASHSCOPE_API_KEY}' in value:
                            processed_headers[key] = value.replace('${DASHSCOPE_API_KEY}', settings.DASHSCOPE_API_KEY)
                        else:
                            processed_headers[key] = value
                    headers = processed_headers
            
            # 获取传输类型
            transport_type = server_config.get('type', 'sse').lower()
            
            # 根据类型处理 URL
            base_url = server_config.get('baseUrl', '')
            
            # 根据传输类型设置
            if transport_type.lower() in ['streamable_http', 'streamablehttp', 'streamablehttps']:
                # StreamableHTTP 类型
                transport = "streamable_http"
                # 如果 URL 以 /sse 结尾，替换为 /mcp；如果已经是 /mcp 就保持不变
                if base_url.endswith('/sse'):
                    mcp_url = base_url[:-4] + '/mcp'
                else:
                    mcp_url = base_url
            else:
                # SSE 类型（默认）
                transport = "sse"
                mcp_url = base_url
            
            print(f"📡 Creating HttpStatelessClient for '{server_name}' (transport: {transport}, url: {mcp_url}, auth: {auth_type})...")
            
            # 使用 Stateless 客户端
            client = HttpStatelessClient(
                name=server_name,
                transport=transport,
                url=mcp_url,
                headers=headers,  # 使用处理后的 headers（包含 access_token 或 DashScope API Key）
                timeout=30,
                sse_read_timeout=300,
            )

            try:
                # Stateless 客户端不需要 connect，直接存储
                self.clients[server_name] = client
                
                # 若为 OAuth2，尝试直接注册 client 内部的 headers 对象到 token manager
                # 处理 HttpStatelessClient 可能复制 headers dict 的情况
                if _oauth2_token_manager is not None:
                    try:
                        # 尝试 client.headers 属性（直接引用客户端内部 headers）
                        client_internal_headers = (
                            getattr(client, 'headers', None) or
                            getattr(client, '_headers', None)
                        )
                        if (client_internal_headers is not None
                                and isinstance(client_internal_headers, dict)
                                and client_internal_headers is not headers):
                            token_manager.register_header_dict(client_internal_headers, 'access_token')
                            logger.info(f"[ToolService] 已注册 client 内部 headers (id={id(client_internal_headers)}) 到 token manager")
                    except Exception as _e:
                        logger.debug(f"[ToolService] 无法获取 client 内部 headers: {_e}")
                
                # 注册到工具箱
                await self.toolkit.register_mcp_client(
                    mcp_client=client,
                    enable_funcs=None,  # 启用所有函数
                )
                
                # 验证注册的工具
                tools = self.toolkit.get_json_schemas()
                print(f"✓ Registered MCP client '{server_name}' with {len(tools)} total tools")

                return client
            except Exception as e:
                print(f"✗ Error during MCP client registration: {e}")
                import traceback
                traceback.print_exc()
                raise Exception(f"Failed to register MCP client '{server_name}': {str(e)}") from e

    async def close_all_clients(self):
        """
        关闭所有 MCP 客户端
        注意：Stateless 客户端不需要显式关闭
        """
        async with self._client_lock:
            # Stateless 客户端不需要关闭操作
            self.clients.clear()

    def get_toolkit(self) -> Toolkit:
        """获取工具箱实例"""
        return self.toolkit

    def register_entity_recognition_tool(self, entity_tool) -> None:
        """注册实体识别工具到本地工具注册表"""
        tool_name = getattr(entity_tool, "name", "entity_recognition")
        self._local_tools_registry[tool_name] = {
            "func": entity_tool.execute if hasattr(entity_tool, "execute") else entity_tool,
            "description": getattr(entity_tool, "description", "实体识别工具"),
            "metadata": {"type": "local", "source": "entity_recognition"},
            "instance": entity_tool,
        }
        print(f"✓ Registered local tool: {tool_name}")

    async def register_agent_skills(self, skill_dirs: list[str]) -> None:
        """
        注册 Agent Skills
        
        Args:
            skill_dirs: skill 目录路径列表，每个目录必须包含 SKILL.md 文件
        
        注意：
            - 每个 skill 目录必须包含 SKILL.md 文件
            - SKILL.md 必须包含 YAML frontmatter（name 和 description）
            - Agent 需要配备文件读取或 shell 命令工具来访问 SKILL.md 文件
        """
        for skill_dir in skill_dirs:
            # 检查是否已注册
            if skill_dir in self._registered_skills:
                print(f"✓ Skill '{skill_dir}' already registered, skipping...")
                continue
            
            # 检查目录是否存在
            if not os.path.exists(skill_dir):
                print(f"✗ Warning: Skill directory '{skill_dir}' does not exist")
                continue
            
            # 检查 SKILL.md 是否存在
            skill_md = os.path.join(skill_dir, "SKILL.md")
            if not os.path.exists(skill_md):
                print(f"✗ Warning: SKILL.md not found in '{skill_dir}'")
                continue
            
            try:
                # 注册 skill（先检查名字是否已在 toolkit 中，防止重复注册）
                import frontmatter as _fm
                with open(skill_md, "r", encoding="utf-8") as _f:
                    _post = _fm.load(_f)
                skill_name = _post.get("name")
                if skill_name and skill_name in self.toolkit.skills:
                    print(f"✓ Skill name '{skill_name}' already in global toolkit, skipping...")
                    self._registered_skills.add(skill_dir)
                    continue
                self.toolkit.register_agent_skill(skill_dir)
                self._registered_skills.add(skill_dir)
                print(f"✓ Registered agent skill from: {skill_dir}")
            except Exception as e:
                print(f"✗ Error registering skill from '{skill_dir}': {e}")
                import traceback
                traceback.print_exc()
    
    def get_agent_skill_prompt(self) -> str:
        """
        获取所有已注册 agent skills 的提示词
        该提示词应该附加到 agent 的系统提示词中
        """
        return self.toolkit.get_agent_skill_prompt()
    
    def list_registered_tools(self) -> dict:
        """列出所有已注册的工具和 skills"""
        mcp_tools = self.toolkit.get_json_schemas()
        skill_prompt = self.get_agent_skill_prompt()
        
        return {
            "mcp_tools": [
                {
                    "name": tool["function"]["name"],
                    "description": tool["function"]["description"],
                }
                for tool in mcp_tools
            ],
            "skills": list(self._registered_skills),
            "total_mcp_tools": len(mcp_tools),
            "total_skills": len(self._registered_skills),
        }

    # ------------------------------------------------------------------
    # Agent Registry（基于配置文件的 per-agent 绑定）
    # ------------------------------------------------------------------

    async def build_agent_registry(self, config_loader: ConfigLoader, agent_pool=None) -> None:
        """
        根据 ConfigLoader 解析出的配置，为每个 Agent 构建注册表，并预创建 AgentTemplate 存入 AgentPool。

        **预创建架构**：
        - 注册 Skill 元数据到 SkillBox（含完整提示词缓存）
        - 将所有 Skill 的 MCP 工具预加载到每个 Agent 的专属 Toolkit（启动时一次性完成）
        - 构建完整系统提示词（基础 + 所有 Skill 提示词）
        - 创建 AgentTemplate 注册到 AgentPool，请求时直接 new_instance()，零 MCP 网络开销

        调用时机：服务启动时，在 register_mcp_from_configs 之后调用。

        Args:
            config_loader: 已调用过 load() 的 ConfigLoader 实例
            agent_pool: AgentPool 实例，不传则使用全局单例
        """
        from src.executor.agent_pool import get_agent_pool
        from src.executor.agent_factory import AgentFactory
        from agentscope.agent import ReActAgent
        from src.app.config import settings

        if agent_pool is None:
            agent_pool = get_agent_pool()

        print("\n🔗 Building agent registry (pre-loading mode)...")

        # Step 0: 发现本地 Python 工具
        print(f"  🔧 Discovering local Python tools...")
        self.discover_local_tools()

        # Step 1: 收集所有 Agent 引用的 skills（去重）
        referenced_skills = set()
        for agent_cfg in config_loader.agent_configs.values():
            referenced_skills.update(agent_cfg.skills)
        
        # Step 2: 只注册被引用的 Skill 元数据到 SkillBox
        print(f"  📦 Registering skill metadata to SkillBox (referenced by agents)...")
        for skill_name in referenced_skills:
            skill_cfg = config_loader.skill_configs.get(skill_name)
            if skill_cfg is None:
                logger.warning(
                    f"[ToolService] Skill '{skill_name}' is referenced by agent but not defined in skill-config.yml"
                )
                continue
            
            # 根据来源类型选择注册方式
            if skill_cfg.source == "script" and skill_cfg.script_path:
                # 脚本类型 Skill
                script_abs_path = self._resolve_skill_script_path(
                    skill_cfg.script_path, 
                    config_loader._skills_base_dir
                )
                if script_abs_path:
                    self.skill_box.register_metadata_from_script(
                        script_path=script_abs_path,
                        mcp_tools=skill_cfg.mcp_tools,
                        local_tools=getattr(skill_cfg, 'local_tools', []),
                    )
                    print(f"    ✓ Registered script skill: {skill_name} ({skill_cfg.script_path})")
                else:
                    logger.warning(
                        f"[ToolService] Script not found: {skill_cfg.script_path}"
                    )
            else:
                # 目录类型 Skill（默认）
                skill_abs_dir = config_loader.get_skill_abs_dir(skill_name)
                if skill_abs_dir:
                    self.skill_box.register_metadata_from_dir(
                        skill_dir=skill_abs_dir,
                        mcp_tools=skill_cfg.mcp_tools,
                    )
                    print(f"    ✓ Registered dir skill: {skill_name}")
                else:
                    logger.warning(
                        f"[ToolService] Skill directory not found: {skill_name}"
                    )
        print(f"  ✓ SkillBox: {len(self.skill_box)} skills registered (from {len(referenced_skills)} referenced)")

        # Step 2: 为每个 Agent 预构建完整 Toolkit + 系统提示词，然后创建 AgentTemplate
        for agent_name, agent_cfg in config_loader.agent_configs.items():
            agent_toolkit = Toolkit()
            registered_mcp_names = []
            registered_skill_mcp_names = []

            # 注册 extra_mcp_tools
            for mcp_name in agent_cfg.extra_mcp_tools:
                client = self.clients.get(mcp_name)
                if client is None:
                    logger.warning(
                        f"[ToolService] Agent '{agent_name}': extra MCP '{mcp_name}' not available, skipped."
                    )
                    continue
                try:
                    await agent_toolkit.register_mcp_client(mcp_client=client, enable_funcs=None)
                    registered_mcp_names.append(mcp_name)
                except Exception as e:
                    logger.warning(
                        f"[ToolService] Agent '{agent_name}': failed to add extra MCP '{mcp_name}': {e}"
                    )

            # 注册 extra_local_tools（如果配置中定义了）
            extra_local = getattr(agent_cfg, 'extra_local_tools', None)
            if extra_local:
                extra_local_registered = self.register_local_tools_to_toolkit(
                    agent_toolkit, extra_local
                )
                if extra_local_registered > 0:
                    print(f"    ✓ Agent '{agent_name}': registered {extra_local_registered} extra local tools")

            # 预加载所有 Skill 的 MCP 工具，收集 Skill 提示词
            skill_prompts = []
            for skill_name in agent_cfg.skills:
                skill_metadata = self.skill_box.get_metadata(skill_name)
                if skill_metadata is None:
                    logger.warning(f"[ToolService] Skill '{skill_name}' not found in SkillBox, skipped.")
                    continue

                for mcp_name in skill_metadata.mcp_tools:
                    if mcp_name in registered_skill_mcp_names:
                        continue  # 已注册过（多个 Skill 共享同一 MCP），跳过
                    client = self.clients.get(mcp_name)
                    if client is None:
                        logger.warning(
                            f"[ToolService] Skill '{skill_name}': MCP '{mcp_name}' not available, skipped."
                        )
                        continue
                    try:
                        await agent_toolkit.register_mcp_client(mcp_client=client, enable_funcs=None)
                        registered_skill_mcp_names.append(mcp_name)
                    except Exception as e:
                        logger.warning(
                            f"[ToolService] Agent '{agent_name}': skill '{skill_name}' failed MCP '{mcp_name}': {e}"
                        )

                # 预缓存 Skill 提示词（调用 get_skill_prompt 触发内部缓存）
                skill_prompt = self.skill_box.get_skill_prompt(skill_name)
                if skill_prompt:
                    skill_prompts.append(f"=== {skill_name} ===\n{skill_prompt}")

                # 注册 Skill 绑定的本地 Python 工具
                skill_cfg = config_loader.skill_configs.get(skill_name)
                skill_local_tools = getattr(skill_cfg, 'local_tools', None) if skill_cfg else None
                if skill_local_tools:
                    local_registered = self.register_local_tools_to_toolkit(
                        agent_toolkit, skill_local_tools
                    )
                    if local_registered > 0:
                        print(f"    ✓ Agent '{agent_name}': registered {local_registered} local tools for skill '{skill_name}'")

            # 构建完整系统提示词
            if agent_cfg.system_prompt:
                base_sys_prompt = agent_cfg.system_prompt
            else:
                # 使用默认提示词
                current_time = datetime.now().strftime("%Y-%m-%d %H:%M")
                base_sys_prompt = f"""你是一个专业、友善的AI助手。请用中文回答用户的问题，提供准确、有用的信息。

当前时间: {current_time}

重要指令：每次回答用户问题前，你必须：
1. 判断是否需要调用skill获取最新数据
2. 即使对话历史中有相关数据，也要确认数据时效性，必要时重新查询
3. 不要依赖历史记忆中的数据，主动使用工具获取实时信息
4. 每次涉及具体数据类问题，都要调用对应skill"""
            
            full_sys_prompt = base_sys_prompt
            if skill_prompts:
                full_sys_prompt = base_sys_prompt + "\n\n" + "\n\n".join(skill_prompts)

            # 写入内部注册表（供 get_agent_toolkit / get_agent_sys_prompt 访问）
            self._agent_registry[agent_name] = {
                "toolkit": agent_toolkit,
                "sys_prompt": full_sys_prompt,
                "sys_prompt_base": base_sys_prompt,
                "skill_names": agent_cfg.skills,
                "agent_config": agent_cfg,
            }

            # 创建 AgentFactory 并注册到 AgentPool
            factory = AgentFactory(
                name=agent_name,
                description=agent_cfg.description if hasattr(agent_cfg, "description") else "",
                creator=lambda _sys=full_sys_prompt, _tk=agent_toolkit, _m=settings.DASHSCOPE_MODEL, _k=settings.DASHSCOPE_API_KEY, _b=settings.DASHSCOPE_BASE_URL: ReActAgent(
                    name=agent_name,
                    sys_prompt=_sys,
                    model_config_name="default",
                    tools=_tk,
                ),
            )
            agent_pool.register(factory)

            tool_count = len(agent_toolkit.get_json_schemas())
            print(
                f"  ✓ Agent '{agent_name}': "
                f"skills={agent_cfg.skills}, "
                f"skill_mcp={registered_skill_mcp_names}, "
                f"total_tools={tool_count} → AgentPool ✓"
            )

        print(f"✓ Agent registry built: {list(self._agent_registry.keys())}")
        print(f"  AgentPool factories: {agent_pool.get_names()}")
        print(f"  Note: All Skill MCP tools are pre-loaded; requests reuse AgentPool factories\n")

    async def get_skill_toolkit(self, skill_name: str) -> Optional[Toolkit]:
        """
        按需获取指定 Skill 的 MCP 工具集（懒加载）
        
        Args:
            skill_name: Skill 名称（如 "valuation_analysis"）
            
        Returns:
            包含该 Skill 所需 MCP 工具的 Toolkit，失败返回 None
        """
        return await self.skill_box.get_skill_toolkit(skill_name, self.clients)
    
    def get_skill_prompt(self, skill_name: str) -> str:
        """
        按需获取指定 Skill 的完整提示词（懒加载）
        
        Args:
            skill_name: Skill 名称
            
        Returns:
            SKILL.md 的完整内容（去除 frontmatter）
        """
        return self.skill_box.get_skill_prompt(skill_name)
    
    def get_skill_metadata_summary(self) -> str:
        """
        获取所有 Skill 的简要描述（用于 Agent 系统提示词）
        """
        return self.skill_box.get_metadata_summary()
    
    def list_skills(self) -> dict:
        """
        列出所有已注册的 Skill 及其加载状态
        """
        return self.skill_box.list_skills()

    def get_agent_toolkit(self, agent_name: str) -> Optional[Toolkit]:
        """
        获取指定 Agent 的专属 Toolkit（已根据配置过滤好的 MCP + Skills）。

        若 agent_name 未在注册表中，回退到全局 toolkit。
        """
        entry = self._agent_registry.get(agent_name)
        if entry:
            return entry["toolkit"]
        logger.warning(
            f"[ToolService] Agent '{agent_name}' not in registry, falling back to global toolkit."
        )
        return self.toolkit

    def get_agent_sys_prompt(self, agent_name: str) -> str:
        """获取指定 Agent 在配置文件中定义的额外系统提示词（空字符串表示使用默认值）"""
        entry = self._agent_registry.get(agent_name)
        return entry["sys_prompt"] if entry else ""

    def get_agent_config(self, agent_name: str) -> Optional[AgentConfig]:
        """获取指定 Agent 的完整配置对象"""
        entry = self._agent_registry.get(agent_name)
        return entry["agent_config"] if entry else None

    def list_agent_registry(self) -> dict:
        """列出所有已注册 Agent 的摘要信息（调试用）"""
        result = {}
        for name, entry in self._agent_registry.items():
            toolkit: Toolkit = entry["toolkit"]
            result[name] = {
                "skills": entry.get("skill_names", []),  # 懒加载模式：只记录名称
                "extra_mcp_tools_count": len(toolkit.get_json_schemas()),
                "sys_prompt_length": len(entry["sys_prompt"]),
            }
        return result


# 全局工具服务实例
_tool_service: Optional[ToolService] = None


async def get_tool_service() -> ToolService:
    """获取全局工具服务实例"""
    global _tool_service
    if _tool_service is None:
        _tool_service = ToolService()
    return _tool_service


# 向后兼容的别名
async def get_mcp_service() -> ToolService:
    """获取 MCP 服务实例（向后兼容别名）"""
    return await get_tool_service()
