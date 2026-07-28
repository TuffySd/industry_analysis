from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Optional

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agentscope.agent import DialogAgent
    from agentscope.message import Msg

from .blackboard import SharedBlackboard
from .models import (
    DeepResearchConfig,
    EvidenceItem,
    EvidencePool,
    ResearchPlan,
    ResearchStatus,
    ResearchTask,
    ResearchTaskType,
)


class DeepResearchOrchestrator:
    """深度研究总控，负责基于多角色 Agent 协调完成研究任务。

    这里实现一个与设计稿对齐的最小可用版本：
    - 负责管理 SharedBlackboard
    - 调用外部注入的 Planner / Searcher / Critic / Writer Agent
    - 实现简单的迭代终止机制
    """

    def __init__(
        self,
        planner: "DialogAgent",
        searcher: "DialogAgent",
        writer: "DialogAgent",
        critic: Optional["DialogAgent"] = None,
        config: Optional[DeepResearchConfig] = None,
    ) -> None:
        self.planner = planner
        self.searcher = searcher
        self.writer = writer
        self.critic = critic
        self.config = config or DeepResearchConfig()

        self.blackboard = SharedBlackboard()
        # 为了简单起见，这里只维护一个递增的迭代计数
        self._iteration = 0

    def run(self, topic: str) -> Dict[str, Any]:
        """执行一次完整的深度研究流程，返回结构化结果。

        注意：本类只负责编排，不直接调用任何外部 HTTP/API 工具，
        搜索/抓取等具体操作由传入的 DialogAgent 内部工具完成。
        """
        from agentscope.message import Msg  # 延迟导入，避免服务启动时加载 agentscope

        plan = self.blackboard.init_plan(topic=topic)
        evidence_pool = self.blackboard.evidence_pool

        while self._should_continue(plan):
            self._iteration += 1
            self.blackboard.append_log(f"开始第 {self._iteration} 轮规划")

            # 1. 调用 Planner 评估当前进展并生成下一步计划
            planner_input = {
                "topic": topic,
                "completed_steps": plan.completed_steps,
                "current_findings": self._summarize_evidence_for_planner(evidence_pool),
            }
            res_planner = self.planner(
                Msg(
                    name="user",
                    content=json.dumps(planner_input, ensure_ascii=False),
                    role="user",
                )
            )

            try:
                planner_output = json.loads(res_planner.content)
            except Exception:
                # 若解析失败，将内容记录到日志并视为没有新的查询
                self.blackboard.append_log(
                    f"Planner 输出无法解析为 JSON: {res_planner.content[:200]}"
                )
                planner_output = {"status": "ongoing", "next_queries": [], "reasoning": ""}

            plan.reasoning = planner_output.get("reasoning", "")
            plan.next_queries = planner_output.get("next_queries", [])
            status_str = planner_output.get("status", "ongoing")
            plan.status = ResearchStatus(status_str) if status_str in ResearchStatus._value2member_map_ else ResearchStatus.ONGOING

            # 这里可以根据关键问题覆盖情况更新 coverage_rate，先留空实现

            if plan.status == ResearchStatus.FINISHED or not plan.next_queries:
                self.blackboard.update_plan(plan)
                break

            self.blackboard.update_plan(plan)

            # 2. 对 Planner 给出的查询逐个调用 Searcher
            for query in plan.next_queries:
                task_id = str(uuid.uuid4())
                task = ResearchTask(
                    id=task_id,
                    type=ResearchTaskType.SEARCH,
                    query=query,
                )
                plan.tasks.append(task)
                self.blackboard.append_log(f"执行搜索任务: {query}")

                res_search = self.searcher(
                    Msg(name="user", content=query, role="user")
                )
                task.result = res_search.content
                task.status = ResearchStatus.FINISHED

                # 将搜索结果封装为 EvidenceItem 放入证据池
                evidence = EvidenceItem(
                    id=task_id,
                    source_url="",  # 具体 URL 由 Searcher Agent 在文本中说明
                    source_title=f"Search result for: {query}",
                    content=res_search.content,
                    credibility_score=0.5,
                    tags=["search"],
                    related_queries=[query],
                )
                self.blackboard.append_evidence(evidence)

            # 3. 可选：调用 Critic 对证据进行质量评估
            if self.critic is not None and len(evidence_pool.items) >= 2:
                a, b = evidence_pool.items[-2], evidence_pool.items[-1]
                critic_input = {
                    "source_a_content": a.content,
                    "source_b_content": b.content,
                }
                res_critic = self.critic(
                    Msg(
                        name="user",
                        content=json.dumps(critic_input, ensure_ascii=False),
                        role="user",
                    )
                )
                # 这里暂不强制解析 critic 输出，仅记录日志
                self.blackboard.append_log(
                    f"Critic 反馈: {res_critic.content[:200]}"
                )

        # 4. 由 Writer 基于证据池撰写最终报告
        evidence_summary = self.blackboard.summarize_evidence(max_items=20)
        writer_input = {
            "topic": topic,
            "evidence_summary": evidence_summary,
            "research_trace": self.blackboard.get_research_trace(),
        }
        res_writer = self.writer(
            Msg(
                name="user",
                content=json.dumps(writer_input, ensure_ascii=False),
                role="user",
            )
        )

        return {
            "topic": topic,
            "report": res_writer.content,
            "plan": plan,
            "evidence_summary": evidence_summary,
            "trace": self.blackboard.get_research_trace(),
        }

    def _should_continue(self, plan: ResearchPlan) -> bool:
        """根据配置和当前计划状态判断是否继续迭代。"""
        if self._iteration >= self.config.max_iterations:
            self.blackboard.append_log("达到最大迭代次数，停止研究。")
            return False
        if plan.status == ResearchStatus.FINISHED:
            return False
        # 关键问题覆盖率等后续可从 Planner 输出中反推，这里先预留
        return True

    @staticmethod
    def _summarize_evidence_for_planner(evidence_pool: EvidencePool) -> List[Dict[str, Any]]:
        """为 Planner 准备结构化的证据摘要（不调用 LLM）。"""
        summary: List[Dict[str, Any]] = []
        for item in evidence_pool.get_top_credible(10):
            summary.append(
                {
                    "id": item.id,
                    "title": item.source_title,
                    "url": item.source_url,
                    "tags": list(item.tags),
                    "credibility_score": item.credibility_score,
                }
            )
        return summary
