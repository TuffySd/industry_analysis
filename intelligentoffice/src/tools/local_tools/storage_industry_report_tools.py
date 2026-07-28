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
_REPORT_BLUEPRINTS = _SKILL_ROOT / "references" / "report-blueprints.json"
REQUIRED_REPORT_REFERENCE_IDS = (
    "report-skeletons",
    "analysis-dimensions",
    "source-policy",
    "reasoning-patterns",
    "writing-guide",
    "quality-rubric",
)

STORAGE_CAPABILITY_TOOLS = {
    "industry_news.search": "industry_news_search",
    "market_data.snapshot": "market_data_snapshot",
    "market_data.series": "market_data_series",
    "company_filings.search": "company_filings_search",
    "calculation.evaluate": "calculation_evaluate",
}


def load_storage_report_blueprints() -> dict[str, Any]:
    """读取编译期生成的主题目录和章节级报告契约。"""
    payload = json.loads(_REPORT_BLUEPRINTS.read_text(encoding="utf-8"))
    themes = payload.get("themes")
    if not isinstance(themes, list) or not themes:
        raise RuntimeError("存储行业主题蓝图为空")
    return payload


def list_storage_report_themes() -> list[dict[str, Any]]:
    return list(load_storage_report_blueprints()["themes"])


def render_storage_report_theme_prompt() -> str:
    lines = [
        "为了按对应研究框架生成一份完整报告，请先选择存储行业报告方向：",
        "",
    ]
    for index, theme in enumerate(list_storage_report_themes(), 1):
        lines.append(
            f"{index}. **{theme['name']}**：{theme['description']}"
        )
    lines.extend(
        [
            "",
            "请回复序号或直接说明方向；也可以补充重点产品、地域、读者和预测周期。",
        ]
    )
    return "\n".join(lines)


def resolve_storage_report_theme(
    text: str,
    history_text: str = "",
) -> Optional[dict[str, Any]]:
    """从明确主题、别名或上一轮主题选择序号中解析唯一蓝图。"""
    themes = list_storage_report_themes()
    clean = re.sub(r"[\s，,。；;：:、\-_/]", "", str(text or "")).lower()
    if not clean:
        return None

    selection_map = {
        "一": 1,
        "二": 2,
        "三": 3,
        "四": 4,
        "五": 5,
    }
    selection_match = re.fullmatch(
        r"(?:第)?([1-9一二三四五])(?:个|项|种|主题|方向)?",
        clean,
    )
    if selection_match and "选择存储行业报告方向" in history_text:
        token = selection_match.group(1)
        index = int(token) if token.isdigit() else selection_map[token]
        if 1 <= index <= len(themes):
            return themes[index - 1]

    exact_matches = [
        theme
        for theme in themes
        if clean
        in {
            re.sub(r"[\s，,。；;：:、\-_/]", "", str(value)).lower()
            for value in [theme.get("theme_id"), theme.get("name")]
        }
    ]
    if len(exact_matches) == 1:
        return exact_matches[0]

    matched: list[dict[str, Any]] = []
    for theme in themes:
        aliases = [theme.get("name", ""), *theme.get("aliases", [])]
        if any(
            re.sub(r"[\s，,。；;：:、\-_/]", "", str(alias)).lower()
            in clean
            for alias in aliases
            if str(alias).strip()
        ):
            matched.append(theme)
    return matched[0] if len(matched) == 1 else None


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
        raise ValueError(f"未知存储行业报告主题：{theme_id}")
    lines = [
        f"# 已选主题：{theme['name']}",
        "",
        theme["description"],
        "",
        f"默认标题：{theme['default_title']}",
        f"目标读者：{'、'.join(theme['target_readers'])}",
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
    gates = theme["quality_gates"]
    length_stats = gates["reference_length_stats"]
    lines.extend(
        [
            "## 交付质量门禁",
            "",
            "- 同主题参考报告篇幅："
            f"{length_stats['min_chars']}—{length_stats['max_chars']} 字，"
            f"中位数 {length_stats['median_chars']} 字；"
            f"{length_stats['min_pages']}—{length_stats['max_pages']} 页，"
            f"中位数 {length_stats['median_pages']} 页",
            f"- 目标篇幅：{gates['target_length_chars']}",
            f"- 篇幅依据：{gates['target_length_basis']}",
            f"- 一级章节不少于 {gates['minimum_chapters']} 个",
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


def register_storage_industry_report_tools(toolkit) -> None:
    """注册五类报告数据工具；方法资料由宿主预加载，不再暴露 reader。"""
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
        "description": "存储行业研究报告数据与计算工具集合",
    }
}
