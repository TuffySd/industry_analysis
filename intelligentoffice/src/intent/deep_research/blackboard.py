from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

from .models import EvidenceItem, EvidencePool, ResearchPlan, ResearchStatus


@dataclass
class SharedBlackboard:
    """DeepResearch 共享黑板，用于在多角色之间同步状态。

    - research_plan: 当前研究大纲及执行进度
    - evidence_pool: 所有已收集的证据项
    - knowledge_graph: 临时实体/关系图，可用于后续关联分析
    - short_term_logs: 当前迭代/子任务相关的日志
    - long_term_facts: 已确认的长期事实陈述
    - trace: 完整研究轨迹，便于合规审计
    """

    research_plan: Optional[ResearchPlan] = None
    evidence_pool: EvidencePool = field(default_factory=EvidencePool)
    knowledge_graph: Dict[str, Any] = field(default_factory=dict)
    short_term_logs: List[str] = field(default_factory=list)
    long_term_facts: List[str] = field(default_factory=list)
    trace: List[Dict[str, Any]] = field(default_factory=list)

    def init_plan(self, topic: str, key_questions: Optional[List[str]] = None) -> ResearchPlan:
        """初始化研究计划并写入黑板。"""
        plan = ResearchPlan(
            topic=topic,
            key_questions=key_questions or [],
            status=ResearchStatus.ONGOING,
        )
        # 初始下一步查询默认从主题本身开始
        if not plan.next_queries:
            plan.next_queries.append(topic)
        self.research_plan = plan
        self._append_trace("init_plan", {"topic": topic, "key_questions": key_questions or []})
        return plan

    def update_plan(self, plan: ResearchPlan) -> None:
        """更新当前研究计划。"""
        self.research_plan = plan
        self._append_trace(
            "update_plan",
            {
                "status": plan.status.value,
                "completed_steps": list(plan.completed_steps),
                "next_queries": list(plan.next_queries),
                "coverage_rate": plan.coverage_rate,
            },
        )

    def append_evidence(self, evidence: EvidenceItem) -> None:
        """向证据池追加一条证据，并记录轨迹。"""
        self.evidence_pool.add(evidence)
        self._append_trace(
            "append_evidence",
            {
                "evidence_id": evidence.id,
                "source_url": evidence.source_url,
                "tags": list(evidence.tags),
                "credibility_score": evidence.credibility_score,
            },
        )

    def append_log(self, message: str) -> None:
        """追加一条短期日志。"""
        timestamp = datetime.now().isoformat(timespec="seconds")
        entry = f"[{timestamp}] {message}"
        self.short_term_logs.append(entry)
        self._append_trace("log", {"message": message})

    def promote_fact(self, fact: str) -> None:
        """将已经验证过的信息提升为长期事实。"""
        if fact not in self.long_term_facts:
            self.long_term_facts.append(fact)
            self._append_trace("promote_fact", {"fact": fact})

    def summarize_evidence(self, max_items: int = 10) -> str:
        """对当前证据池做一个简要文本摘要，供 Planner/Writer 使用。

        这里不调用 LLM，仅做结构化拼接，真实总结由上层 Agent 完成。
        """
        if not self.evidence_pool.items:
            return "当前尚未收集到任何证据。"

        lines: List[str] = []
        top_items = self.evidence_pool.get_top_credible(max_items)
        for idx, item in enumerate(top_items, start=1):
            line = (
                f"[{idx}] 标题: {item.source_title} | URL: {item.source_url} | "
                f"可信度: {item.credibility_score:.2f} | 标签: {','.join(item.tags) if item.tags else '-'}"
            )
            lines.append(line)
        return "\n".join(lines)

    def get_research_trace(self) -> List[Dict[str, Any]]:
        """返回研究轨迹的浅拷贝。"""
        return list(self.trace)

    def _append_trace(self, event: str, payload: Dict[str, Any]) -> None:
        """内部方法：记录一次轨迹事件。"""
        self.trace.append(
            {
                "time": datetime.now().isoformat(timespec="seconds"),
                "event": event,
                "payload": payload,
            }
        )
