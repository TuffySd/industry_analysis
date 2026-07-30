"""使用 IntelligentOffice 的真实 AgentScope Agent 验证存储报告生成链路。

脚本读取项目自身的 .env 配置，只输出验证摘要，不输出鉴权信息、完整 Prompt、
工具原始结果或完整报告。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from agentscope.message import Msg
from agentscope.tool import Toolkit

from src.intent.one_agent import AgentFactory
from src.tools.local_tools.storage_industry_report_tools import (
    register_storage_industry_report_tools,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SKILL_FILE = (
    PROJECT_ROOT
    / "src"
    / "tools"
    / "skills"
    / "generate-storage-industry-report"
    / "SKILL.md"
)
REQUIRED_DATA_TOOLS = {
    "industry_news_search",
    "market_data_snapshot",
    "market_data_series",
    "company_filings_search",
    "calculation_evaluate",
    "report_chart_build",
}


async def main() -> None:
    skill_text = SKILL_FILE.read_text(encoding="utf-8")
    skill_body = skill_text.split("---", 2)[-1].strip()

    toolkit = Toolkit()
    register_storage_industry_report_tools(toolkit)
    agent = AgentFactory.create_chat_agent(
        toolkit=toolkit,
        active_skill="generate-storage-industry-report",
        skill_prompt=skill_body,
        intent_type="storage_industry_report_generation",
    )
    agent.set_console_output_enabled(False)

    response = await agent(
        Msg(
            "user",
            (
                "请生成一份 800 至 1200 字、可直接展示的中文存储行业报告，"
                "信息截止日为 2026-06-30，聚焦 DRAM 周期、库存和 HBM。"
                "必须使用新闻、指标快照、时间序列、厂商披露、计算和图表工具，"
                "只输出最终报告，不输出工具调用或执行过程。"
            ),
            "user",
        )
    )

    report_text = response.get_text_content()
    called_tools = set(getattr(agent, "_storage_report_called_tools", set()))
    missing_tools = REQUIRED_DATA_TOOLS - called_tools
    if missing_tools:
        raise RuntimeError(f"AgentScope 未调用必需工具：{sorted(missing_tools)}")
    if not report_text.strip():
        raise RuntimeError("AgentScope 未生成最终报告")
    if not report_text.startswith("# 存储行业深度分析报告"):
        raise RuntimeError("最终输出未从报告标题开始")
    if any(marker in report_text for marker in ("Mock", "联调", "任务契约")):
        raise RuntimeError("最终报告暴露了内部执行信息")

    print(
        json.dumps(
            {
                "status": "passed",
                "mode": "live-intelligentoffice-agentscope",
                "thinking_enabled": True,
                "called_tools": sorted(called_tools),
                "report_chars": len(report_text),
                "internal_markers_hidden": True,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
