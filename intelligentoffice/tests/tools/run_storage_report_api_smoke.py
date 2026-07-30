"""Exercise the real IntelligentOffice SSE route from a user's perspective.

The script deliberately prints only event/report metrics.  It never prints an
access token, raw tool payload, or the full generated report.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections import Counter

import httpx

from src.tools.local_tools.storage_industry_report_tools import (
    audit_storage_report_output,
    list_storage_report_themes,
)


BASE_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:9000").rstrip("/")
USERNAME = os.getenv("API_SMOKE_USERNAME", "storage_report_smoke")
PASSWORD = os.getenv("API_SMOKE_PASSWORD", "storage-report-smoke-2026")
EMAIL = os.getenv("API_SMOKE_EMAIL", "storage-report-smoke@example.com")
_THEMES = list_storage_report_themes()
_REQUESTED_THEME_ID = os.getenv("STORAGE_REPORT_THEME_ID", "")
SMOKE_THEME = next(
    (
        theme
        for theme in _THEMES
        if theme.get("theme_id") == _REQUESTED_THEME_ID
    ),
    next(
        (
            theme
            for theme in _THEMES
            if any(
                keyword in str(theme.get("name") or "")
                for keyword in ("周期", "供需", "景气")
            )
        ),
        _THEMES[0],
    ),
)
PROMPT = os.getenv(
    "STORAGE_REPORT_API_PROMPT",
    f"请生成{SMOKE_THEME['name']}方向的存储行业深度分析报告，"
    "研究全球DRAM、NAND Flash和HBM，数据截止2026年6月30日，"
    "面向银行行业研究人员，可直接用于演示。",
)


async def _authenticate(client: httpx.AsyncClient) -> str:
    login = await client.post(
        f"{BASE_URL}/api/auth/login",
        json={"username": USERNAME, "password": PASSWORD},
    )
    if login.status_code != 200:
        register = await client.post(
            f"{BASE_URL}/api/auth/register",
            json={"username": USERNAME, "password": PASSWORD, "email": EMAIL},
        )
        register.raise_for_status()
        return str(register.json()["access_token"])
    return str(login.json()["access_token"])


async def main() -> None:
    started = time.monotonic()
    timeout = httpx.Timeout(connect=30, read=2400, write=30, pool=30)
    async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
        token = await _authenticate(client)
        headers = {"Authorization": f"Bearer {token}"}
        session_response = await client.post(
            f"{BASE_URL}/api/sessions",
            headers=headers,
            json={"title": "存储行业报告API回归测试"},
        )
        session_response.raise_for_status()
        session_id = str(session_response.json()["id"])

        counts: Counter[str] = Counter()
        tool_names: list[str] = []
        tool_args: dict[str, dict] = {}
        chart_ids: list[str] = []
        text_parts: list[str] = []
        run_errors: list[str] = []
        first_tool_seconds = None
        first_text_seconds = None

        async with client.stream(
            "POST",
            f"{BASE_URL}/api/sessions/{session_id}/messages",
            headers=headers,
            json={"content": PROMPT, "backend": "agentscope-py"},
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                event = json.loads(line[6:])
                event_type = str(event.get("type") or "UNKNOWN")
                counts[event_type] += 1
                if event_type == "TOOL_CALL_START":
                    if first_tool_seconds is None:
                        first_tool_seconds = round(time.monotonic() - started, 3)
                    tool_names.append(str(event.get("toolCallName") or ""))
                elif event_type == "TOOL_CALL_ARGS":
                    tool_call_id = str(event.get("toolCallId") or "")
                    tool_args[tool_call_id] = json.loads(event.get("delta") or "{}")
                elif event_type == "TEXT_MESSAGE_CONTENT":
                    delta = str(event.get("delta") or "")
                    if delta and first_text_seconds is None:
                        first_text_seconds = round(time.monotonic() - started, 3)
                    text_parts.append(delta)
                elif event_type == "CUSTOM" and event.get("name") == "industry_report_chart":
                    chart = (event.get("value") or {}).get("chart") or {}
                    chart_ids.append(str(chart.get("chart_id") or ""))
                elif event_type == "RUN_ERROR":
                    run_errors.append(str(event.get("message") or ""))

        messages_response = await client.get(
            f"{BASE_URL}/api/sessions/{session_id}/messages",
            headers=headers,
        )
        messages_response.raise_for_status()
        assistant_messages = [
            item
            for item in messages_response.json()
            if item.get("role") == "assistant"
        ]
        report = str(assistant_messages[-1].get("content") or "")
        audit = audit_storage_report_output(report, SMOKE_THEME["theme_id"])
        actual_tool_arg_events = len(tool_args)
        result = {
            "session_id": session_id,
            "theme_id": SMOKE_THEME["theme_id"],
            "theme_name": SMOKE_THEME["name"],
            "duration_seconds": round(time.monotonic() - started, 3),
            "first_tool_seconds": first_tool_seconds,
            "first_text_seconds": first_text_seconds,
            "event_counts": dict(counts),
            "tool_call_count": len(tool_names),
            "tool_names": tool_names,
            "tool_arg_event_count": actual_tool_arg_events,
            "all_tool_calls_have_args": actual_tool_arg_events == len(tool_names),
            "chart_event_count": len(chart_ids),
            "chart_ids": chart_ids,
            "report_chars": len(report),
            "runtime_error_count": len(run_errors),
            "report_audit_passed": audit.get("passed"),
            "report_audit_errors": audit.get("errors"),
            "h4_count": (audit.get("metrics") or {}).get("h4_count"),
            "missing_chapters": len(audit.get("missing_chapters") or []),
            "missing_sections": len(audit.get("missing_sections") or []),
            "missing_subsections": len(audit.get("missing_subsections") or []),
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if run_errors:
            raise RuntimeError("SSE route emitted RUN_ERROR")


if __name__ == "__main__":
    asyncio.run(main())
