from src.intent.one_agent import (
    _is_transient_model_stream_error,
    _replace_report_from_chapter,
    _storage_report_stage_plan,
    _storage_staged_report_prompt,
    clean_storage_report_output,
)
from src.tools.local_tools.storage_industry_report_tools import (
    list_storage_report_themes,
)


def test_clean_storage_report_output_keeps_only_deliverable_report():
    raw = """您好，我先建立任务契约。

## 第一步：获取资料

Mock 数据联调演示，禁止作为正式研究结论。

# 存储行业深度分析报告

**数据截止日：** 2026年6月30日

## 执行摘要

DRAM 与 NAND 价格进入修复阶段。

is_mock=true
"""

    cleaned = clean_storage_report_output(raw)

    assert cleaned.startswith("# 存储行业深度分析报告")
    assert "任务契约" not in cleaned
    assert "Mock" not in cleaned
    assert "is_mock" not in cleaned
    assert "DRAM 与 NAND 价格进入修复阶段" in cleaned


def test_clean_storage_report_output_adds_required_title_when_missing():
    cleaned = clean_storage_report_output("## 执行摘要\n\n行业景气度回升。")

    assert cleaned.startswith("# 存储行业深度分析报告")
    assert "行业景气度回升" in cleaned


def test_transient_model_stream_errors_are_retryable():
    assert _is_transient_model_stream_error(
        RuntimeError(
            "peer closed connection without sending complete message body "
            "(incomplete chunked read)"
        )
    )
    assert _is_transient_model_stream_error(RuntimeError("request timed out"))
    assert not _is_transient_model_stream_error(
        ValueError("report blueprint is invalid")
    )


def test_replace_report_from_incomplete_chapter():
    original = (
        "# 存储行业深度分析报告\n\n"
        "## 1. 第一章\n\n正文\n\n"
        "## 2. 第二章\n\n未完成"
    )
    replacement = "修订说明\n\n## 2. 第二章\n\n完整正文\n\n## 3. 第三章\n\n结论"

    merged = _replace_report_from_chapter(original, replacement, 2)

    assert "未完成" not in merged
    assert merged.count("## 2. 第二章") == 1
    assert "## 3. 第三章" in merged


def test_stage_plan_covers_all_blueprint_chapters_without_hardcoding_count():
    theme = max(
        list_storage_report_themes(),
        key=lambda item: sum(
            len(section.get("subsections") or [])
            for chapter in item.get("outline") or []
            for section in chapter.get("sections") or []
        ),
    )
    chapter_count = len(theme["outline"])
    plan = _storage_report_stage_plan(theme["theme_id"])

    assert 2 <= len(plan) <= 3
    assert plan[0][0] == 1
    assert plan[-1][1] == chapter_count
    assert plan[-1][3] is True
    assert [chapter for start, end, _, _ in plan for chapter in range(start, end + 1)] == list(range(1, chapter_count + 1))
    prompt = _storage_staged_report_prompt(
        theme["theme_id"],
        plan[0][0],
        plan[0][1],
        plan[0][2],
        "证据账本",
        include_front_matter=True,
    )
    assert f"全部 {chapter_count} 章" in prompt
    assert "#### 1.1.1" in prompt
