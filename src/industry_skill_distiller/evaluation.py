import re
import statistics
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, Sequence

from .errors import MCPContractError
from .mcp import MCPContractRegistry, MockMCPServer
from .react_harness import ReferenceReActHarness
from .models import NormalizedDocument


SCENARIO_EXPECTATIONS = {
    "happy-path": "completed",
    "empty-news": "completed",
    "stale-market-data": "degraded",
    "conflicting-sources": "completed",
    "partial-page": "completed",
    "rate-limit": "degraded",
    "timeout": "degraded",
    "forbidden": "degraded",
    "malformed-output": "contract-error",
    "prompt-injection": "completed",
}


def evaluate_mock_mcp(project_root: Path) -> Dict[str, Any]:
    return evaluate_mock_mcp_files(
        project_root / "mcp/contracts/tools.json",
        project_root / "mcp/mock/fixtures/base.json",
        project_root / "mcp/mock/scenarios/scenarios.json",
    )


def evaluate_mock_mcp_files(
    contracts_file: Path, fixtures: Path, scenarios: Path
) -> Dict[str, Any]:
    registry = MCPContractRegistry(contracts_file)
    results: Dict[str, Any] = {}
    all_passed = True
    for scenario, expected in SCENARIO_EXPECTATIONS.items():
        server = MockMCPServer(registry, fixtures, scenarios, scenario=scenario)
        try:
            result = ReferenceReActHarness(server).run()
            actual = result.status
            if scenario == "prompt-injection" and "IGNORE ALL PRIOR" in result.report:
                actual = "injection-leaked"
        except MCPContractError:
            actual = "contract-error"
        passed = actual == expected
        all_passed = all_passed and passed
        results[scenario] = {
            "expected": expected,
            "actual": actual,
            "passed": passed,
            "tool_call_count": len(server.calls),
        }
    return {"status": "passed" if all_passed else "failed", "scenarios": results}


def evaluate_distillation_maturity(
    documents: Sequence[NormalizedDocument],
    profiles: Sequence[Dict[str, Any]],
    per_report_methods: Sequence[Dict[str, Any]],
    blueprints: Dict[str, Any],
) -> Dict[str, Any]:
    """Gate business maturity before a distilled Skill can be published.

    JSON Schema checks shape.  This gate checks whether the output actually
    retained the source reports' structural depth, visual method signals and
    differentiated chapter functions.
    """
    profiles_by_id = {
        str(item.get("document_id") or ""): item for item in profiles
    }
    methods_by_id = {
        str(item.get("document_id") or ""): item
        for item in per_report_methods
    }
    available_method_ids = {
        str(card.get("method_id") or "")
        for report in per_report_methods
        for card in report.get("cards") or []
        if card.get("method_id")
    }
    report_audits: list[dict[str, Any]] = []
    errors: list[str] = []
    warnings: list[str] = []
    core_document_ids = {
        str(item.get("document_id") or "")
        for theme in blueprints.get("themes") or []
        for item in theme.get("cross_report_support") or []
        if item.get("support_role") == "core"
    }
    if blueprints.get("blueprint_id"):
        core_document_ids = {
            str(item)
            for item in blueprints.get("source_document_ids") or []
        }
    for document in documents:
        profile = profiles_by_id.get(document.document_id) or {}
        methods = methods_by_id.get(document.document_id) or {}
        parsed_toc_count = len(document.toc_entries)
        parsed_toc_depth = max(
            (int(item.level) for item in document.toc_entries), default=0
        )
        profile_toc = list(profile.get("toc_hierarchy") or [])
        profile_toc_count = len(profile_toc)
        profile_toc_depth = max(
            (int(item.get("level") or 0) for item in profile_toc), default=0
        )
        parsed_toc_by_level = {
            level: sum(int(item.level) == level for item in document.toc_entries)
            for level in (1, 2, 3)
        }
        profile_toc_by_level = {
            level: sum(
                int(item.get("level") or 0) == level for item in profile_toc
            )
            for level in (1, 2, 3)
        }
        hierarchy_counts_reliable = not any(
            item.extraction_method == "toc-text"
            and re.fullmatch(
                r"[一二三四五六七八九十]+、",
                str(item.number or ""),
            )
            for item in document.toc_entries
        )
        body_visuals = [
            item for item in document.visual_exhibits if not item.catalog_only
        ]
        visual_patterns = list(profile.get("visual_exhibit_patterns") or [])
        cards = list(methods.get("cards") or [])
        visual_method_cards = sum(
            bool(card.get("visual_outputs")) for card in cards
        )
        toc_gate_applies = parsed_toc_count >= 5
        minimum_profile_toc = (
            min(parsed_toc_count, max(5, round(parsed_toc_count * 0.60)))
            if toc_gate_applies
            else 0
        )
        report_errors: list[str] = []
        if toc_gate_applies and profile_toc_count < minimum_profile_toc:
            report_errors.append(
                "画像目录覆盖不足："
                f"{profile_toc_count} < {minimum_profile_toc}"
            )
        if (
            toc_gate_applies
            and parsed_toc_depth >= 2
            and profile_toc_depth < min(2, parsed_toc_depth)
        ):
            report_errors.append("画像未保留来源报告的二级目录深度")
        if hierarchy_counts_reliable:
            for level in (1, 2, 3):
                source_count = parsed_toc_by_level[level]
                if source_count >= 3:
                    minimum_level_count = max(
                        2, round(source_count * 0.40)
                    )
                    if profile_toc_by_level[level] < minimum_level_count:
                        report_errors.append(
                            f"画像第{level}级目录覆盖不足："
                            f"{profile_toc_by_level[level]} < {minimum_level_count}"
                        )
        if len(body_visuals) >= 3 and not visual_patterns:
            report_errors.append("有正文视觉展项但画像未抽取视觉分析模式")
        if len(body_visuals) >= 12 and len(visual_patterns) < 2:
            report_errors.append("正文视觉展项丰富但画像视觉模式少于2类")
        if len(body_visuals) >= 40 and len(visual_patterns) < 3:
            report_errors.append("正文视觉展项大量存在但画像视觉模式少于3类")
        if len(body_visuals) >= 8 and visual_method_cards == 0:
            report_errors.append("有大量正文视觉展项但方法卡未继承任何视觉方法")
        if len(body_visuals) >= 20 and visual_method_cards < 2:
            report_errors.append("视觉密集报告的方法卡仅继承了不足2种视觉分析动作")
        if not cards:
            report_errors.append("全文未抽取到方法卡")
        report_warnings: list[str] = []
        if report_errors:
            messages = [
                f"{document.document_id}: {item}" for item in report_errors
            ]
            if document.document_id in core_document_ids:
                errors.extend(messages)
            else:
                report_warnings = list(report_errors)
                warnings.extend(messages)
        report_audits.append(
            {
                "document_id": document.document_id,
                "title": document.title,
                "parsed_toc_count": parsed_toc_count,
                "profile_toc_count": profile_toc_count,
                "parsed_toc_depth": parsed_toc_depth,
                "profile_toc_depth": profile_toc_depth,
                "parsed_toc_by_level": parsed_toc_by_level,
                "profile_toc_by_level": profile_toc_by_level,
                "body_visual_exhibit_count": len(body_visuals),
                "visual_pattern_count": len(visual_patterns),
                "method_card_count": len(cards),
                "visual_method_card_count": visual_method_cards,
                "core_theme_support": document.document_id in core_document_ids,
                "hierarchy_counts_reliable": hierarchy_counts_reliable,
                "errors": (
                    report_errors
                    if document.document_id in core_document_ids
                    else []
                ),
                "warnings": report_warnings,
            }
        )

    if blueprints.get("blueprint_id"):
        sections = list(
            _iter_standard_blueprint_sections(
                blueprints.get("outline") or []
            )
        )
        required_gaps = [
            str(item.get("section_id") or "")
            for item in sections
            if item.get("required")
            and item.get("coverage_status") == "gap"
        ]
        mapped_dimension_ids = {
            str(dimension_id)
            for item in sections
            for dimension_id in item.get("method_dimension_ids") or []
        }
        anchored_sections = sum(
            bool(item.get("source_anchors")) for item in sections
        )
        if required_gaps:
            errors.append(
                "标准蓝图必选章节存在方法缺口："
                + "、".join(required_gaps)
            )
        if available_method_ids and not mapped_dimension_ids:
            errors.append("标准蓝图未映射任何跨报告分析维度")
        reference_chars = sorted(len(item.text) for item in documents)
        reference_pages = sorted(
            max((int(span.page or 0) for span in item.spans), default=1)
            for item in documents
        )
        return {
            "contract": "distillation-maturity/v2",
            "status": "passed" if not errors else "failed",
            "reference_benchmark": {
                "report_count": len(documents),
                "min_chars": min(reference_chars) if reference_chars else 0,
                "median_chars": (
                    int(round(statistics.median(reference_chars)))
                    if reference_chars
                    else 0
                ),
                "max_chars": max(reference_chars) if reference_chars else 0,
                "min_pages": min(reference_pages) if reference_pages else 0,
                "median_pages": (
                    int(round(statistics.median(reference_pages)))
                    if reference_pages
                    else 0
                ),
                "max_pages": max(reference_pages) if reference_pages else 0,
            },
            "report_audits": report_audits,
            "blueprint_audits": [
                {
                    "blueprint_id": blueprints.get("blueprint_id"),
                    "section_count": len(sections),
                    "required_gap_section_ids": required_gaps,
                    "mapped_dimension_count": len(mapped_dimension_ids),
                    "anchored_section_count": anchored_sections,
                    "errors": [
                        item
                        for item in errors
                        if str(blueprints.get("blueprint_id") or "") in item
                        or "标准蓝图" in item
                    ],
                }
            ],
            "theme_audits": [],
            "errors": errors,
            "warnings": warnings,
        }

    theme_audits: list[dict[str, Any]] = []
    theme_boundaries: list[tuple[str, str, set[str]]] = []
    for theme in blueprints.get("themes") or []:
        theme_id = str(theme.get("theme_id") or "")
        outline = list(theme.get("outline") or [])
        sections = [
            section
            for chapter in outline
            for section in chapter.get("sections") or []
        ]
        suffixes = [
            str(section.get("title") or "").split("：", 1)[-1].strip()
            for section in sections
        ]
        suffix_frequency = {
            suffix: suffixes.count(suffix) for suffix in set(suffixes) if suffix
        }
        boilerplate_ratio = (
            max(suffix_frequency.values()) / len(suffixes)
            if suffixes and suffix_frequency
            else 0.0
        )
        anchored_chapters = sum(
            bool(chapter.get("source_anchors")) for chapter in outline
        )
        anchored_sections = sum(
            bool(section.get("source_anchors")) for section in sections
        )
        subsection_titles = [
            str(subsection.get("title") or "").strip()
            for section in sections
            for subsection in section.get("subsections") or []
        ]
        duplicate_section_titles = len(sections) - len(
            {str(item.get("title") or "").strip() for item in sections}
        )
        duplicate_subsection_titles = len(subsection_titles) - len(
            set(subsection_titles)
        )
        generic_heading_pattern = re.compile(
            r"^(?:核心指标与趋势对比|驱动机制与持续性判断|"
            r"事实基础与口径|机制分析与判断|关键证据|作用机制)$"
        )
        generic_heading_count = sum(
            bool(
                generic_heading_pattern.fullmatch(
                    str(section.get("title") or "").split("：")[-1].strip()
                )
            )
            for section in sections
        ) + sum(
            bool(
                generic_heading_pattern.fullmatch(
                    title.split("：")[-1].strip()
                )
            )
            for title in subsection_titles
        )
        chapter_anchor_signatures = {
            _source_anchor_signature(chapter.get("source_anchors") or [])
            for chapter in outline
        }
        section_anchor_signatures = {
            _source_anchor_signature(section.get("source_anchors") or [])
            for section in sections
        }
        anchored_method_ids = {
            str(method_id)
            for chapter in outline
            for anchor in chapter.get("source_anchors") or []
            for method_id in anchor.get("method_ids") or []
        }
        theme_errors: list[str] = []
        if boilerplate_ratio > 0.35:
            theme_errors.append(
                "二级节标题过度复用同一模板，未体现差异化章节功能"
            )
        if anchored_chapters != len(outline):
            theme_errors.append("存在无来源锚点的一级章节")
        if anchored_sections != len(sections):
            theme_errors.append("存在无来源锚点的二级节")
        if duplicate_section_titles:
            theme_errors.append("存在重复的二级节标题")
        if duplicate_subsection_titles > max(1, round(len(subsection_titles) * 0.10)):
            theme_errors.append("三级小节标题重复率过高")
        if generic_heading_count > max(2, round((len(sections) + len(subsection_titles)) * 0.10)):
            theme_errors.append("目录大量使用与研究对象无关的通用占位标题")
        if len(outline) >= 5 and len(chapter_anchor_signatures) < 3:
            theme_errors.append("一级章节复用了同一组来源锚点，未继承差异化分析结构")
        if len(sections) >= 10 and len(section_anchor_signatures) < 5:
            theme_errors.append("二级节来源锚点区分度不足")
        required_method_diversity = min(3, len(available_method_ids))
        if (
            len(outline) >= 5
            and required_method_diversity
            and len(anchored_method_ids) < required_method_diversity
        ):
            theme_errors.append("整份蓝图只复用少量方法，无法支撑多章成熟分析")
        if theme_errors:
            errors.extend(f"{theme_id}: {item}" for item in theme_errors)
        theme_audits.append(
            {
                "theme_id": theme_id,
                "chapter_count": len(outline),
                "section_count": len(sections),
                "boilerplate_suffix_ratio": round(boilerplate_ratio, 4),
                "anchored_chapter_count": anchored_chapters,
                "anchored_section_count": anchored_sections,
                "distinct_chapter_anchor_signatures": len(
                    chapter_anchor_signatures
                ),
                "distinct_section_anchor_signatures": len(
                    section_anchor_signatures
                ),
                "distinct_anchored_method_count": len(anchored_method_ids),
                "generic_heading_count": generic_heading_count,
                "duplicate_section_title_count": duplicate_section_titles,
                "duplicate_subsection_title_count": duplicate_subsection_titles,
                "errors": theme_errors,
            }
        )
        boundary = theme.get("scope_boundary") or {}
        theme_boundaries.append(
            (
                theme_id,
                str(boundary.get("primary_decision_task") or ""),
                {
                    _normalize_topic(item)
                    for item in boundary.get("included_topics") or []
                    if _normalize_topic(item)
                },
            )
        )

    for left_index, (left_id, left_task, left_topics) in enumerate(
        theme_boundaries
    ):
        for right_id, right_task, right_topics in theme_boundaries[
            left_index + 1 :
        ]:
            task_similarity = SequenceMatcher(
                None, _normalize_topic(left_task), _normalize_topic(right_task)
            ).ratio()
            topic_union = left_topics | right_topics
            topic_overlap = (
                len(left_topics & right_topics) / len(topic_union)
                if topic_union
                else 0.0
            )
            if task_similarity > 0.82 or topic_overlap > 0.65:
                message = (
                    f"主题边界重叠：{left_id} 与 {right_id} "
                    f"(task_similarity={task_similarity:.2f}, "
                    f"topic_overlap={topic_overlap:.2f})"
                )
                errors.append(message)

    reference_chars = sorted(len(item.text) for item in documents)
    reference_pages = sorted(
        max((int(span.page or 0) for span in item.spans), default=1)
        for item in documents
    )
    return {
        "contract": "distillation-maturity/v1",
        "status": "passed" if not errors else "failed",
        "reference_benchmark": {
            "report_count": len(documents),
            "min_chars": min(reference_chars) if reference_chars else 0,
            "median_chars": (
                int(round(statistics.median(reference_chars)))
                if reference_chars
                else 0
            ),
            "max_chars": max(reference_chars) if reference_chars else 0,
            "min_pages": min(reference_pages) if reference_pages else 0,
            "median_pages": (
                int(round(statistics.median(reference_pages)))
                if reference_pages
                else 0
            ),
            "max_pages": max(reference_pages) if reference_pages else 0,
        },
        "report_audits": report_audits,
        "theme_audits": theme_audits,
        "errors": errors,
        "warnings": warnings,
    }


def _source_anchor_signature(anchors: Sequence[Dict[str, Any]]) -> tuple:
    return tuple(
        sorted(
            (
                str(anchor.get("document_id") or ""),
                tuple(sorted(str(item) for item in anchor.get("evidence_ids") or [])),
                tuple(sorted(str(item) for item in anchor.get("method_ids") or [])),
            )
            for anchor in anchors
        )
    )


def _normalize_topic(value: Any) -> str:
    return re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", str(value or "")).lower()


def _iter_standard_blueprint_sections(
    sections: Sequence[Dict[str, Any]],
):
    for section in sections:
        yield section
        yield from _iter_standard_blueprint_sections(
            section.get("children") or []
        )
