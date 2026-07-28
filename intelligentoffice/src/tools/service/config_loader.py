"""
配置加载器

加载并解析 skill-config.yml 和 agent-config.yml，
输出内存中的 SkillConfig / AgentConfig 数据结构，
供 ToolService.build_agent_registry() 使用。
"""
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional
import yaml
import logging

logger = logging.getLogger(__name__)


# ===== 数据结构 =====

@dataclass
class SkillConfig:
    """单个 Skill 的配置"""
    name: str                                # 与 SKILL.md frontmatter 的 name 一致
    description: str                         # 触发描述
    skill_dir: str                           # 相对 skills/ 的子目录名（也是绝对路径，加载后填充）
    mcp_tools: List[str] = field(default_factory=list)  # 该 skill 依赖的 MCP 客户端 key 列表
    local_tools: List[str] = field(default_factory=list)  # 该 skill 依赖的本地工具 key 列表（见 local_tools/registry.py）
    source: str = ""


@dataclass
class AgentConfig:
    """单个 Agent 的配置"""
    name: str                                # Agent 唯一名称
    description: str                         # 路由层用来选择 Agent 的描述
    system_prompt: str = ""                  # 额外的系统提示词（追加在基础提示词之后）
    skills: List[str] = field(default_factory=list)      # 绑定的 skill name 列表
    extra_mcp_tools: List[str] = field(default_factory=list)  # 超出 skill 外额外绑定的 MCP 工具


# ===== 加载器 =====

class ConfigLoader:
    """
    从 tools 目录下的 YAML 配置文件加载 Skill / Agent 配置。

    文件路径约定（相对于 tools/ 目录）：
        skill-config.yml  → Skill 与 MCP 工具的绑定关系
        agent-config.yml  → Agent 与 Skill 的绑定关系
    """

    SKILL_CONFIG_FILENAME = "skill-config.yml"
    AGENT_CONFIG_FILENAME = "agent-config.yml"

    def __init__(self, tools_dir: str):
        """
        Args:
            tools_dir: tools 目录的绝对路径（即 backend/src/tools/）
        """
        self._tools_dir = tools_dir
        self._skills_base_dir = os.path.join(tools_dir, "skills")

        # 加载完成后填充
        self.skill_configs: Dict[str, SkillConfig] = {}   # skill_name → SkillConfig
        self.agent_configs: Dict[str, AgentConfig] = {}   # agent_name → AgentConfig

    # ------------------------------------------------------------------
    # 公开接口
    # ------------------------------------------------------------------

    def load(self) -> None:
        """加载两个配置文件，结果写入 skill_configs / agent_configs。"""
        self._load_skill_config()
        self._load_agent_config()
        self._validate()
        logger.info(
            f"[ConfigLoader] Loaded {len(self.skill_configs)} skills, "
            f"{len(self.agent_configs)} agents."
        )

    def get_skill(self, skill_name: str) -> Optional[SkillConfig]:
        return self.skill_configs.get(skill_name)

    def get_agent(self, agent_name: str) -> Optional[AgentConfig]:
        return self.agent_configs.get(agent_name)

    def get_skill_abs_dir(self, skill_name: str) -> Optional[str]:
        """返回指定 skill 的 SKILL.md 所在目录的绝对路径"""
        cfg = self.skill_configs.get(skill_name)
        if cfg is None:
            return None
        return os.path.join(self._skills_base_dir, cfg.skill_dir)

    # ------------------------------------------------------------------
    # 私有实现
    # ------------------------------------------------------------------

    def _load_skill_config(self) -> None:
        path = os.path.join(self._tools_dir, self.SKILL_CONFIG_FILENAME)
        if not os.path.exists(path):
            logger.warning(f"[ConfigLoader] skill-config.yml not found at: {path}")
            return

        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f)

        skills_raw = (
            raw.get("agentscope", {})
               .get("config", {})
               .get("skills", [])
        ) or []

        for item in skills_raw:
            name = item.get("name", "").strip()
            if not name:
                logger.warning(f"[ConfigLoader] Skipping skill entry without name: {item}")
                continue

            cfg = SkillConfig(
                name=name,
                description=item.get("description", "").strip(),
                skill_dir=item.get("skill_dir", name).strip(),
                mcp_tools=[t.strip() for t in (item.get("mcp_tools") or [])],
                local_tools=[t.strip() for t in (item.get("local_tools") or [])],
                source=item.get("source", "").strip(),
            )
            self.skill_configs[name] = cfg
            logger.debug(
                f"[ConfigLoader] Loaded skill: {name} "
                f"(local_tools={cfg.local_tools}, mcp_tools={cfg.mcp_tools})"
            )

    def _load_agent_config(self) -> None:
        path = os.path.join(self._tools_dir, self.AGENT_CONFIG_FILENAME)
        if not os.path.exists(path):
            logger.warning(f"[ConfigLoader] agent-config.yml not found at: {path}")
            return

        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f)

        agents_raw = (
            raw.get("agentscope", {})
               .get("config", {})
               .get("agents", [])
        ) or []

        for item in agents_raw:
            name = item.get("name", "").strip()
            if not name:
                logger.warning(f"[ConfigLoader] Skipping agent entry without name: {item}")
                continue

            cfg = AgentConfig(
                name=name,
                description=item.get("description", "").strip(),
                system_prompt=(item.get("system_prompt") or "").strip(),
                skills=[s.strip() for s in (item.get("skills") or [])],
                extra_mcp_tools=[t.strip() for t in (item.get("extra_mcp_tools") or [])],
            )
            self.agent_configs[name] = cfg
            logger.debug(
                f"[ConfigLoader] Loaded agent: {name} "
                f"(skills={cfg.skills}, extra_mcp={cfg.extra_mcp_tools})"
            )

    def _validate(self) -> None:
        """检查 agent-config 中引用的 skill 是否都已在 skill-config 中定义"""
        for agent_name, agent_cfg in self.agent_configs.items():
            for skill_name in agent_cfg.skills:
                if skill_name not in self.skill_configs:
                    logger.warning(
                        f"[ConfigLoader] Agent '{agent_name}' references undefined skill "
                        f"'{skill_name}'. Available: {list(self.skill_configs.keys())}"
                    )
