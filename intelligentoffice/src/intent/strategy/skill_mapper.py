"""
SkillMapper - 基于 intent_skill_mapping.json 的意图 → Skill 映射器

职责仅限：意图类型 → 主 skill + 全部 skill 列表 + 意图中文名。

SKILL.md 内容的注入由 AgentScope ReActAgent 在每轮推理时通过
`toolkit.get_agent_skill_prompt()` 自动完成（前提是上游已经调用过
`toolkit.register_agent_skill(skill_dir)` 注册过对应 skill 目录）。
本 mapper 不再生成 execution_hint，避免与该机制重复注入。

核心逻辑：
  1. 启动时加载 intent_skill_mapping.json
  2. 根据意图类型（含前缀回退）查找对应 skill 列表
  3. 取 strategy_priority.core 中第一个非 multi_skill_* 作为 primary skill
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, Optional


# intent_skill_mapping.json 的路径（相对于本文件）
_MAPPING_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
    "tools", "skills", "intent_skill_mapping.json",
)


class SkillMapper:
    """意图 → Skill 映射器（纯映射，不生成 prompt）"""

    def __init__(self, mapping_file: Optional[str] = None):
        self._mapping_file = mapping_file or _MAPPING_FILE
        # intent_type → mapping entry
        self._mappings: Dict[str, Dict] = {}
        # skill_name → skill definition
        self._skill_defs: Dict[str, Dict] = {}
        self._load()

    def _load(self) -> None:
        """加载映射配置文件"""
        try:
            with open(self._mapping_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            for entry in data.get("mappings", []):
                intent_type = entry.get("intent_type", "")
                if intent_type:
                    self._mappings[intent_type] = entry
            self._skill_defs = data.get("skill_definitions", {})
        except Exception as e:
            logging.getLogger(__name__).error(
                f"[SkillMapper] Failed to load mapping file: {e}"
            )

    def map(
        self,
        intent_type: str,
        stock_code: str = "",
        stock_name: str = "",
        stocks: Optional[List[Dict]] = None,
    ) -> Optional[Dict[str, Any]]:
        """根据意图类型查找 Skill 映射。

        支持前缀回退：
          DIAGNOSIS.VALUATION.HISTORY → DIAGNOSIS.VALUATION → DIAGNOSIS

        Args:
            intent_type: 意图类型，如 "BASE.KNOWLEDGE_QA"
            stock_code/stock_name/stocks: 历史遗留参数（已不再使用，保留仅作向后兼容）

        Returns:
            {
                "skill":       "knowledge_qa",         # 主 skill
                "skills":      ["knowledge_qa", ...],  # 全部 skill 列表（含 multi_skill_*）
                "intent_type": "BASE.KNOWLEDGE_QA",
                "intent_name": "知识问答",
            }
            或 None（无匹配）
        """
        entry = self._find_entry(intent_type)
        if entry is None:
            return None

        skills: List[str] = entry.get("skills", [])
        core_skills: List[str] = entry.get("strategy_priority", {}).get("core", [])

        # 主 skill：core 中第一个非 multi_skill_*；其次 core[0]；最后 skills[0]
        primary_skill = next(
            (s for s in core_skills if not s.startswith("multi_skill")),
            None,
        )
        if primary_skill is None:
            primary_skill = core_skills[0] if core_skills else (skills[0] if skills else None)
        if not primary_skill:
            return None

        return {
            "skill": primary_skill,
            "skills": skills,
            "intent_type": entry.get("intent_type", intent_type),
            "intent_name": entry.get("intent_name", intent_type),
        }

    def _find_entry(self, intent_type: str) -> Optional[Dict]:
        """精确匹配 + 前缀回退"""
        if intent_type in self._mappings:
            return self._mappings[intent_type]

        parts = intent_type.split(".")
        while len(parts) > 1:
            parts.pop()
            candidate = ".".join(parts)
            if candidate in self._mappings:
                return self._mappings[candidate]

        return None

    def list_intents(self) -> List[str]:
        """列出所有已注册的意图类型"""
        return list(self._mappings.keys())

    def get_all_skills(self) -> List[str]:
        """获取所有可用的单个分析 Skill 名称列表（排除 multi_skill_*）"""
        all_skills: set[str] = set()

        for entry in self._mappings.values():
            for skill in entry.get("skills", []):
                if not skill.startswith("multi_skill"):
                    all_skills.add(skill)

        for skill_name in self._skill_defs:
            if not skill_name.startswith("multi_skill"):
                all_skills.add(skill_name)

        return sorted(all_skills)

    def map_all_skills(
        self,
        stock_code: str = "",
        stock_name: str = "",
        stocks: Optional[List[Dict]] = None,
    ) -> Dict[str, Any]:
        """返回所有 Skill 的映射结果（用于意图识别关闭时加载所有 Skill）"""
        all_skills = self.get_all_skills()
        return {
            "skill": all_skills[0] if all_skills else "",
            "skills": all_skills,
            "intent_type": "ALL_SKILLS",
            "intent_name": "全技能分析",
        }


# ── 全局单例 ────────────────────────────────────────────────────
_skill_mapper: Optional[SkillMapper] = None


def get_skill_mapper() -> SkillMapper:
    """获取 SkillMapper 单例"""
    global _skill_mapper
    if _skill_mapper is None:
        _skill_mapper = SkillMapper()
    return _skill_mapper
