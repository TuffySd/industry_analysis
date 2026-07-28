from src.intent.one_agent import clean_storage_report_output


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
