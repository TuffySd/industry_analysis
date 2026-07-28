"""
策略模块

使用 intent_skill_mapping.json 作为意图→Skill 映射策略。
"""

from .skill_mapper import SkillMapper, get_skill_mapper

__all__ = [
    "SkillMapper",
    "get_skill_mapper",
]
