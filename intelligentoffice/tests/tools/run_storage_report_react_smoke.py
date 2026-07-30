"""使用 OpenAI 兼容 API 对存储行业报告 Skill 做 ReAct 冒烟测试。

所需环境变量：LLM_BASE_URL、LLM_API_KEY、LLM_MODEL。
脚本只输出测试摘要，不打印凭证、工具原始结果或完整报告。
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import types
import urllib.error
import urllib.request
from pathlib import Path


try:
    import agentscope.message  # type: ignore[import-not-found]  # noqa: F401
except ImportError:
    agentscope_module = types.ModuleType("agentscope")
    message_module = types.ModuleType("agentscope.message")
    tool_module = types.ModuleType("agentscope.tool")

    class TextBlock(dict):
        def __init__(self, type: str, text: str):
            super().__init__(type=type, text=text)
            self.text = text

    class ToolResponse:
        def __init__(self, content):
            self.content = content

    message_module.TextBlock = TextBlock
    tool_module.ToolResponse = ToolResponse
    agentscope_module.message = message_module
    agentscope_module.tool = tool_module
    sys.modules["agentscope"] = agentscope_module
    sys.modules["agentscope.message"] = message_module
    sys.modules["agentscope.tool"] = tool_module


PROJECT_ROOT = Path(__file__).resolve().parents[2]
TOOLS_DIR = PROJECT_ROOT / "src" / "tools"
SKILL_ROOT = TOOLS_DIR / "skills" / "generate-storage-industry-report"

_tool_spec = importlib.util.spec_from_file_location(
    "storage_industry_report_tools_smoke",
    TOOLS_DIR / "local_tools" / "storage_industry_report_tools.py",
)
assert _tool_spec is not None and _tool_spec.loader is not None
tool_module_under_test = importlib.util.module_from_spec(_tool_spec)
_tool_spec.loader.exec_module(tool_module_under_test)


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "industry_news_search",
            "description": "实现 industry_news.search；返回存储行业资讯。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "since": {"type": "string"},
                    "until": {"type": "string"},
                    "language": {"type": "string"},
                    "limit": {"type": "integer"},
                },
                "required": ["query", "since", "until"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "market_data_snapshot",
            "description": "实现 market_data.snapshot；返回指标快照。",
            "parameters": {
                "type": "object",
                "properties": {
                    "metric_id": {"type": "string"},
                    "as_of_date": {"type": "string"},
                    "geography": {"type": "string"},
                    "product": {"type": "string"},
                },
                "required": ["metric_id", "as_of_date"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "market_data_series",
            "description": "实现 market_data.series；返回时间序列。",
            "parameters": {
                "type": "object",
                "properties": {
                    "metric_id": {"type": "string"},
                    "start_date": {"type": "string"},
                    "end_date": {"type": "string"},
                    "frequency": {"type": "string"},
                    "geography": {"type": "string"},
                    "product": {"type": "string"},
                },
                "required": ["metric_id", "start_date", "end_date"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "company_filings_search",
            "description": "实现 company_filings.search；返回厂商披露。",
            "parameters": {
                "type": "object",
                "properties": {
                    "company": {"type": "string"},
                    "since": {"type": "string"},
                    "until": {"type": "string"},
                    "filing_type": {"type": "string"},
                    "limit": {"type": "integer"},
                },
                "required": ["company", "since", "until"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculation_evaluate",
            "description": "实现 calculation.evaluate；安全计算数值表达式。",
            "parameters": {
                "type": "object",
                "properties": {
                    "expression": {"type": "string"},
                    "precision": {"type": "integer"},
                },
                "required": ["expression"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "report_chart_build",
            "description": "实现 report_chart.compose；生成安全的标准报告图表。",
            "parameters": {
                "type": "object",
                "properties": {
                    "chart_id": {"type": "string"},
                    "chart_type": {"type": "string"},
                    "title": {"type": "string"},
                    "categories_json": {"type": "string"},
                    "series_json": {"type": "string"},
                    "source_refs_json": {"type": "string"},
                    "insight": {"type": "string"},
                },
                "required": [
                    "chart_id",
                    "chart_type",
                    "title",
                    "categories_json",
                    "series_json",
                    "source_refs_json",
                    "insight",
                ],
                "additionalProperties": False,
            },
        },
    },
]


TOOL_FUNCTIONS = {
    name: getattr(tool_module_under_test, name)
    for name in (
        "industry_news_search",
        "market_data_snapshot",
        "market_data_series",
        "company_filings_search",
        "calculation_evaluate",
        "report_chart_build",
    )
}

_OFFLINE_TURN = 0


def _response_text(response) -> str:
    block = response.content[0]
    return block["text"] if isinstance(block, dict) else block.text


def _offline_chat() -> dict:
    """用确定性工具调用序列验证 ReAct 编排，不代替真实模型质量测试。"""
    global _OFFLINE_TURN
    _OFFLINE_TURN += 1
    if _OFFLINE_TURN == 1:
        calls = (
            (
                "industry_news_search",
                {"query": "all", "since": "2026-01-01", "until": "2026-06-30"},
            ),
            (
                "market_data_snapshot",
                {"metric_id": "all", "as_of_date": "2026-06-30"},
            ),
            (
                "market_data_series",
                {
                    "metric_id": "all",
                    "start_date": "2025-03-31",
                    "end_date": "2026-06-30",
                },
            ),
            (
                "company_filings_search",
                {"company": "all", "since": "2026-01-01", "until": "2026-06-30"},
            ),
            (
                "calculation_evaluate",
                {"expression": "112.4 / 100 - 1", "precision": 4},
            ),
            (
                "report_chart_build",
                {
                    "chart_id": "dram-price-trend",
                    "chart_type": "line",
                    "title": "DRAM合约价指数走势",
                    "categories_json": '["2025Q1","2026Q2"]',
                    "series_json": '[{"name":"DRAM","data":[100,112.4]}]',
                    "source_refs_json": '[{"label":"存储行业指标库","as_of_date":"2026-06-30","scope":"全球DRAM合约价指数"}]',
                    "insight": "DRAM价格指数较基期回升。",
                },
            ),
        )
        return {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": f"offline-data-{index}",
                    "type": "function",
                    "function": {
                        "name": name,
                        "arguments": json.dumps(arguments, ensure_ascii=False),
                    },
                }
                for index, (name, arguments) in enumerate(calls, start=1)
            ],
        }
    return {
        "role": "assistant",
        "content": (
            "# 存储行业深度分析报告\n\n"
            "## 执行摘要\n离线 ReAct 编排已完成数据与计算工具调用。\n\n"
            "## 结论\n存储行业价格与库存指标持续改善。"
        ),
    }


def _chat(messages: list[dict], tool_choice: str = "auto") -> dict:
    if os.environ.get("STORAGE_REPORT_SMOKE_OFFLINE") == "1":
        return _offline_chat()
    base_url = os.environ["LLM_BASE_URL"].rstrip("/")
    url = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    authorization = os.environ["LLM_API_KEY"].strip()
    if not authorization.lower().startswith(("bearer ", "basic ")):
        authorization = f"Bearer {authorization}"
    request = urllib.request.Request(
        url,
        data=json.dumps(
            {
                "model": os.environ["LLM_MODEL"],
                "messages": messages,
                "tools": TOOLS,
                "tool_choice": tool_choice,
                "temperature": 0,
                "max_tokens": 4096,
                "stream": False,
                    "enable_thinking": os.environ.get(
                        "LLM_ENABLE_THINKING", "1"
                    ) == "1",
            }
        ).encode("utf-8"),
        headers={
            "Authorization": authorization,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"LLM HTTP {exc.code}") from exc
    return payload["choices"][0]["message"]


def main() -> None:
    offline = os.environ.get("STORAGE_REPORT_SMOKE_OFFLINE") == "1"
    if not offline:
        missing = [
            key
            for key in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL")
            if not os.environ.get(key)
        ]
        if missing:
            raise RuntimeError(f"缺少环境变量：{', '.join(missing)}")

    skill_text = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    skill_body = skill_text.split("---", 2)[-1].strip()
    if not offline:
        skill_body += (
            "\n\n## 宿主已预加载的存储行业分析方法资料\n\n"
            + tool_module_under_test.load_storage_analysis_method_pack()
        )
    messages = [
        {
            "role": "system",
            "content": (
                "你是用于集成测试的 ReAct Agent。严格执行以下 Skill，只输出最终报告。\n\n"
                + skill_body
            ),
        },
        {
            "role": "user",
            "content": (
                "请生成一份 800 至 1200 字、可直接展示的中文存储行业报告，信息截止日为"
                "2026-06-30，聚焦 DRAM 周期、库存和 HBM。必须调用新闻、指标快照、"
                "时间序列、厂商披露、计算和图表这六类工具，只输出最终报告。"
            ),
        },
    ]
    called_tools: list[str] = []
    final_text = ""
    for _ in range(16):
        missing_data_tools = sorted(
            {
                "industry_news_search",
                "market_data_snapshot",
                "market_data_series",
                "company_filings_search",
                "calculation_evaluate",
                "report_chart_build",
            }
            - set(called_tools)
        )
        if not offline and missing_data_tools:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "<system-hint>在撰写最终报告前必须获取完整证据。"
                        "本轮必须调用以下尚未执行的工具之一："
                        f"{', '.join(missing_data_tools)}。"
                        "不要输出最终报告。</system-hint>"
                    ),
                }
            )
        assistant_message = _chat(
            messages,
            tool_choice="auto",
        )
        tool_calls = assistant_message.get("tool_calls") or []
        if not tool_calls:
            final_text = assistant_message.get("content") or ""
            break
        messages.append(assistant_message)
        for tool_call in tool_calls:
            function = tool_call["function"]
            name = function["name"]
            if name not in TOOL_FUNCTIONS:
                raise RuntimeError(f"模型调用了未注册工具：{name}")
            arguments = json.loads(function.get("arguments") or "{}")
            tool_result = TOOL_FUNCTIONS[name](**arguments)
            called_tools.append(name)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tool_call["id"],
                    "name": name,
                    "content": _response_text(tool_result),
                }
            )
    else:
        raise RuntimeError("超过最大 ReAct 轮次")

    required_data_tools = {
        "industry_news_search",
        "market_data_snapshot",
        "market_data_series",
        "company_filings_search",
        "calculation_evaluate",
        "report_chart_build",
    }
    missing_tools = required_data_tools - set(called_tools)
    if missing_tools:
        raise RuntimeError(f"未调用必需工具：{sorted(missing_tools)}")
    if not final_text.strip():
        raise RuntimeError("模型未生成最终报告")
    if not final_text.startswith("# 存储行业深度分析报告"):
        raise RuntimeError("最终输出未从报告标题开始")
    if any(marker in final_text for marker in ("Mock", "联调", "任务契约")):
        raise RuntimeError("最终报告暴露了内部执行信息")

    print(
        json.dumps(
            {
                "status": "passed",
                "mode": "offline-react" if offline else "live-llm-react",
                "reference_mode": "host-preloaded",
                "react_round_tool_calls": len(called_tools),
                "unique_tools": sorted(set(called_tools)),
                "report_chars": len(final_text),
                "internal_markers_hidden": True,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
