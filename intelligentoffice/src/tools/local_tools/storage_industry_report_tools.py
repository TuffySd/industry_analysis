"""存储行业报告 Skill 的 reference reader 与演示场景数据工具。"""

import ast
import hashlib
import json
import math
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from agentscope.message import TextBlock
from agentscope.tool import ToolResponse


_SKILL_ROOT = (
    Path(__file__).resolve().parents[1]
    / "skills"
    / "generate-storage-industry-report"
)
_REFERENCE_INDEX = _SKILL_ROOT / "references" / "index.json"
_STANDARD_REPORT_BLUEPRINT = (
    _SKILL_ROOT / "references" / "report-blueprint.json"
)
_PROJECT_ROOT = Path(__file__).resolve().parents[4]
_STANDARD_FRAMEWORK_CONFIG = (
    _PROJECT_ROOT / "config" / "standard-industry-report-framework.json"
)
_REPORT_BLUEPRINTS = _SKILL_ROOT / "references" / "report-blueprints.json"
REQUIRED_REPORT_REFERENCE_IDS = (
    "analysis-dimensions",
    "source-policy",
    "reasoning-patterns",
    "writing-guide",
    "quality-rubric",
    "chart-rendering-contract",
)

STORAGE_CAPABILITY_TOOLS = {
    "industry_news.search": "industry_news_search",
    "market_data.snapshot": "market_data_snapshot",
    "market_data.series": "market_data_series",
    "company_filings.search": "company_filings_search",
    "calculation.evaluate": "calculation_evaluate",
    "report_chart.compose": "report_chart_build",
}

REPORT_CHART_SCHEMA_VERSION = "industry-report-chart/v1"
REPORT_CHART_TYPES = {
    "line",
    "bar",
    "stacked_bar",
    "area",
    "pie",
    "scatter",
    "waterfall",
}
_REPORT_CHART_BLOCK = re.compile(
    r"```industry-chart\s*\n(?P<payload>\{.*?\})\s*\n```",
    re.DOTALL,
)


def load_storage_report_blueprints() -> dict[str, Any]:
    """读取唯一标准蓝图；兼容尚未重新编译的旧多主题产物。"""
    if _STANDARD_REPORT_BLUEPRINT.is_file():
        blueprint = json.loads(
            _STANDARD_REPORT_BLUEPRINT.read_text(encoding="utf-8")
        )
        if not blueprint.get("blueprint_id") or not blueprint.get("outline"):
            raise RuntimeError("存储行业标准蓝图为空")
        return {
            "schema_version": str(
                blueprint.get("schema_version") or "1.0"
            ),
            "standard_blueprint": blueprint,
            "themes": [_standard_blueprint_as_legacy_theme(blueprint)],
        }
    if _STANDARD_FRAMEWORK_CONFIG.is_file() and _REPORT_BLUEPRINTS.is_file():
        blueprint = _build_compat_standard_blueprint()
        return {
            "schema_version": str(
                blueprint.get("schema_version") or "1.0"
            ),
            "standard_blueprint": blueprint,
            "themes": [_standard_blueprint_as_legacy_theme(blueprint)],
        }
    payload = json.loads(_REPORT_BLUEPRINTS.read_text(encoding="utf-8"))
    themes = payload.get("themes")
    if not isinstance(themes, list) or not themes:
        raise RuntimeError("存储行业主题蓝图为空")
    return payload


def _build_compat_standard_blueprint() -> dict[str, Any]:
    """用旧产物的方法信息填充固定框架，供部署前平滑升级。"""
    framework = json.loads(
        _STANDARD_FRAMEWORK_CONFIG.read_text(encoding="utf-8")
    )
    legacy = json.loads(_REPORT_BLUEPRINTS.read_text(encoding="utf-8"))
    themes = list(legacy.get("themes") or [])
    dimension_ids = list(
        dict.fromkeys(
            str(value)
            for theme in themes
            for chapter in theme.get("outline") or []
            for value in chapter.get("required_dimensions") or []
            if value
        )
    )
    analysis_methods = list(
        dict.fromkeys(
            str(value)
            for theme in themes
            for chapter in theme.get("outline") or []
            for value in chapter.get("analysis_methods") or []
            if value
        )
    ) or ["按问题、证据、比较、机制、判断和反证组织分析"]
    writing_requirements = list(
        dict.fromkeys(
            str(value)
            for theme in themes
            for chapter in theme.get("outline") or []
            for value in chapter.get("writing_requirements") or []
            if value
        )
    ) or ["先呈现证据和口径，再给出判断及成立条件"]
    anchors = []
    visuals = []
    for theme in themes:
        for chapter in theme.get("outline") or []:
            anchors.extend(chapter.get("source_anchors") or [])
            for section in chapter.get("sections") or []:
                anchors.extend(section.get("source_anchors") or [])
                visuals.extend(section.get("visual_requirements") or [])
    unique_anchors = []
    for anchor in anchors:
        if anchor not in unique_anchors:
            unique_anchors.append(anchor)
    unique_visuals = []
    for visual in visuals:
        if visual not in unique_visuals:
            unique_visuals.append(visual)

    def build_section(source: dict[str, Any]) -> dict[str, Any]:
        return {
            **source,
            "method_dimension_ids": dimension_ids[:3],
            "mapping_reason": "兼容升级阶段继承旧蓝图已验证的方法、证据和可视化契约。",
            "coverage_status": "partial" if dimension_ids else "gap",
            "gap_description": (
                "重新运行蒸馏后将生成该章节的精确方法映射。"
                if dimension_ids
                else "旧产物没有可复用分析维度，需要重新蒸馏。"
            ),
            "analysis_methods": analysis_methods[:4],
            "writing_requirements": writing_requirements[:3],
            "source_anchors": unique_anchors[:3],
            "visual_requirements": (
                unique_visuals[:2]
                if int(source.get("level") or 1) >= 2
                else []
            ),
            "children": [
                build_section(item)
                for item in source.get("children") or []
            ],
        }

    outline = [
        build_section(item) for item in framework.get("outline") or []
    ]
    all_sections = []

    def collect(items: list[dict[str, Any]]) -> None:
        for item in items:
            all_sections.append(item)
            collect(list(item.get("children") or []))

    collect(outline)
    capabilities = list(
        dict.fromkeys(
            str(value)
            for theme in themes
            for value in theme.get("required_capabilities") or []
            if value
        )
    )
    optional_capabilities = list(
        dict.fromkeys(
            str(value)
            for theme in themes
            for value in theme.get("optional_capabilities") or []
            if value
        )
    )
    source_document_ids = list(
        dict.fromkeys(
            str(value)
            for theme in themes
            for value in theme.get("source_document_ids") or []
            if value
        )
    )
    quality = dict(
        themes[0].get("quality_gates") or {}
        if themes
        else {}
    )
    quality.update(framework.get("quality_gates") or {})
    quality.setdefault("target_length_chars", "15000—22000字（中文有效正文）")
    quality.setdefault("target_length_min_chars", 15000)
    quality.setdefault("target_length_max_chars", 22000)
    quality.setdefault("target_length_basis", "兼容升级阶段沿用旧蓝图篇幅门禁")
    quality.setdefault("minimum_charts", 3)
    quality.setdefault("minimum_source_items", 5)
    quality.setdefault(
        "reference_length_stats",
        {
            "source_count": max(1, len(source_document_ids)),
            "min_chars": 12000,
            "median_chars": 18000,
            "max_chars": 26000,
            "min_pages": 20,
            "median_pages": 30,
            "max_pages": 45,
        },
    )
    quality.setdefault(
        "reference_maturity_stats",
        {
            "median_toc_entries": 16,
            "maximum_toc_depth": 3,
            "median_body_visual_exhibits": 8,
            "median_table_exhibits": 2,
        },
    )
    return {
        "schema_version": "1.0",
        "blueprint_id": str(framework["framework_id"]),
        "name": str(framework["name"]),
        "default_title": str(framework["default_title"]),
        "description": str(framework["description"]),
        "source_framework": str(framework["source_document"]),
        "source_document_ids": source_document_ids or ["legacy-source"],
        "target_readers": list(framework["target_readers"]),
        "required_capabilities": capabilities,
        "optional_capabilities": optional_capabilities,
        "outline": outline,
        "narrative_flow": list(framework["narrative_flow"]),
        "quality_gates": quality,
        "coverage_summary": {
            "section_count": len(all_sections),
            "covered_count": 0,
            "partial_count": len(all_sections) if dimension_ids else 0,
            "gap_count": 0 if dimension_ids else len(all_sections),
            "mapped_dimension_count": len(dimension_ids[:3]),
        },
        "unmapped_dimension_ids": [],
    }


def load_storage_report_blueprint() -> dict[str, Any]:
    """返回在线端唯一生效的标准报告蓝图。"""
    payload = load_storage_report_blueprints()
    if payload.get("standard_blueprint"):
        return dict(payload["standard_blueprint"])
    themes = list(payload.get("themes") or [])
    if not themes:
        raise RuntimeError("存储行业报告蓝图为空")
    # 旧产物只用于平滑升级；重新蒸馏后会由 report-blueprint.json 替换。
    return dict(themes[0])


def _standard_blueprint_as_legacy_theme(
    blueprint: dict[str, Any],
) -> dict[str, Any]:
    """把单蓝图适配为既有执行审计所需的章节契约形状。"""

    def section_contract(section: dict[str, Any]) -> dict[str, Any]:
        children = list(section.get("children") or [])
        return {
            "section_id": str(section.get("section_id") or ""),
            "title": str(section.get("title") or ""),
            "objective": str(section.get("objective") or ""),
            "questions": list(section.get("questions") or []),
            "evidence_requirements": list(
                section.get("evidence_requirements") or []
            ),
            "analysis_methods": list(
                section.get("analysis_methods") or []
            ),
            "required_outputs": list(
                section.get("required_outputs") or []
            ),
            "visual_requirements": list(
                section.get("visual_requirements") or []
            ),
            "source_anchors": list(section.get("source_anchors") or []),
            "subsections": [
                {
                    "subsection_id": str(
                        child.get("section_id") or ""
                    ),
                    "title": str(child.get("title") or ""),
                    "purpose": str(child.get("objective") or ""),
                    "required_outputs": list(
                        child.get("required_outputs") or []
                    ),
                }
                for child in children
            ],
        }

    outline = []
    for chapter in blueprint.get("outline") or []:
        child_sections = [
            section_contract(item)
            for item in chapter.get("children") or []
        ]
        outline.append(
            {
                "chapter_id": str(chapter.get("section_id") or ""),
                "title": str(chapter.get("title") or ""),
                "objective": str(chapter.get("objective") or ""),
                "required_dimensions": list(
                    chapter.get("method_dimension_ids") or []
                ),
                "questions": list(chapter.get("questions") or []),
                "evidence_requirements": list(
                    chapter.get("evidence_requirements") or []
                ),
                "analysis_methods": list(
                    chapter.get("analysis_methods") or []
                ),
                "required_outputs": list(
                    chapter.get("required_outputs") or []
                ),
                "writing_requirements": list(
                    chapter.get("writing_requirements") or []
                ),
                "source_anchors": list(
                    chapter.get("source_anchors") or []
                ),
                "sections": child_sections,
            }
        )
    decision_questions = [
        str(question)
        for chapter in blueprint.get("outline") or []
        for question in chapter.get("questions") or []
    ]
    return {
        "theme_id": str(blueprint.get("blueprint_id") or ""),
        "name": str(blueprint.get("name") or ""),
        "description": str(blueprint.get("description") or ""),
        "default_title": str(blueprint.get("default_title") or ""),
        "target_readers": list(blueprint.get("target_readers") or []),
        "aliases": ["标准行业研究报告", "行业研究报告"],
        "scope_boundary": {
            "primary_decision_task": "按行内标准框架完成完整行业研究和业务策略转化",
            "included_topics": [
                "行业总体情况",
                "代表企业竞争力分析",
                "行业风险提示",
                "业务策略指引",
            ],
            "excluded_topics": ["改变标准目录或另选主题模板"],
            "specific_topics_as_subsections": [],
        },
        "differentiation": "本系统仅有这一份标准蓝图，不存在主题间选择。",
        "decision_questions": decision_questions,
        "required_capabilities": list(
            blueprint.get("required_capabilities") or []
        ),
        "optional_capabilities": list(
            blueprint.get("optional_capabilities") or []
        ),
        "outline": outline,
        "quality_gates": dict(blueprint.get("quality_gates") or {}),
    }


def list_storage_report_themes() -> list[dict[str, Any]]:
    return list(load_storage_report_blueprints()["themes"])


def render_storage_report_theme_prompt() -> str:
    blueprint = load_storage_report_blueprint()
    return (
        "本系统已固定使用唯一的标准行业研究报告蓝图："
        f"{blueprint.get('name', '标准行业研究报告')}。"
        "请直接补充研究行业、地域、数据截止日、读者和重点问题。"
    )


def resolve_storage_report_theme(
    text: str,
    history_text: str = "",
) -> Optional[dict[str, Any]]:
    """返回唯一标准蓝图；保留函数名以兼容既有宿主调用。"""
    themes = list_storage_report_themes()
    if not str(text or "").strip() or not themes:
        return None
    return themes[0]


def render_storage_report_blueprint(theme_id: str) -> str:
    theme = next(
        (
            item
            for item in list_storage_report_themes()
            if item.get("theme_id") == theme_id
        ),
        None,
    )
    if theme is None:
        raise ValueError(f"未知存储行业报告蓝图：{theme_id}")
    lines = [
        f"# 唯一标准报告蓝图：{theme['name']}",
        "",
        theme["description"],
        "",
        f"默认标题：{theme['default_title']}",
        f"目标读者：{'、'.join(theme['target_readers'])}",
        "",
        "## 标准框架边界",
        "",
        f"- 核心决策任务：{theme['scope_boundary']['primary_decision_task']}",
        "- 纳入范围：" + "、".join(theme["scope_boundary"]["included_topics"]),
        "- 排除范围：" + "、".join(theme["scope_boundary"]["excluded_topics"]),
        "- 具体议题作为小节："
        + "、".join(theme["scope_boundary"]["specific_topics_as_subsections"]),
        f"- 与相邻主题的区别：{theme['differentiation']}",
        "",
        "## 必答决策问题",
        "",
        *[f"- {item}" for item in theme["decision_questions"]],
        "",
        "## 章节级交付契约",
        "",
    ]
    for index, chapter in enumerate(theme["outline"], 1):
        lines.extend(
            [
                f"### {index}. {chapter['title']}",
                f"- 目标：{chapter['objective']}",
                f"- 必答问题：{'；'.join(chapter['questions'])}",
                f"- 证据要求：{'；'.join(chapter['evidence_requirements'])}",
                f"- 分析方法：{'；'.join(chapter['analysis_methods'])}",
                f"- 必交付结果：{'；'.join(chapter['required_outputs'])}",
                f"- 写作要求：{'；'.join(chapter['writing_requirements'])}",
                "",
            ]
        )
        for section_index, section in enumerate(chapter.get("sections", []), 1):
            lines.extend(
                [
                    f"#### {index}.{section_index} {section['title']}",
                    f"- 小节目标：{section['objective']}",
                    f"- 小节问题：{'；'.join(section['questions'])}",
                    f"- 小节证据：{'；'.join(section['evidence_requirements'])}",
                    f"- 小节方法：{'；'.join(section['analysis_methods'])}",
                    f"- 小节交付：{'；'.join(section['required_outputs'])}",
                ]
            )
            for visual in section.get("visual_requirements", []):
                lines.append(
                    "- 候选图表："
                    f"{visual['chart_type']}；目的={visual['analytical_purpose']}；"
                    f"数据={'、'.join(visual['data_requirements'])}；"
                    f"来源={'、'.join(visual['source_requirements'])}"
                )
            for subsection_index, subsection in enumerate(
                section.get("subsections", []), 1
            ):
                lines.append(
                    f"  - {index}.{section_index}.{subsection_index} "
                    f"{subsection['title']}：{subsection['purpose']}；"
                    f"交付={'、'.join(subsection['required_outputs'])}"
                )
            lines.append("")
    gates = theme["quality_gates"]
    length_stats = gates["reference_length_stats"]
    lines.extend(
        [
            "## 交付质量门禁",
            "",
            "- 来源参考报告篇幅："
            f"{length_stats['min_chars']}—{length_stats['max_chars']} 字，"
            f"中位数 {length_stats['median_chars']} 字；"
            f"{length_stats['min_pages']}—{length_stats['max_pages']} 页，"
            f"中位数 {length_stats['median_pages']} 页",
            f"- 目标篇幅：{gates['target_length_chars']}",
            f"- 篇幅依据：{gates['target_length_basis']}",
            f"- 一级章节不少于 {gates['minimum_chapters']} 个",
            f"- 必须输出目录：{'是' if gates['toc_required'] else '否'}",
            f"- 二级节不少于 {gates['minimum_second_level_sections']} 个",
            f"- 三级小节不少于 {gates['minimum_third_level_sections']} 个",
            f"- 可渲染图表不少于 {gates['minimum_charts']} 个",
            "- 候选图表不要求逐节全部生成；优先覆盖核心结论，禁止为凑数量编造数据",
            f"- 图表协议：{gates['chart_contract']}",
            "- 允许图表类型：" + "、".join(gates["allowed_chart_types"]),
            f"- 定量展示不少于 {gates['minimum_quantitative_exhibits']} 项",
            f"- Markdown 表格不少于 {gates['minimum_tables']} 个",
            f"- 来源条目不少于 {gates['minimum_source_items']} 条",
            "- 结尾必须包含："
            + "、".join(gates["required_final_sections"]),
            "",
            "只有逐章完成全部必交付结果并通过上述门禁，才允许输出最终报告。",
        ]
    )
    return "\n".join(lines)


def required_storage_report_tools(theme_id: str) -> set[str]:
    theme = next(
        (
            item
            for item in list_storage_report_themes()
            if item.get("theme_id") == theme_id
        ),
        None,
    )
    if theme is None:
        return set(STORAGE_CAPABILITY_TOOLS.values())
    return {
        STORAGE_CAPABILITY_TOOLS[capability]
        for capability in theme.get("required_capabilities", [])
        if capability in STORAGE_CAPABILITY_TOOLS
    }


def get_storage_report_quality_gates(theme_id: str) -> dict[str, Any]:
    theme = next(
        (
            item
            for item in list_storage_report_themes()
            if item.get("theme_id") == theme_id
        ),
        None,
    )
    return dict(theme.get("quality_gates") or {}) if theme else {}


def _response_payload(response: Any) -> Optional[dict[str, Any]]:
    """Parse AgentScope/local-tool response shapes into one JSON envelope."""
    try:
        if isinstance(response, dict) and "status" in response:
            return response
        content = getattr(response, "content", response)
        if isinstance(content, list) and content:
            block = content[0]
            text = block.get("text", "") if isinstance(block, dict) else block.text
        elif isinstance(content, str):
            text = content
        else:
            return None
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except (AttributeError, json.JSONDecodeError, TypeError):
        return None


def is_successful_storage_tool_response(response: Any) -> bool:
    payload = _response_payload(response)
    return bool(payload and payload.get("status") == "ok")


def storage_tool_response_payload(response: Any) -> dict[str, Any]:
    """Return a JSON-serializable local-tool envelope for host orchestration."""
    payload = _response_payload(response)
    if payload is not None:
        return payload
    return {
        "status": "error",
        "data": None,
        "warnings": ["工具返回无法解析"],
    }


def create_storage_evidence_ledger() -> dict[str, Any]:
    """Create a request-local ledger used to ground charts and final prose."""
    return {"records": [], "request_ids": [], "source_items": []}


def _collect_numeric_records(
    value: Any,
    path: str,
    records: list[dict[str, Any]],
    *,
    tool_name: str,
    request_id: str,
) -> None:
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        records.append(
            {
                "value": float(value),
                "path": path,
                "tool_name": tool_name,
                "request_id": request_id,
            }
        )
        return
    if isinstance(value, dict):
        for key, child in value.items():
            _collect_numeric_records(
                child,
                f"{path}.{key}" if path else str(key),
                records,
                tool_name=tool_name,
                request_id=request_id,
            )
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _collect_numeric_records(
                child,
                f"{path}[{index}]",
                records,
                tool_name=tool_name,
                request_id=request_id,
            )


def record_storage_tool_evidence(
    ledger: dict[str, Any],
    tool_name: str,
    response: Any,
) -> bool:
    """Record only successful non-rendering tool results as factual evidence."""
    payload = _response_payload(response)
    if (
        not payload
        or payload.get("status") != "ok"
        or tool_name == "report_chart_build"
    ):
        return False
    request_id = str(payload.get("request_id") or "")
    if request_id and request_id in ledger["request_ids"]:
        return True
    _collect_numeric_records(
        payload.get("data"),
        "data",
        ledger["records"],
        tool_name=tool_name,
        request_id=request_id,
    )
    source = payload.get("source") or {}
    source_item = {
        "label": str(source.get("publisher") or tool_name),
        "as_of_date": str(
            payload.get("as_of_date")
            or payload.get("published_at")
            or ""
        ),
        "request_id": request_id,
        "tool_name": tool_name,
    }
    if source_item not in ledger["source_items"]:
        ledger["source_items"].append(source_item)
    if request_id:
        ledger["request_ids"].append(request_id)
    return True


def _ledger_numeric_values(ledger: dict[str, Any]) -> list[float]:
    values = [
        float(item["value"])
        for item in ledger.get("records", [])
        if isinstance(item, dict)
        and isinstance(item.get("value"), (int, float))
    ]
    # “十亿美元”转写为“亿美元”时存在确定性的十倍单位换算；把该变体加入
    # 白名单，但百分比、贡献拆分等推导仍必须显式调用 calculation_evaluate。
    converted = [value * 10 for value in values]
    return values + converted


def _numeric_is_grounded(value: float, allowed: list[float]) -> bool:
    """Accept exact evidence values and ordinary rounded/absolute renderings."""
    numeric = float(value)
    for known in allowed:
        for candidate in (float(known), abs(float(known))):
            if math.isclose(
                numeric, candidate, rel_tol=1e-9, abs_tol=1e-6
            ):
                return True
            for precision in range(5):
                if math.isclose(
                    numeric,
                    round(candidate, precision),
                    rel_tol=1e-9,
                    abs_tol=10 ** (-precision) / 2,
                ):
                    return True
    return False


def render_storage_evidence_contract(ledger: dict[str, Any]) -> str:
    records = list(ledger.get("records") or [])
    lines = [
        "## 本轮证据账本（宿主硬约束）",
        "最终报告及图表中的定量事实只能使用下列工具返回值，或"
        "calculation_evaluate 已返回的计算结果。不得自行增加市场份额、"
        "出货量、容量、价格、增速、利润率、贡献拆分、预测值或正常区间。",
        "历史年份、季度编号、产品代际名称不受此限制。",
        "",
    ]
    for item in records[:180]:
        lines.append(
            f"- `{item.get('request_id')}` / {item.get('tool_name')} / "
            f"{item.get('path')} = {item.get('value'):g}"
        )
    return "\n".join(lines)


def validate_report_chart_evidence(
    spec: dict[str, Any],
    ledger: dict[str, Any],
) -> list[dict[str, Any]]:
    """Return chart values that cannot be traced to data/calculation tools."""
    allowed = _ledger_numeric_values(ledger)
    unsupported: list[dict[str, Any]] = []
    for series in spec.get("series") or []:
        for index, value in enumerate(series.get("data") or []):
            if value is None:
                continue
            numeric = float(value)
            if not _numeric_is_grounded(numeric, allowed):
                unsupported.append(
                    {
                        "series": str(series.get("name") or ""),
                        "index": index,
                        "value": numeric,
                    }
                )
    for match in _QUANTITATIVE_CLAIM.finditer(str(spec.get("insight") or "")):
        numeric = float(match.group("value"))
        if not _numeric_is_grounded(numeric, allowed):
            unsupported.append(
                {
                    "field": "insight",
                    "value": numeric,
                    "unit": match.group("unit"),
                }
            )
    return unsupported


def report_chart_evidence_error(
    spec: dict[str, Any],
    unsupported: list[dict[str, Any]],
) -> ToolResponse:
    return _json_response(
        {
            "status": "error",
            "data": None,
            "warnings": [
                "图表包含未在市场数据或计算工具结果中出现的数值；"
                "请先取得证据或调用 calculation_evaluate，再重新构建图表。"
            ],
            "chart_id": spec.get("chart_id"),
            "unsupported_values": unsupported[:20],
        }
    )


_QUANTITATIVE_CLAIM = re.compile(
    r"(?<![A-Za-z0-9])(?P<value>-?\d+(?:\.\d+)?)\s*"
    r"(?P<unit>%|个百分点|pct|周|亿美元|亿元|十亿美元|美元/GB|"
    r"万台|亿台|GB|TB|ZB|倍|指数点|点)",
    re.IGNORECASE,
)


def _unsupported_numeric_claims(
    report_text: str,
    ledger: Optional[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not ledger:
        return []
    allowed = _ledger_numeric_values(ledger)
    # Chart series are checked structurally and should not be counted twice.
    prose = _REPORT_CHART_BLOCK.sub(
        lambda match: "\n" * match.group(0).count("\n"), report_text
    )
    # 目录中的“5.3 周期位置”等编号不是定量事实，不能被误判为“5.3周”。
    prose = re.sub(
        r"^##\s+目录\s*$.*?(?=^##\s+(?!目录).+?$)",
        lambda match: "\n" * match.group(0).count("\n"),
        prose,
        flags=re.M | re.S,
    )
    unsupported: list[dict[str, Any]] = []
    for line_number, line in enumerate(prose.splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        for match in _QUANTITATIVE_CLAIM.finditer(line):
            value = float(match.group("value"))
            if _numeric_is_grounded(value, allowed):
                continue
            unsupported.append(
                {
                    "line": line_number,
                    "value": value,
                    "unit": match.group("unit"),
                    "context": line[max(0, match.start() - 45) : match.end() + 45],
                }
            )
    return unsupported


def remove_unsupported_numeric_sentences(
    report_text: str,
    ledger: Optional[dict[str, Any]],
) -> str:
    """Remove sentences containing quantitative claims outside the ledger.

    This is a last-mile safety repair, not a way to manufacture replacement
    facts.  The cleaned report is always audited again before delivery.
    """
    unsupported = _unsupported_numeric_claims(report_text, ledger)
    if not unsupported:
        return report_text
    bad_lines = {int(item["line"]) for item in unsupported}
    lines = report_text.splitlines()
    for line_number in sorted(bad_lines):
        index = line_number - 1
        if not (0 <= index < len(lines)):
            continue
        line = lines[index]
        if line.lstrip().startswith("|") or '"insight"' in line:
            lines[index] = ""
            continue
        segments = re.split(r"(?<=[。！？；])", line)
        kept = []
        for segment in segments:
            probe = _unsupported_numeric_claims(segment, ledger)
            if not probe:
                kept.append(segment)
        lines[index] = "".join(kept).strip()
    return "\n".join(lines)


def render_storage_evidence_tables() -> str:
    """Render a stable, evidence-only table appendix for the final report."""

    def quarter(value: str) -> str:
        return f"{value[:4]}Q{(int(value[5:7]) - 1) // 3 + 1}"

    dates = [quarter(item[0]) for item in _MOCK_SERIES["dram_contract_price_index"]]

    def series_row(label: str, metric_id: str) -> str:
        values = [f"{value:g}" for _, value in _MOCK_SERIES[metric_id]]
        return "| " + " | ".join([label, *values]) + " |"

    header = "| 指标 | " + " | ".join(dates) + " |"
    separator = "|---|" + "---:|" * len(dates)
    filings = _MOCK_FILINGS
    lines = [
        "## 附录：核心数据表",
        "",
        "### 表A1 合约价格指数",
        header,
        separator,
        series_row("DRAM合约价指数", "dram_contract_price_index"),
        series_row("NAND合约价指数", "nand_contract_price_index"),
        "",
        "### 表A2 库存与资本开支",
        header,
        separator,
        series_row("供应商库存周数", "supplier_inventory_weeks"),
        series_row("存储资本开支指数", "memory_capex_index"),
        "",
        "### 表A3 企业级需求指数",
        header,
        separator,
        series_row("企业级SSD需求", "enterprise_ssd_demand_index"),
        series_row("数据中心存储需求", "datacenter_storage_demand_index"),
        "",
        "### 表A4 市场规模",
        header,
        separator,
        series_row("全球存储市场（十亿美元）", "global_memory_market_size_usd_bn"),
        series_row("HBM市场（十亿美元）", "hbm_market_size_usd_bn"),
        "",
        "### 表A5 主要厂商披露索引",
        "| 公司 | 披露日期 | 披露类型 | 核心事项 |",
        "|---|---|---|---|",
    ]
    for item in filings:
        facts = "；".join(
            str(value) for value in (item.get("facts") or {}).values()
        )
        lines.append(
            "| "
            + " | ".join(
                [
                    str(item["company"]),
                    str(item["published_at"]),
                    str(item["filing_type"]),
                    facts,
                ]
            )
            + " |"
        )
    lines.extend(
        [
            "",
            "注：表A1—A4的数据截止日均为2026年6月30日；表A5按披露日期列示。",
            "",
            "## 数据来源",
            "",
            "| 编号 | 来源/资料 | 日期 | 使用范围 |",
            "|---|---|---|---|",
        ]
    )
    metric_labels = {
        "dram_contract_price_index": "DRAM合约价指数季度序列",
        "nand_contract_price_index": "NAND Flash合约价指数季度序列",
        "supplier_inventory_weeks": "主要存储厂商库存周数季度序列",
        "global_memory_market_size_usd_bn": "全球存储芯片市场规模季度序列",
        "hbm_market_size_usd_bn": "HBM市场规模季度序列",
        "enterprise_ssd_demand_index": "企业级SSD需求指数季度序列",
        "datacenter_storage_demand_index": "数据中心存储需求指数季度序列",
        "china_storage_localization_pct": "中国存储产业链综合国产化率季度序列",
        "memory_capex_index": "主要原厂存储资本开支指数季度序列",
    }
    source_rows: list[tuple[str, str, str]] = [
        ("存储行业指标数据库", "2026-06-30", metric_labels[metric_id])
        for metric_id in _MOCK_SERIES
    ]
    source_rows.extend(
        (
            str(item.get("publisher") or "存储行业资讯数据库"),
            str(item["published_at"]),
            str(item["title"]),
        )
        for item in _MOCK_NEWS
    )
    source_rows.extend(
        (
            f"{item['company']} 定期披露",
            str(item["published_at"]),
            str(item["filing_type"]),
        )
        for item in filings
    )
    for index, (source_name, source_date, scope) in enumerate(source_rows, 1):
        lines.append(
            f"| S{index:02d} | {source_name} | {source_date} | {scope} |"
        )
    return "\n".join(lines)


def _normalize_heading(value: str) -> str:
    clean = re.sub(r"[`*_#]", "", str(value or ""))
    clean = re.sub(r"^\s*\d+(?:\.\d+)*[.、]?\s*", "", clean)
    return re.sub(r"[\s：:，,。；;、\-—_/（）()]", "", clean).lower()


def audit_storage_report_output(
    report_text: str,
    theme_id: str,
    evidence_ledger: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Deterministically audit the actual deliverable, not tool-call intent."""
    theme = next(
        (
            item
            for item in list_storage_report_themes()
            if item.get("theme_id") == theme_id
        ),
        None,
    )
    if theme is None:
        return {"passed": False, "errors": [f"未知主题：{theme_id}"]}
    text = str(report_text or "").strip()
    gates = theme.get("quality_gates") or {}
    headings = [
        (len(match.group("marks")), match.group("title").strip())
        for match in re.finditer(
            r"^(?P<marks>#{1,4})\s+(?P<title>.+?)\s*$", text, re.M
        )
    ]
    h2 = [_normalize_heading(title) for level, title in headings if level == 2]
    h3 = [_normalize_heading(title) for level, title in headings if level == 3]
    h4 = [_normalize_heading(title) for level, title in headings if level == 4]
    missing_chapters: list[dict[str, Any]] = []
    missing_sections: list[dict[str, Any]] = []
    missing_subsections: list[dict[str, Any]] = []
    for index, chapter in enumerate(theme.get("outline") or [], 1):
        normalized = _normalize_heading(chapter.get("title") or "")
        if normalized not in h2:
            missing_chapters.append(
                {
                    "index": index,
                    "chapter_id": chapter.get("chapter_id"),
                    "title": chapter.get("title"),
                }
            )
        for section_index, section in enumerate(chapter.get("sections") or [], 1):
            section_normalized = _normalize_heading(section.get("title") or "")
            if section_normalized not in h3:
                missing_sections.append(
                    {
                        "chapter_index": index,
                        "section_index": section_index,
                        "section_id": section.get("section_id"),
                        "title": section.get("title"),
                    }
                )
            for subsection_index, subsection in enumerate(
                section.get("subsections") or [], 1
            ):
                subsection_normalized = _normalize_heading(
                    subsection.get("title") or ""
                )
                if subsection_normalized not in h4:
                    missing_subsections.append(
                        {
                            "chapter_index": index,
                            "section_index": section_index,
                            "subsection_index": subsection_index,
                            "subsection_id": subsection.get("subsection_id"),
                            "title": subsection.get("title"),
                        }
                    )
    chart_blocks = extract_report_chart_blocks(text)
    chart_unsupported: list[dict[str, Any]] = []
    if evidence_ledger:
        for _, _, chart in chart_blocks:
            for item in validate_report_chart_evidence(chart, evidence_ledger):
                chart_unsupported.append(
                    {"chart_id": chart.get("chart_id"), **item}
                )
    table_count = sum(
        1
        for line in text.splitlines()
        if re.fullmatch(r"\s*\|(?:\s*:?-{3,}:?\s*\|)+\s*", line)
    )
    chart_source_items = {
        (
            str(source.get("label") or "").strip(),
            str(source.get("as_of_date") or "").strip(),
            str(source.get("scope") or "").strip(),
        )
        for _, _, chart in chart_blocks
        for source in chart.get("source_refs") or []
        if str(source.get("label") or "").strip()
    }
    lines = text.splitlines()
    source_section_items: set[str] = set()
    in_source_section = False
    source_heading_level = 5
    for line in lines:
        heading_match = re.match(r"^(#{1,4})\s+(.+?)\s*$", line)
        if heading_match:
            level = len(heading_match.group(1))
            title = _normalize_heading(heading_match.group(2))
            if in_source_section and level <= source_heading_level:
                in_source_section = False
            if "数据来源" in title or "资料来源" in title:
                in_source_section = True
                source_heading_level = level
            continue
        if not in_source_section:
            continue
        stripped = line.strip()
        if (
            re.match(r"^(?:[-*+]\s+|\d+[.、]\s+)", stripped)
            or (
                stripped.startswith("|")
                and not re.fullmatch(r"\|(?:\s*:?-{3,}:?\s*\|)+", stripped)
            )
        ):
            source_section_items.add(stripped)
    source_item_count = len(chart_source_items) + len(source_section_items)
    required_final = [
        str(item) for item in gates.get("required_final_sections") or []
    ]
    normalized_heading_text = "|".join(
        _normalize_heading(title) for _, title in headings
    )
    missing_final = [
        item
        for item in required_final
        if _normalize_heading(item) not in normalized_heading_text
    ]
    internal_markers = [
        marker
        for marker in ("is_mock", "mock://", "联调", "RESEARCH_PACKAGE_READY", "system-hint")
        if marker.lower() in text.lower()
    ]
    unsupported_claims = _unsupported_numeric_claims(text, evidence_ledger)
    effective_text = _REPORT_CHART_BLOCK.sub("", text)
    effective_chars = len(re.sub(r"\s+", "", effective_text))
    errors: list[str] = []
    if not text.startswith("# 存储行业"):
        errors.append("缺少规范报告标题")
    if gates.get("toc_required") and not any(
        _normalize_heading(title) == "目录" for _, title in headings
    ):
        errors.append("缺少目录")
    if missing_chapters:
        errors.append(f"缺少或未完成 {len(missing_chapters)} 个一级章节")
    if missing_sections:
        errors.append(f"缺少或未完成 {len(missing_sections)} 个二级节")
    if missing_subsections:
        errors.append(
            f"缺少或未完成 {len(missing_subsections)} 个三级小节"
        )
    if len(chart_blocks) < int(gates.get("minimum_charts") or 0):
        errors.append("可渲染图表数量未达门禁")
    if table_count < int(gates.get("minimum_tables") or 0):
        errors.append("Markdown 表格数量未达门禁")
    if source_item_count < int(gates.get("minimum_source_items") or 0):
        errors.append("可追溯来源条目数量未达门禁")
    if effective_chars < int(gates.get("target_length_min_chars") or 0):
        errors.append("有效正文篇幅未达参考报告门禁")
    if missing_final:
        errors.append("缺少必备结尾章节：" + "、".join(missing_final))
    if internal_markers:
        errors.append("正文泄露内部执行标记")
    if chart_unsupported:
        errors.append("图表包含无证据数值")
    if unsupported_claims:
        errors.append("正文包含无证据定量主张")
    return {
        "passed": not errors,
        "errors": errors,
        "metrics": {
            "effective_chars": effective_chars,
            "h2_count": sum(level == 2 for level, _ in headings),
            "h3_count": sum(level == 3 for level, _ in headings),
            "h4_count": sum(level == 4 for level, _ in headings),
            "chart_count": len(chart_blocks),
            "table_count": table_count,
            "chart_source_item_count": len(chart_source_items),
            "source_section_item_count": len(source_section_items),
            "source_item_count": source_item_count,
        },
        "missing_chapters": missing_chapters,
        "missing_sections": missing_sections,
        "missing_subsections": missing_subsections,
        "missing_final_sections": missing_final,
        "unsupported_chart_values": chart_unsupported[:50],
        "unsupported_numeric_claims": unsupported_claims[:80],
        "internal_markers": internal_markers,
    }


def _json_response(payload: dict[str, Any]) -> ToolResponse:
    return ToolResponse(
        content=[
            TextBlock(
                type="text",
                text=json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            )
        ]
    )


def _request_id(tool_name: str, arguments: dict[str, Any]) -> str:
    canonical = json.dumps(arguments, ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(f"{tool_name}:{canonical}".encode("utf-8")).hexdigest()
    return f"mock-{digest[:16]}"


def _parse_date(value: str, field_name: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} 必须是 YYYY-MM-DD 格式") from exc


def _validate_window(since: str, until: str) -> tuple[date, date]:
    start = _parse_date(since, "since")
    end = _parse_date(until, "until")
    if start > end:
        raise ValueError("since 不能晚于 until")
    return start, end


def _mock_envelope(
    tool_name: str,
    arguments: dict[str, Any],
    data: Any,
    *,
    status: str = "ok",
    as_of_date: Optional[str] = None,
    published_at: Optional[str] = None,
    source_suffix: str,
) -> dict[str, Any]:
    return {
        "status": status,
        "data": data,
        "source": {
            "uri": f"mock://storage-industry/{source_suffix}",
            "publisher": "IntelligentOffice Mock Fixture",
            "source_type": "mock",
        },
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "published_at": published_at,
        "as_of_date": as_of_date,
        "next_cursor": None,
        "is_mock": True,
        "warnings": [],
        "request_id": _request_id(tool_name, arguments),
    }


def storage_analysis_reference_get(reference_id: str) -> ToolResponse:
    """按白名单 reference_id 读取存储行业分析方法资料。

    Args:
        reference_id: 可选值为 scope-and-ontology、analysis-dimensions、
            report-skeletons、reasoning-patterns、source-policy、writing-guide、
            quality-rubric、distillation-provenance。
    """
    requested_id = str(reference_id or "").strip()
    try:
        catalog = json.loads(_REFERENCE_INDEX.read_text(encoding="utf-8"))
        entry = next(
            (
                item
                for item in catalog.get("references", [])
                if item.get("reference_id") == requested_id
            ),
            None,
        )
        if entry is None:
            allowed = [
                item.get("reference_id")
                for item in catalog.get("references", [])
                if item.get("reference_id")
            ]
            return _json_response(
                {
                    "status": "error",
                    "error": "未知 reference_id",
                    "reference_id": requested_id,
                    "allowed_reference_ids": allowed,
                }
            )

        filename = str(entry.get("filename") or "")
        reference_path = (_REFERENCE_INDEX.parent / filename).resolve()
        references_root = _REFERENCE_INDEX.parent.resolve()
        if reference_path.parent != references_root or reference_path.suffix != ".md":
            raise ValueError("reference 索引包含非法路径")

        return _json_response(
            {
                "status": "ok",
                "capability_id": "analysis_reference.get",
                "reference_id": requested_id,
                "title": entry.get("title", requested_id),
                "load_when": entry.get("load_when", ""),
                "content": reference_path.read_text(encoding="utf-8"),
                "source_uri": (
                    "skill://generate-storage-industry-report/references/"
                    f"{filename}"
                ),
                "usage_warning": (
                    "该资料用于分析方法与写作结构，不得把其中的历史报告内容"
                    "当作当前市场事实。"
                ),
            }
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return _json_response(
            {
                "status": "error",
                "error": f"reference 读取失败：{exc}",
                "reference_id": requested_id,
            }
        )


def load_storage_analysis_method_pack(
    reference_ids: tuple[str, ...] = REQUIRED_REPORT_REFERENCE_IDS,
) -> str:
    """通过 reference reader 预加载完整报告所需的方法资料。

    这是宿主侧的确定性阶段门禁，不注册为 LLM 可调用工具。其他非必需资料仍由
    Agent 使用 ``storage_analysis_reference_get`` 按需获取。
    """
    sections: list[str] = []
    for reference_id in reference_ids:
        response = storage_analysis_reference_get(reference_id)
        block = response.content[0]
        response_text = block["text"] if isinstance(block, dict) else block.text
        payload = json.loads(response_text)
        if payload.get("status") != "ok":
            raise RuntimeError(
                f"无法预加载存储行业分析资料 {reference_id}: "
                f"{payload.get('error', 'unknown error')}"
            )
        sections.append(
            f"## {payload.get('title', reference_id)}\n\n{payload['content']}"
        )
    return "\n\n".join(sections)


_MOCK_NEWS = [
    {
        "title": "AI 服务器需求推动 HBM 产能配置继续提升",
        "summary": "主要厂商继续提高 HBM 相关先进封装与产能配置。",
        "published_at": "2026-06-20",
        "publisher": "存储行业资讯数据库",
        "uri": "mock://storage-industry/news/hbm-capacity-20260620",
        "topics": ["HBM", "AI服务器", "供给"],
    },
    {
        "title": "NAND 厂商维持审慎资本开支纪律",
        "summary": "主要厂商优先改善利用率与产品结构，而非全面扩产。",
        "published_at": "2026-05-12",
        "publisher": "存储行业资讯数据库",
        "uri": "mock://storage-industry/news/nand-capex-20260512",
        "topics": ["NAND", "资本开支", "供给"],
    },
    {
        "title": "企业级 SSD 需求增速高于消费级存储",
        "summary": "数据中心更新和 AI 推理负载支撑企业级 SSD 需求。",
        "published_at": "2026-04-08",
        "publisher": "存储行业资讯数据库",
        "uri": "mock://storage-industry/news/enterprise-ssd-20260408",
        "topics": ["企业级SSD", "数据中心", "需求"],
    },
    {
        "title": "HBM4 路线推动堆叠、接口与先进封装协同升级",
        "summary": "HBM 产品迭代由单一颗粒升级转向存储、逻辑底座与先进封装协同，良率和封装能力成为有效供给约束。",
        "published_at": "2026-06-05",
        "publisher": "存储行业资讯数据库",
        "uri": "mock://storage-industry/news/hbm4-roadmap-20260605",
        "topics": ["HBM4", "先进封装", "技术路线"],
    },
    {
        "title": "AI 推理部署扩大高容量内存与企业级 SSD 使用场景",
        "summary": "推理负载从集中式训练集群向更多数据中心扩散，带动大容量内存、缓存层和企业级 SSD 的结构性需求。",
        "published_at": "2026-05-28",
        "publisher": "存储行业资讯数据库",
        "uri": "mock://storage-industry/news/ai-inference-storage-20260528",
        "topics": ["AI推理", "企业级SSD", "需求"],
    },
    {
        "title": "软件定义存储加速资源池化与云边协同",
        "summary": "数据基础设施从专用硬件向资源池化、软件定义和云边协同演进，性能隔离、数据安全和运维复杂度仍是落地约束。",
        "published_at": "2026-05-06",
        "publisher": "数据存储产业资讯数据库",
        "uri": "mock://storage-industry/news/software-defined-storage-20260506",
        "topics": ["软件定义存储", "云边协同", "存储架构"],
    },
    {
        "title": "国产存储产业链由单点替代向平台化产品演进",
        "summary": "国内厂商在颗粒、控制器、模组、设备材料和封测环节推进协同验证，企业级产品认证周期仍长于消费级产品。",
        "published_at": "2026-04-22",
        "publisher": "存储行业资讯数据库",
        "uri": "mock://storage-industry/news/china-storage-platform-20260422",
        "topics": ["国产替代", "控制器", "模组", "产业链"],
    },
    {
        "title": "数据中心存储关注能效、安全与供应链韧性",
        "summary": "容量增长之外，单位数据能耗、跨域安全、可靠性和供应链韧性成为中长期存储基础设施的重要评价维度。",
        "published_at": "2026-03-18",
        "publisher": "数据存储产业资讯数据库",
        "uri": "mock://storage-industry/news/green-secure-storage-20260318",
        "topics": ["绿色存储", "数据安全", "供应链韧性", "2030"],
    },
]


def industry_news_search(
    query: str,
    since: str,
    until: str,
    language: str = "zh-CN",
    limit: int = 10,
    cursor: Optional[str] = None,
) -> ToolResponse:
    """搜索固定日期窗口内的存储行业场景资讯。capability_id=industry_news.search。"""
    arguments = {
        "query": query,
        "since": since,
        "until": until,
        "language": language,
        "limit": limit,
        "cursor": cursor,
    }
    try:
        if not str(query or "").strip():
            raise ValueError("query 不能为空")
        start, end = _validate_window(since, until)
        max_items = max(1, min(int(limit), 100))
        query_text = str(query).strip().lower()
        keywords = [] if query_text in {"all", "*", "全部"} else [
            item.lower() for item in str(query).split() if item.strip()
        ]
        matches = []
        for item in _MOCK_NEWS:
            published = _parse_date(item["published_at"], "published_at")
            haystack = json.dumps(item, ensure_ascii=False).lower()
            if start <= published <= end and (
                not keywords or any(keyword in haystack for keyword in keywords)
            ):
                matches.append(item)
        data = matches[:max_items]
        status = "ok" if data else "empty"
        payload = _mock_envelope(
            "industry_news_search",
            arguments,
            data,
            status=status,
            published_at=data[0]["published_at"] if data else None,
            source_suffix="news",
        )
    except (TypeError, ValueError) as exc:
        payload = _mock_envelope(
            "industry_news_search",
            arguments,
            None,
            status="error",
            source_suffix="news",
        )
        payload["warnings"].append(str(exc))
    return _json_response(payload)


_MOCK_SNAPSHOTS = {
    "dram_contract_price_index": {
        "metric_name": "DRAM 合约价指数",
        "value": 112.4,
        "unit": "2025Q1=100",
        "product": "DRAM",
    },
    "nand_contract_price_index": {
        "metric_name": "NAND Flash 合约价指数",
        "value": 106.8,
        "unit": "2025Q1=100",
        "product": "NAND Flash",
    },
    "supplier_inventory_weeks": {
        "metric_name": "主要存储厂商库存周数",
        "value": 7.2,
        "unit": "周",
        "product": "存储芯片",
    },
    "dram_market_cr3_pct": {
        "metric_name": "DRAM 市场 CR3",
        "value": 94.0,
        "unit": "%",
        "product": "DRAM",
    },
    "hbm_market_size_usd_bn": {
        "metric_name": "HBM 市场规模",
        "value": 35.0,
        "unit": "十亿美元",
        "product": "HBM",
    },
    "global_memory_market_size_usd_bn": {
        "metric_name": "全球存储芯片市场规模",
        "value": 198.0,
        "unit": "十亿美元",
        "product": "DRAM 与 NAND Flash",
    },
    "hbm_demand_growth_pct": {
        "metric_name": "HBM 需求同比增速",
        "value": 50.0,
        "unit": "%",
        "product": "HBM",
    },
    "enterprise_ssd_demand_index": {
        "metric_name": "企业级 SSD 需求指数",
        "value": 138.0,
        "unit": "2025Q1=100",
        "product": "企业级 SSD",
    },
    "ai_server_storage_content_index": {
        "metric_name": "AI 服务器单机存储价值量指数",
        "value": 175.0,
        "unit": "传统服务器=100",
        "product": "服务器存储",
    },
    "datacenter_storage_demand_index": {
        "metric_name": "数据中心存储需求指数",
        "value": 142.0,
        "unit": "2025Q1=100",
        "product": "数据中心存储",
    },
    "china_storage_localization_pct": {
        "metric_name": "中国存储产业链综合国产化率",
        "value": 24.0,
        "unit": "%",
        "product": "存储产业链",
    },
    "memory_capex_index": {
        "metric_name": "主要原厂存储资本开支指数",
        "value": 109.0,
        "unit": "2025Q1=100",
        "product": "存储芯片",
    },
}


def market_data_snapshot(
    metric_id: str,
    as_of_date: str,
    geography: str = "全球",
    product: str = "",
) -> ToolResponse:
    """获取存储行业场景指标快照。capability_id=market_data.snapshot。"""
    arguments = {
        "metric_id": metric_id,
        "as_of_date": as_of_date,
        "geography": geography,
        "product": product,
    }
    try:
        _parse_date(as_of_date, "as_of_date")
        requested_metric = str(metric_id or "").strip()
        if requested_metric in {"all", "*", "全部"}:
            data = [
                {
                    **metric,
                    "metric_id": metric_name,
                    "geography": geography,
                    "observation_date": "2026-06-30",
                }
                for metric_name, metric in _MOCK_SNAPSHOTS.items()
            ]
        else:
            metric = _MOCK_SNAPSHOTS.get(requested_metric)
            data = (
                {
                    **metric,
                    "metric_id": requested_metric,
                    "geography": geography,
                    "observation_date": "2026-06-30",
                }
                if metric is not None
                else None
            )
        payload = _mock_envelope(
            "market_data_snapshot",
            arguments,
            data,
            status="ok" if data else "empty",
            as_of_date="2026-06-30" if data else as_of_date,
            source_suffix=f"snapshot/{metric_id or 'unknown'}",
        )
    except ValueError as exc:
        payload = _mock_envelope(
            "market_data_snapshot",
            arguments,
            None,
            status="error",
            as_of_date=None,
            source_suffix="snapshot/error",
        )
        payload["warnings"].append(str(exc))
    return _json_response(payload)


_MOCK_SERIES = {
    "dram_contract_price_index": [
        ("2025-03-31", 100.0),
        ("2025-06-30", 96.0),
        ("2025-09-30", 98.5),
        ("2025-12-31", 103.0),
        ("2026-03-31", 108.5),
        ("2026-06-30", 112.4),
    ],
    "nand_contract_price_index": [
        ("2025-03-31", 100.0),
        ("2025-06-30", 94.0),
        ("2025-09-30", 95.5),
        ("2025-12-31", 99.0),
        ("2026-03-31", 103.2),
        ("2026-06-30", 106.8),
    ],
    "supplier_inventory_weeks": [
        ("2025-03-31", 10.8),
        ("2025-06-30", 10.1),
        ("2025-09-30", 9.2),
        ("2025-12-31", 8.5),
        ("2026-03-31", 7.8),
        ("2026-06-30", 7.2),
    ],
    "global_memory_market_size_usd_bn": [
        ("2025-03-31", 150.0),
        ("2025-06-30", 154.0),
        ("2025-09-30", 162.0),
        ("2025-12-31", 171.0),
        ("2026-03-31", 184.0),
        ("2026-06-30", 198.0),
    ],
    "hbm_market_size_usd_bn": [
        ("2025-03-31", 20.0),
        ("2025-06-30", 23.0),
        ("2025-09-30", 26.0),
        ("2025-12-31", 29.0),
        ("2026-03-31", 32.0),
        ("2026-06-30", 35.0),
    ],
    "enterprise_ssd_demand_index": [
        ("2025-03-31", 100.0),
        ("2025-06-30", 104.0),
        ("2025-09-30", 111.0),
        ("2025-12-31", 119.0),
        ("2026-03-31", 128.0),
        ("2026-06-30", 138.0),
    ],
    "datacenter_storage_demand_index": [
        ("2025-03-31", 100.0),
        ("2025-06-30", 106.0),
        ("2025-09-30", 114.0),
        ("2025-12-31", 123.0),
        ("2026-03-31", 132.0),
        ("2026-06-30", 142.0),
    ],
    "china_storage_localization_pct": [
        ("2025-03-31", 17.0),
        ("2025-06-30", 18.0),
        ("2025-09-30", 19.5),
        ("2025-12-31", 21.0),
        ("2026-03-31", 22.5),
        ("2026-06-30", 24.0),
    ],
    "memory_capex_index": [
        ("2025-03-31", 100.0),
        ("2025-06-30", 96.0),
        ("2025-09-30", 98.0),
        ("2025-12-31", 101.0),
        ("2026-03-31", 105.0),
        ("2026-06-30", 109.0),
    ],
}


def market_data_series(
    metric_id: str,
    start_date: str,
    end_date: str,
    frequency: str = "quarterly",
    geography: str = "全球",
    product: str = "",
) -> ToolResponse:
    """获取存储行业场景时间序列。capability_id=market_data.series。"""
    arguments = {
        "metric_id": metric_id,
        "start_date": start_date,
        "end_date": end_date,
        "frequency": frequency,
        "geography": geography,
        "product": product,
    }
    try:
        start, end = _validate_window(start_date, end_date)
        requested_metric = str(metric_id or "").strip()
        metric_ids = (
            list(_MOCK_SERIES)
            if requested_metric in {"all", "*", "全部"}
            else [requested_metric]
        )
        series_data = []
        for current_metric in metric_ids:
            points = [
                {"date": point_date, "value": value}
                for point_date, value in _MOCK_SERIES.get(current_metric, [])
                if start <= _parse_date(point_date, "point_date") <= end
            ]
            if points:
                series_data.append(
                    {
                        "metric_id": current_metric,
                        "frequency": frequency,
                        "geography": geography,
                        "product": product,
                        "points": points,
                    }
                )
        data = series_data if requested_metric in {"all", "*", "全部"} else (
            series_data[0] if series_data else None
        )
        latest_date = max(
            (item["points"][-1]["date"] for item in series_data),
            default=end_date,
        )
        payload = _mock_envelope(
            "market_data_series",
            arguments,
            data,
            status="ok" if series_data else "empty",
            as_of_date=latest_date,
            source_suffix=f"series/{metric_id or 'unknown'}",
        )
    except ValueError as exc:
        payload = _mock_envelope(
            "market_data_series",
            arguments,
            None,
            status="error",
            source_suffix="series/error",
        )
        payload["warnings"].append(str(exc))
    return _json_response(payload)


_MOCK_FILINGS = [
    {
        "company": "Samsung Electronics",
        "filing_type": "earnings-call",
        "published_at": "2026-04-30",
        "facts": {
            "memory_capex_policy": "资本开支优先投向先进制程与 HBM",
            "inventory_comment": "库存结构继续改善",
        },
        "uri": "mock://storage-industry/filings/samsung-2026q1",
    },
    {
        "company": "SK hynix",
        "filing_type": "earnings-call",
        "published_at": "2026-04-25",
        "facts": {
            "hbm_comment": "HBM 需求保持强劲",
            "supply_policy": "常规 DRAM 扩产保持审慎",
        },
        "uri": "mock://storage-industry/filings/skhynix-2026q1",
    },
    {
        "company": "Micron",
        "filing_type": "quarterly-report",
        "published_at": "2026-03-28",
        "facts": {
            "gross_margin_trend": "产品组合改善带动毛利率修复",
            "capex_policy": "先进节点投资优先",
        },
        "uri": "mock://storage-industry/filings/micron-2026fyq2",
    },
]


def company_filings_search(
    company: str,
    since: str,
    until: str,
    filing_type: str = "",
    limit: int = 10,
) -> ToolResponse:
    """查询存储厂商场景披露。capability_id=company_filings.search。"""
    arguments = {
        "company": company,
        "since": since,
        "until": until,
        "filing_type": filing_type,
        "limit": limit,
    }
    try:
        if not str(company or "").strip():
            raise ValueError("company 不能为空")
        start, end = _validate_window(since, until)
        company_query = company.strip().lower()
        filing_query = filing_type.strip().lower()
        all_companies = company_query in {"all", "*", "全部", "主要厂商"}
        matches = [
            item
            for item in _MOCK_FILINGS
            if (all_companies or company_query in item["company"].lower())
            and start <= _parse_date(item["published_at"], "published_at") <= end
            and (not filing_query or filing_query == item["filing_type"].lower())
        ][: max(1, min(int(limit), 100))]
        payload = _mock_envelope(
            "company_filings_search",
            arguments,
            matches,
            status="ok" if matches else "empty",
            published_at=matches[0]["published_at"] if matches else None,
            source_suffix="filings",
        )
    except (TypeError, ValueError) as exc:
        payload = _mock_envelope(
            "company_filings_search",
            arguments,
            None,
            status="error",
            source_suffix="filings",
        )
        payload["warnings"].append(str(exc))
    return _json_response(payload)


_BINARY_OPERATORS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: lambda left, right: left + right,
    ast.Sub: lambda left, right: left - right,
    ast.Mult: lambda left, right: left * right,
    ast.Div: lambda left, right: left / right,
    ast.Mod: lambda left, right: left % right,
    ast.Pow: lambda left, right: left**right,
}
_UNARY_OPERATORS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: lambda value: value,
    ast.USub: lambda value: -value,
}


def _evaluate_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _evaluate_node(node.body)
    if isinstance(node, ast.Constant) and type(node.value) in {int, float}:
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPERATORS:
        left = _evaluate_node(node.left)
        right = _evaluate_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 12:
            raise ValueError("指数绝对值不能超过 12")
        return _BINARY_OPERATORS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPERATORS:
        return _UNARY_OPERATORS[type(node.op)](_evaluate_node(node.operand))
    raise ValueError("表达式仅支持数字、括号及 + - * / % ** 运算")


def calculation_evaluate(expression: str, precision: int = 4) -> ToolResponse:
    """安全计算数值表达式。capability_id=calculation.evaluate；不执行代码或函数调用。"""
    arguments = {"expression": expression, "precision": precision}
    try:
        source = str(expression or "").strip()
        if not source or len(source) > 500:
            raise ValueError("expression 不能为空且长度不能超过 500")
        digits = int(precision)
        if not 0 <= digits <= 12:
            raise ValueError("precision 必须在 0 到 12 之间")
        tree = ast.parse(source, mode="eval")
        result = _evaluate_node(tree)
        if not math.isfinite(result) or abs(result) > 1e100:
            raise ValueError("计算结果超出允许范围")
        payload = {
            "status": "ok",
            "data": {
                "expression": source,
                "value": round(result, digits),
                "precision": digits,
            },
            "source": {
                "uri": "local://storage-industry/safe-calculator",
                "publisher": "IntelligentOffice",
                "source_type": "deterministic-calculation",
            },
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "published_at": None,
            "as_of_date": None,
            "next_cursor": None,
            "is_mock": False,
            "warnings": [],
            "request_id": _request_id("calculation_evaluate", arguments).replace(
                "mock-", "local-", 1
            ),
        }
    except (SyntaxError, TypeError, ValueError, ZeroDivisionError, OverflowError) as exc:
        payload = {
            "status": "error",
            "data": None,
            "source": {
                "uri": "local://storage-industry/safe-calculator",
                "publisher": "IntelligentOffice",
                "source_type": "deterministic-calculation",
            },
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "published_at": None,
            "as_of_date": None,
            "next_cursor": None,
            "is_mock": False,
            "warnings": [str(exc)],
            "request_id": _request_id("calculation_evaluate", arguments).replace(
                "mock-", "local-", 1
            ),
        }
    return _json_response(payload)


def _parse_json_array(value: str, field_name: str) -> list[Any]:
    try:
        parsed = json.loads(str(value or ""))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{field_name} 必须是合法 JSON 数组") from exc
    if not isinstance(parsed, list):
        raise ValueError(f"{field_name} 必须是 JSON 数组")
    return parsed


def validate_report_chart_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """校验安全图表子集；不接受任意 ECharts option、HTML 或 JavaScript。"""
    allowed_keys = {
        "schema_version",
        "renderer",
        "chart_id",
        "chart_type",
        "title",
        "subtitle",
        "unit",
        "x_axis_name",
        "y_axis_name",
        "categories",
        "series",
        "waterfall_roles",
        "source_refs",
        "insight",
    }
    unknown = sorted(set(spec) - allowed_keys)
    if unknown:
        raise ValueError(f"图表包含不允许的字段：{', '.join(unknown)}")
    if spec.get("schema_version") != REPORT_CHART_SCHEMA_VERSION:
        raise ValueError("schema_version 必须是 industry-report-chart/v1")
    if spec.get("renderer") != "echarts":
        raise ValueError("renderer 必须是 echarts")
    chart_id = str(spec.get("chart_id") or "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", chart_id):
        raise ValueError("chart_id 只能包含字母、数字、下划线和连字符")
    chart_type = str(spec.get("chart_type") or "")
    if chart_type not in REPORT_CHART_TYPES:
        raise ValueError(f"不支持的 chart_type：{chart_type}")
    for field_name, maximum in (
        ("title", 160),
        ("subtitle", 240),
        ("unit", 32),
        ("x_axis_name", 64),
        ("y_axis_name", 64),
        ("insight", 500),
    ):
        value = str(spec.get(field_name) or "")
        if field_name in {"title", "insight"} and not value.strip():
            raise ValueError(f"{field_name} 不能为空")
        if len(value) > maximum:
            raise ValueError(f"{field_name} 长度不能超过 {maximum}")
        if re.search(r"<\s*/?\s*(?:script|iframe)|javascript:", value, re.I):
            raise ValueError(f"{field_name} 包含不安全内容")
    categories = spec.get("categories")
    if not isinstance(categories, list) or not 1 <= len(categories) <= 120:
        raise ValueError("categories 必须包含 1—120 个分类")
    if any(not isinstance(item, str) or len(item) > 80 for item in categories):
        raise ValueError("categories 只能包含长度不超过 80 的字符串")
    series = spec.get("series")
    if not isinstance(series, list) or not 1 <= len(series) <= 12:
        raise ValueError("series 必须包含 1—12 个序列")
    for item in series:
        if not isinstance(item, dict) or set(item) - {"name", "unit", "data"}:
            raise ValueError("series 仅允许 name、unit、data 字段")
        if not str(item.get("name") or "").strip():
            raise ValueError("series.name 不能为空")
        data = item.get("data")
        if not isinstance(data, list) or len(data) != len(categories):
            raise ValueError("每个 series.data 的长度必须与 categories 一致")
        for value in data:
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))
            ):
                raise ValueError("series.data 只能包含有限数值或 null")
    waterfall_roles = spec.get("waterfall_roles")
    if chart_type == "waterfall":
        if (
            not isinstance(waterfall_roles, list)
            or len(waterfall_roles) != len(categories)
            or any(
                role not in {"start", "increase", "decrease", "total"}
                for role in waterfall_roles
            )
        ):
            raise ValueError(
                "waterfall 图必须提供与 categories 等长的 waterfall_roles"
            )
    elif waterfall_roles not in (None, []):
        raise ValueError("只有 waterfall 图可以提供 waterfall_roles")
    source_refs = spec.get("source_refs")
    if not isinstance(source_refs, list) or not 1 <= len(source_refs) <= 12:
        raise ValueError("source_refs 必须包含 1—12 个来源")
    for source in source_refs:
        if not isinstance(source, dict) or set(source) - {
            "label",
            "as_of_date",
            "scope",
            "uri",
        }:
            raise ValueError(
                "source_refs 仅允许 label、as_of_date、scope、uri 字段"
            )
        if not str(source.get("label") or "").strip():
            raise ValueError("source_refs.label 不能为空")
        label = str(source.get("label") or "")
        if len(label) > 200 or re.search(
            r"<\s*/?\s*(?:script|iframe)|javascript:", label, re.I
        ):
            raise ValueError("source_refs.label 包含不安全内容或过长")
        if re.search(r"mock|联调|模拟数据", label, re.I):
            raise ValueError("source_refs.label 不得包含内部数据实现标记")
        if not str(source.get("as_of_date") or "").strip():
            raise ValueError("source_refs.as_of_date 不能为空")
        scope = str(source.get("scope") or "").strip()
        if not scope or len(scope) > 200:
            raise ValueError("source_refs.scope 不能为空且不能超过 200 字符")
        if re.search(r"mock|联调|模拟数据", scope, re.I):
            raise ValueError("source_refs.scope 不得包含内部数据实现标记")
        uri = str(source.get("uri") or "").strip()
        if uri and not re.fullmatch(r"https?://[^\s]+", uri, re.I):
            raise ValueError("source_refs.uri 仅允许公开的 http/https 链接")
    return spec


def render_report_chart_block(spec: dict[str, Any]) -> str:
    canonical = validate_report_chart_spec(dict(spec))
    return (
        "```industry-chart\n"
        + json.dumps(canonical, ensure_ascii=False, separators=(",", ":"))
        + "\n```"
    )


def extract_report_chart_blocks(
    text: str,
) -> list[tuple[int, int, dict[str, Any]]]:
    blocks: list[tuple[int, int, dict[str, Any]]] = []
    for match in _REPORT_CHART_BLOCK.finditer(str(text or "")):
        try:
            spec = json.loads(match.group("payload"))
            if isinstance(spec, dict):
                blocks.append(
                    (match.start(), match.end(), validate_report_chart_spec(spec))
                )
        except (json.JSONDecodeError, ValueError):
            continue
    return blocks


def report_chart_spec_from_response(response: Any) -> Optional[dict[str, Any]]:
    try:
        content = getattr(response, "content", response)
        if isinstance(content, list) and content:
            block = content[0]
            text = block.get("text", "") if isinstance(block, dict) else block.text
        elif isinstance(content, str):
            text = content
        else:
            return None
        payload = json.loads(text)
        chart = (payload.get("data") or {}).get("chart")
        if payload.get("status") != "ok" or not isinstance(chart, dict):
            return None
        return validate_report_chart_spec(chart)
    except (AttributeError, json.JSONDecodeError, TypeError, ValueError):
        return None


def is_successful_report_chart_response(response: Any) -> bool:
    return report_chart_spec_from_response(response) is not None


def report_chart_build(
    chart_id: str,
    chart_type: str,
    title: str,
    categories_json: str,
    series_json: str,
    source_refs_json: str,
    insight: str,
    subtitle: str = "",
    unit: str = "",
    x_axis_name: str = "",
    y_axis_name: str = "",
    waterfall_roles_json: str = "[]",
) -> ToolResponse:
    """构建前端可渲染的安全图表。capability_id=report_chart.compose。"""
    arguments = {
        "chart_id": chart_id,
        "chart_type": chart_type,
        "title": title,
        "categories_json": categories_json,
        "series_json": series_json,
        "source_refs_json": source_refs_json,
        "insight": insight,
        "subtitle": subtitle,
        "unit": unit,
        "x_axis_name": x_axis_name,
        "y_axis_name": y_axis_name,
        "waterfall_roles_json": waterfall_roles_json,
    }
    try:
        spec = {
            "schema_version": REPORT_CHART_SCHEMA_VERSION,
            "renderer": "echarts",
            "chart_id": str(chart_id or "").strip(),
            "chart_type": str(chart_type or "").strip(),
            "title": str(title or "").strip(),
            "subtitle": str(subtitle or "").strip(),
            "unit": str(unit or "").strip(),
            "x_axis_name": str(x_axis_name or "").strip(),
            "y_axis_name": str(y_axis_name or "").strip(),
            "categories": _parse_json_array(categories_json, "categories_json"),
            "series": _parse_json_array(series_json, "series_json"),
            "source_refs": _parse_json_array(source_refs_json, "source_refs_json"),
            "insight": str(insight or "").strip(),
        }
        waterfall_roles = _parse_json_array(
            waterfall_roles_json, "waterfall_roles_json"
        )
        if waterfall_roles:
            spec["waterfall_roles"] = waterfall_roles
        validate_report_chart_spec(spec)
        data: Optional[dict[str, Any]] = {
            "chart": spec,
            "markdown_block": render_report_chart_block(spec),
        }
        status = "ok"
        warnings: list[str] = []
    except (TypeError, ValueError) as exc:
        data = None
        status = "error"
        warnings = [str(exc)]
    payload = {
        "status": status,
        "data": data,
        "source": {
            "uri": "local://storage-industry/report-chart-builder",
            "publisher": "IntelligentOffice",
            "source_type": "deterministic-render-contract",
        },
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "published_at": None,
        "as_of_date": None,
        "next_cursor": None,
        "is_mock": False,
        "warnings": warnings,
        "request_id": _request_id("report_chart_build", arguments).replace(
            "mock-", "local-", 1
        ),
    }
    return _json_response(payload)


def _prepared_chart_call(
    *,
    chart_id: str,
    title: str,
    series_metrics: list[tuple[str, str]],
    insight: str,
    chart_type: str = "line",
    unit: str = "指数",
) -> dict[str, Any]:
    first_metric = series_metrics[0][0]
    dates = [item[0] for item in _MOCK_SERIES[first_metric]]
    categories = [
        f"{item[:4]}Q{(int(item[5:7]) - 1) // 3 + 1}" for item in dates
    ]
    series = [
        {
            "name": label,
            "data": [value for _, value in _MOCK_SERIES[metric_id]],
        }
        for metric_id, label in series_metrics
    ]
    arguments = {
        "chart_id": chart_id,
        "chart_type": chart_type,
        "title": title,
        "categories_json": json.dumps(categories, ensure_ascii=False),
        "series_json": json.dumps(series, ensure_ascii=False),
        "source_refs_json": json.dumps(
            [
                {
                    "label": "存储行业指标数据库",
                    "as_of_date": "2026-06-30",
                    "scope": title,
                }
            ],
            ensure_ascii=False,
        ),
        "insight": insight,
        "subtitle": "2025Q1—2026Q2，全球市场",
        "unit": unit,
        "x_axis_name": "季度",
        "y_axis_name": unit,
        "waterfall_roles_json": "[]",
    }
    return {
        "name": "report_chart_build",
        "arguments": arguments,
        "response": report_chart_build(**arguments),
    }


def _prepared_point_chart_call(
    *,
    chart_id: str,
    title: str,
    categories: list[str],
    series: list[dict[str, Any]],
    insight: str,
    unit: str,
    subtitle: str = "数据截止2026年6月30日",
) -> dict[str, Any]:
    arguments = {
        "chart_id": chart_id,
        "chart_type": "bar",
        "title": title,
        "categories_json": json.dumps(categories, ensure_ascii=False),
        "series_json": json.dumps(series, ensure_ascii=False),
        "source_refs_json": json.dumps(
            [
                {
                    "label": "存储行业指标数据库与计算结果",
                    "as_of_date": "2026-06-30",
                    "scope": title,
                }
            ],
            ensure_ascii=False,
        ),
        "insight": insight,
        "subtitle": subtitle,
        "unit": unit,
        "x_axis_name": "比较维度",
        "y_axis_name": unit,
        "waterfall_roles_json": "[]",
    }
    return {
        "name": "report_chart_build",
        "arguments": arguments,
        "response": report_chart_build(**arguments),
    }


def prepare_storage_report_runtime_inputs(
    theme_id: str,
) -> list[dict[str, Any]]:
    """Prepare the fixed demo evidence in one host phase.

    The returned calls are still emitted as normal tool events.  Moving their
    deterministic orchestration out of the LLM loop avoids one model round trip
    per fixed tool while preserving user-visible progress and tool provenance.
    """
    calls: list[dict[str, Any]] = []

    def add(name: str, arguments: dict[str, Any], response: ToolResponse) -> None:
        calls.append(
            {"name": name, "arguments": arguments, "response": response}
        )

    snapshot_args = {
        "metric_id": "all",
        "as_of_date": "2026-06-30",
        "geography": "全球",
        "product": "",
    }
    add(
        "market_data_snapshot",
        snapshot_args,
        market_data_snapshot(**snapshot_args),
    )
    series_args = {
        "metric_id": "all",
        "start_date": "2025-03-31",
        "end_date": "2026-06-30",
        "frequency": "quarterly",
        "geography": "全球",
        "product": "",
    }
    add("market_data_series", series_args, market_data_series(**series_args))
    news_args = {
        "query": "all",
        "since": "2026-01-01",
        "until": "2026-06-30",
        "language": "zh-CN",
        "limit": 20,
        "cursor": None,
    }
    add("industry_news_search", news_args, industry_news_search(**news_args))
    filing_args = {
        "company": "all",
        "since": "2026-01-01",
        "until": "2026-06-30",
        "filing_type": "",
        "limit": 20,
    }
    add(
        "company_filings_search",
        filing_args,
        company_filings_search(**filing_args),
    )
    for expression in (
        "(112.4-96)/96*100",
        "(106.8-94)/94*100",
        "(7.2-10.8)/10.8*100",
        "(198-150)/150*100",
        "(35-20)/20*100",
        "(142-100)/100*100",
        "(138-100)/100*100",
        "(109-100)/100*100",
        "20/150*100",
        "35/198*100",
        "10.8-7.2",
        "175/100",
    ):
        calculation_args = {"expression": expression, "precision": 4}
        add(
            "calculation_evaluate",
            calculation_args,
            calculation_evaluate(**calculation_args),
        )

    charts = [
        _prepared_chart_call(
            chart_id="contract-price-trend",
            title="DRAM与NAND合约价指数走势",
            series_metrics=[
                ("dram_contract_price_index", "DRAM合约价指数"),
                ("nand_contract_price_index", "NAND合约价指数"),
            ],
            insight="两类合约价均在2025Q2触底，此后连续回升。",
        ),
        _prepared_chart_call(
            chart_id="supplier-inventory-trend",
            title="主要存储厂商库存周数",
            series_metrics=[
                ("supplier_inventory_weeks", "供应商库存周数")
            ],
            insight="库存周数由10.8周降至7.2周，供给端库存压力缓解。",
            unit="周",
        ),
        _prepared_chart_call(
            chart_id="market-and-hbm-size",
            title="全球存储市场与HBM市场规模",
            series_metrics=[
                ("global_memory_market_size_usd_bn", "全球存储市场"),
                ("hbm_market_size_usd_bn", "HBM市场"),
            ],
            insight="整体市场与HBM市场同步扩张，HBM增量更为突出。",
            chart_type="bar",
            unit="十亿美元",
        ),
        _prepared_chart_call(
            chart_id="enterprise-demand-trend",
            title="企业级SSD与数据中心存储需求指数",
            series_metrics=[
                ("enterprise_ssd_demand_index", "企业级SSD需求"),
                ("datacenter_storage_demand_index", "数据中心存储需求"),
            ],
            insight="企业级SSD和数据中心存储需求保持连续上行。",
        ),
        _prepared_chart_call(
            chart_id="memory-capex-trend",
            title="主要原厂存储资本开支指数",
            series_metrics=[("memory_capex_index", "存储资本开支指数")],
            insight="资本开支指数在2025Q2收缩后温和恢复。",
        ),
        _prepared_chart_call(
            chart_id="localization-trend",
            title="中国存储产业链综合国产化率",
            series_metrics=[
                ("china_storage_localization_pct", "综合国产化率")
            ],
            insight="综合国产化率在观察期内持续提升。",
            unit="%",
        ),
        _prepared_chart_call(
            chart_id="demand-and-capex-comparison",
            title="数据中心需求与原厂资本开支对比",
            series_metrics=[
                ("datacenter_storage_demand_index", "数据中心需求指数"),
                ("memory_capex_index", "资本开支指数"),
            ],
            insight="需求指数上行速度快于资本开支指数，供需仍偏紧平衡。",
        ),
        _prepared_point_chart_call(
            chart_id="price-rebound-comparison",
            title="DRAM与NAND较周期低点反弹幅度",
            categories=["DRAM", "NAND"],
            series=[{"name": "较低点反弹", "data": [17.08, 13.62]}],
            insight="DRAM较低点反弹17.08%，高于NAND的13.62%。",
            unit="%",
        ),
        _prepared_point_chart_call(
            chart_id="inventory-normalization-comparison",
            title="供应商库存周数起点与期末对比",
            categories=["2025Q1", "2026Q2"],
            series=[{"name": "库存周数", "data": [10.8, 7.2]}],
            insight="供应商库存由10.8周降至7.2周，累计减少3.6周。",
            unit="周",
        ),
        _prepared_point_chart_call(
            chart_id="hbm-market-share-trend",
            title="HBM市场规模占全球存储市场比重",
            categories=["2025Q1", "2026Q2"],
            series=[{"name": "HBM规模占比", "data": [13.33, 17.68]}],
            insight="HBM市场规模占比由13.33%升至17.68%。",
            unit="%",
        ),
        _prepared_point_chart_call(
            chart_id="demand-growth-comparison",
            title="企业级需求与资本开支增幅对比",
            categories=["企业级SSD", "数据中心存储", "原厂资本开支"],
            series=[{"name": "观察期增幅", "data": [42, 38, 9]}],
            insight="企业级SSD和数据中心需求分别增长42%和38%，均快于资本开支的9%。",
            unit="%",
        ),
        _prepared_point_chart_call(
            chart_id="price-bottom-current-comparison",
            title="DRAM与NAND低点及当前价格指数",
            categories=["DRAM", "NAND"],
            series=[
                {"name": "2025Q2低点", "data": [96, 94]},
                {"name": "2026Q2", "data": [112.4, 106.8]},
            ],
            insight="DRAM与NAND价格指数均已显著高于2025Q2低点。",
            unit="指数",
        ),
    ]
    charts_by_id = {
        item["arguments"]["chart_id"]: item for item in charts
    }
    chart_orders = {
        "cycle": [
            "contract-price-trend",
            "supplier-inventory-trend",
            "market-and-hbm-size",
            "enterprise-demand-trend",
            "memory-capex-trend",
            "demand-and-capex-comparison",
            "localization-trend",
            "price-rebound-comparison",
            "inventory-normalization-comparison",
            "hbm-market-share-trend",
            "demand-growth-comparison",
            "price-bottom-current-comparison",
        ],
        "technology": [
            "market-and-hbm-size",
            "enterprise-demand-trend",
            "contract-price-trend",
            "supplier-inventory-trend",
            "memory-capex-trend",
            "demand-and-capex-comparison",
            "localization-trend",
            "hbm-market-share-trend",
            "demand-growth-comparison",
            "price-rebound-comparison",
            "price-bottom-current-comparison",
            "inventory-normalization-comparison",
        ],
        "domestic": [
            "localization-trend",
            "memory-capex-trend",
            "market-and-hbm-size",
            "enterprise-demand-trend",
            "demand-and-capex-comparison",
            "contract-price-trend",
            "supplier-inventory-trend",
            "demand-growth-comparison",
            "hbm-market-share-trend",
            "price-rebound-comparison",
            "inventory-normalization-comparison",
            "price-bottom-current-comparison",
        ],
        "application": [
            "enterprise-demand-trend",
            "market-and-hbm-size",
            "demand-and-capex-comparison",
            "localization-trend",
            "contract-price-trend",
            "memory-capex-trend",
            "supplier-inventory-trend",
            "hbm-market-share-trend",
            "demand-growth-comparison",
            "price-bottom-current-comparison",
            "price-rebound-comparison",
            "inventory-normalization-comparison",
        ],
    }
    theme = next(
        (
            item
            for item in list_storage_report_themes()
            if item.get("theme_id") == theme_id
        ),
        {},
    )
    boundary = theme.get("scope_boundary") or {}
    theme_text = " ".join(
        str(value)
        for value in [
            theme.get("name"),
            theme.get("description"),
            boundary.get("primary_decision_task"),
            *(boundary.get("included_topics") or []),
        ]
        if value
    )
    route_keywords = {
        "cycle": ("周期", "供需", "景气", "价格", "库存", "资本开支"),
        "technology": ("技术", "HBM", "AI", "架构", "产品演进", "制程"),
        "domestic": ("国产", "中国", "自主可控", "产业链", "本土"),
        "application": ("应用", "数据存储", "软件定义", "分布式", "生态"),
    }
    route_scores = {
        route: sum(keyword.lower() in theme_text.lower() for keyword in keywords)
        for route, keywords in route_keywords.items()
    }
    best_route = max(route_scores, key=route_scores.get) if theme_text else ""
    default_order = [item["arguments"]["chart_id"] for item in charts]
    ordered_ids = (
        chart_orders[best_route]
        if best_route and route_scores[best_route] > 0
        else default_order
    )
    minimum_charts = max(
        int(
            get_storage_report_quality_gates(theme_id).get("minimum_charts")
            or 0
        ),
        1,
    )
    calls.extend(
        charts_by_id[chart_id]
        for chart_id in ordered_ids[:minimum_charts]
    )
    return calls


def register_storage_industry_report_tools(toolkit) -> None:
    """注册报告数据、计算与图表工具；方法资料由宿主预加载。"""
    tools = (
        (
            industry_news_search,
            "industry_news_search",
            "实现 industry_news.search：搜索指定日期窗口内的存储行业资讯。"
            "query=all 可一次返回全部可用信息。",
        ),
        (
            market_data_snapshot,
            "market_data_snapshot",
            "实现 market_data.snapshot：获取存储行业指标在指定日期的快照；"
            "metric_id=all 可一次返回全部可用指标。",
        ),
        (
            market_data_series,
            "market_data_series",
            "实现 market_data.series：获取存储行业指标时间序列；"
            "metric_id=all 可一次返回全部可用序列。",
        ),
        (
            company_filings_search,
            "company_filings_search",
            "实现 company_filings.search：查询存储厂商在指定日期窗口内的披露；"
            "company=all 可一次返回全部可用厂商。",
        ),
        (
            calculation_evaluate,
            "calculation_evaluate",
            "实现 calculation.evaluate：安全计算数值表达式，不执行代码或函数调用。",
        ),
        (
            report_chart_build,
            "report_chart_build",
            "实现 report_chart.compose：把核验后的分类、数值序列和来源编译为"
            "industry-report-chart/v1 安全图表块；每张图调用一次。",
        ),
    )
    for tool_func, name, description in tools:
        toolkit.register_tool_function(
            tool_func=tool_func,
            func_name=name,
            func_description=description,
        )


# 供 ToolService 的启动期自动发现使用；请求期仍由 local_tools/registry.py 注册。
TOOL_BUNDLES = {
    "storage_industry_report": {
        "register": register_storage_industry_report_tools,
        "description": "存储行业研究报告数据、计算与图表工具集合",
    }
}
