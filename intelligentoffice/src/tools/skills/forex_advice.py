from __future__ import annotations

from typing import Any, Dict

from .base_skill import Skill


class ForexAdviceSkill(Skill):
    """外汇换汇建议 Skill

    结合策略输出，负责将结构化决策结果转成对话友好的文字说明。
    在真实场景中，可以被 PathPlanner 选中后，由上层Agent调用。
    """

    def __init__(self) -> None:
        super().__init__(
            name="ForexAdviceSkill",
            description="根据外汇分析策略结果，为用户生成换汇建议说明",
        )

    async def perform(self, context: Dict[str, Any]) -> Dict[str, Any]:
        # 约定 context 中包含 strategy_result
        strategy_result = context.get("strategy_result", {})
        decision = strategy_result.get("decision", "GENERAL")
        rationale = strategy_result.get("rationale", [])

        # 简单将决策拼成人类可读文本
        if decision == "FAST":
            summary = "综合评估后，当前更倾向于尽快完成换汇，以锁定现有成本。"
        elif decision == "SPLIT":
            summary = "综合评估后，更适合采取分批换汇策略，以平滑未来汇率波动风险。"
        else:
            summary = "暂未形成具体换汇结论，建议先梳理清楚具体用途与风险偏好。"

        detail_text = "\n".join(str(r) for r in rationale)

        return {
            "skill": self.name,
            "summary": summary,
            "detail": detail_text,
            "raw_strategy": strategy_result,
        }
