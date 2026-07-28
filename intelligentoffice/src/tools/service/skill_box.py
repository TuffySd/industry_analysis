"""
SkillBox - Skill 懒加载管理器

启动时只加载 Skill 元数据（名称、描述、触发条件），
运行时根据意图识别结果按需加载对应 Skill 的 MCP 工具，
避免提示词过长导致性能下降。
"""
import os
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any

import frontmatter
from agentscope.tool import Toolkit

logger = logging.getLogger(__name__)


@dataclass
class SkillMetadata:
    """Skill 元数据 - 轻量级描述符，启动时加载"""
    name: str
    description: str
    skill_dir: str
    mcp_tools: List[str] = field(default_factory=list)
    trigger_keywords: List[str] = field(default_factory=list)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "skill_dir": self.skill_dir,
            "mcp_tools": self.mcp_tools,
            "trigger_keywords": self.trigger_keywords,
        }


class SkillBox:
    """
    Skill 懒加载管理器
    
    设计理念：
    1. 启动时只加载元数据（从 SKILL.md frontmatter），不读取完整内容
    2. 运行时根据意图识别结果按需加载 Skill 对应的 MCP 工具
    3. 缓存已加载的 Toolkit，避免重复加载
    """
    
    def __init__(self):
        # 元数据注册表：skill_name -> SkillMetadata
        self._metadata: Dict[str, SkillMetadata] = {}
        # 已加载的 Toolkit 缓存：skill_name -> Toolkit
        self._loaded_toolkits: Dict[str, Toolkit] = {}
        # 已加载的 Skill 提示词缓存：skill_name -> prompt_content
        self._loaded_prompts: Dict[str, str] = {}
    
    def register_metadata_from_dir(
        self,
        skill_dir: str,
        mcp_tools: Optional[List[str]] = None,
    ) -> Optional[SkillMetadata]:
        """
        从 Skill 目录注册元数据（只读取 frontmatter）
        
        Args:
            skill_dir: Skill 目录的绝对路径（需包含 SKILL.md）
            mcp_tools: 该 Skill 依赖的 MCP 客户端列表（从 skill-config.yml 传入）
            
        Returns:
            注册成功的 SkillMetadata，失败返回 None
        """
        skill_md_path = os.path.join(skill_dir, "SKILL.md")
        if not os.path.exists(skill_md_path):
            logger.warning(f"[SkillBox] SKILL.md not found: {skill_md_path}")
            return None
        
        try:
            # 只读取 frontmatter，不读取完整内容
            with open(skill_md_path, "r", encoding="utf-8") as f:
                post = frontmatter.load(f)
            
            name = post.get("name", "")
            description = post.get("description", "")
            
            if not name:
                logger.warning(f"[SkillBox] Skill name not found in frontmatter: {skill_md_path}")
                return None
            
            # 提取触发关键词（如果 frontmatter 中有定义）
            trigger_keywords = post.get("trigger_keywords", [])
            if isinstance(trigger_keywords, str):
                trigger_keywords = [kw.strip() for kw in trigger_keywords.split(",")]
            
            metadata = SkillMetadata(
                name=name,
                description=description,
                skill_dir=skill_dir,
                mcp_tools=mcp_tools or [],
                trigger_keywords=trigger_keywords,
            )
            
            self._metadata[name] = metadata
            logger.info(f"[SkillBox] Registered metadata: {name} (mcp_tools={mcp_tools})")
            return metadata
            
        except Exception as e:
            logger.error(f"[SkillBox] Failed to register metadata from {skill_dir}: {e}")
            return None
    
    def register_metadata(self, metadata: SkillMetadata) -> None:
        """直接注册已构建的元数据对象"""
        self._metadata[metadata.name] = metadata
        logger.info(f"[SkillBox] Registered metadata: {metadata.name}")
    
    def get_metadata(self, skill_name: str) -> Optional[SkillMetadata]:
        """获取指定 Skill 的元数据"""
        return self._metadata.get(skill_name)
    
    def get_all_metadata(self) -> List[SkillMetadata]:
        """获取所有已注册的元数据列表"""
        return list(self._metadata.values())
    
    def get_metadata_summary(self) -> str:
        """
        获取所有 Skill 的简要描述（用于 Agent 判断调用哪个 Skill）
        
        Returns:
            格式化的 Skill 列表描述
        """
        if not self._metadata:
            return ""
        
        lines = ["## 可用技能列表\n"]
        for meta in self._metadata.values():
            lines.append(f"- **{meta.name}**: {meta.description}")
        return "\n".join(lines)
    
    async def get_skill_toolkit(
        self,
        skill_name: str,
        mcp_clients: Dict[str, Any],
    ) -> Optional[Toolkit]:
        """
        按需加载指定 Skill 的 MCP 工具到独立 Toolkit
        
        Args:
            skill_name: Skill 名称
            mcp_clients: 已连接的 MCP 客户端字典 {client_name: client}
            
        Returns:
            包含该 Skill 所需 MCP 工具的 Toolkit，失败返回 None
        """
        # 检查缓存
        if skill_name in self._loaded_toolkits:
            logger.info(f"[SkillBox] Using cached toolkit for: {skill_name}")
            return self._loaded_toolkits[skill_name]
        
        # 获取元数据
        metadata = self._metadata.get(skill_name)
        if metadata is None:
            logger.warning(f"[SkillBox] Skill not found: {skill_name}")
            return None
        
        # 创建新 Toolkit 并注册所需的 MCP 客户端
        toolkit = Toolkit()
        registered_count = 0
        
        for mcp_name in metadata.mcp_tools:
            client = mcp_clients.get(mcp_name)
            if client is None:
                logger.warning(
                    f"[SkillBox] MCP client '{mcp_name}' not available for skill '{skill_name}'"
                )
                print(f"[SkillBox] ⚠️ MCP '{mcp_name}' 客户端不存在，可用客户端: {list(mcp_clients.keys())}")
                continue
            
            try:
                await toolkit.register_mcp_client(mcp_client=client, enable_funcs=None)
                registered_count += 1
                logger.info(f"[SkillBox] Registered MCP '{mcp_name}' for skill '{skill_name}'")
                print(f"[SkillBox] ✓ MCP '{mcp_name}' 已注册到 '{skill_name}' toolkit")
            except Exception as e:
                logger.error(
                    f"[SkillBox] Failed to register MCP '{mcp_name}' for skill '{skill_name}': {e}"
                )
                print(f"[SkillBox] ✗ MCP '{mcp_name}' 注册失败: {e}")
        
        if registered_count > 0:
            self._loaded_toolkits[skill_name] = toolkit
            tool_names = [s.get('function', {}).get('name', '') for s in toolkit.get_json_schemas()]
            logger.info(
                f"[SkillBox] Loaded toolkit for '{skill_name}': {registered_count} MCP clients, "
                f"{len(tool_names)} tools"
            )
            print(f"[SkillBox] ✓ '{skill_name}' toolkit 加载成功: {registered_count} 个 MCP 客户端, {len(tool_names)} 个工具")
            return toolkit
        else:
            logger.warning(f"[SkillBox] No MCP tools loaded for skill '{skill_name}'")
            print(f"[SkillBox] ⚠️ '{skill_name}' 没有加载到任何 MCP 工具. metadata.mcp_tools={metadata.mcp_tools}, 可用clients={list(mcp_clients.keys())}")
            return None
    
    def get_skill_prompt(self, skill_name: str) -> str:
        """
        按需读取 SKILL.md 完整内容
        
        Args:
            skill_name: Skill 名称
            
        Returns:
            SKILL.md 的完整内容（去除 frontmatter），失败返回空字符串
        """
        # 检查缓存
        if skill_name in self._loaded_prompts:
            return self._loaded_prompts[skill_name]
        
        metadata = self._metadata.get(skill_name)
        if metadata is None:
            logger.warning(f"[SkillBox] Skill not found for prompt: {skill_name}")
            return ""
        
        skill_md_path = os.path.join(metadata.skill_dir, "SKILL.md")
        if not os.path.exists(skill_md_path):
            logger.warning(f"[SkillBox] SKILL.md not found: {skill_md_path}")
            return ""
        
        try:
            with open(skill_md_path, "r", encoding="utf-8") as f:
                post = frontmatter.load(f)
            
            # 返回内容部分（不含 frontmatter）
            content = post.content.strip()
            self._loaded_prompts[skill_name] = content
            logger.info(f"[SkillBox] Loaded prompt for '{skill_name}': {len(content)} chars")
            return content
            
        except Exception as e:
            logger.error(f"[SkillBox] Failed to load prompt for '{skill_name}': {e}")
            return ""
    
    def clear_cache(self, skill_name: Optional[str] = None) -> None:
        """
        清除缓存
        
        Args:
            skill_name: 指定清除某个 Skill 的缓存，None 则清除全部
        """
        if skill_name:
            self._loaded_toolkits.pop(skill_name, None)
            self._loaded_prompts.pop(skill_name, None)
            logger.info(f"[SkillBox] Cleared cache for: {skill_name}")
        else:
            self._loaded_toolkits.clear()
            self._loaded_prompts.clear()
            logger.info("[SkillBox] Cleared all caches")
    
    def list_skills(self) -> Dict[str, Dict]:
        """列出所有已注册的 Skill 及其状态"""
        return {
            name: {
                **meta.to_dict(),
                "toolkit_loaded": name in self._loaded_toolkits,
                "prompt_loaded": name in self._loaded_prompts,
            }
            for name, meta in self._metadata.items()
        }
    
    def __len__(self) -> int:
        return len(self._metadata)
    
    def __contains__(self, skill_name: str) -> bool:
        return skill_name in self._metadata
