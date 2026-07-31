import json
import time
from typing import Any, Dict, List

from ..errors import LLMError
from ..schema import validate
from .base import LLMRequest, LLMResponse


class MockLLMClient:
    """Deterministic LLM replacement used for tests and local demos."""

    model = "mock-llm"

    def health_check(self) -> Dict[str, Any]:
        return {
            "status": "ok",
            "provider": "mock",
            "model": self.model,
            "request_id": "mock-health",
            "latency_seconds": 0.0,
        }

    def generate_text(self, request: LLMRequest) -> LLMResponse:
        return self._respond(request, {"message": "mock response"})

    def generate_structured(self, request: LLMRequest) -> LLMResponse:
        if request.response_schema is None:
            raise LLMError("Structured request requires response_schema")
        operation = request.operation
        if operation == "extract_report_profile":
            value = self._profile(request.context)
        elif operation == "extract_method_cards":
            value = self._cards(request.context)
        elif operation == "synthesize_method_library":
            value = self._library(request.context)
        elif operation == "synthesize_report_blueprints":
            value = self._report_blueprints(request.context)
        elif operation == "map_methods_to_standard_blueprint":
            value = self._standard_blueprint_mapping(request.context)
        else:
            raise LLMError(f"Mock LLM has no response for operation {operation}")
        validate(value, request.response_schema)
        return self._respond(request, value)

    def _respond(self, request: LLMRequest, value: Dict[str, Any]) -> LLMResponse:
        start = time.monotonic()
        text = json.dumps(value, ensure_ascii=False)
        return LLMResponse(
            text=text,
            parsed=value,
            model=self.model,
            request_id=f"mock-{request.operation}",
            finish_reason="stop",
            usage={"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            latency_seconds=time.monotonic() - start,
            retries=0,
        )

    @staticmethod
    def _profile(context: Dict[str, Any]) -> Dict[str, Any]:
        evidence_ids: List[str] = list(context.get("evidence_ids", []))
        document_id = str(context["document_id"])
        return {
            "schema_version": "1.0",
            "document_id": document_id,
            "report_type": "存储行业深度研究报告",
            "primary_theme": "市场周期与供需景气",
            "secondary_themes": ["技术演进", "竞争格局"],
            "objective": "判断存储行业供需、价格和盈利周期的变化",
            "audience": ["行业研究人员", "经营决策者"],
            "core_questions": [
                "供需是否正在改善",
                "价格变化能否持续并传导至盈利",
            ],
            "section_roles": [
                {"section": "行业概览", "role": "scope"},
                {"section": "供需与价格", "role": "cycle-analysis"},
            ],
            "chapter_patterns": [
                {
                    "title": "行业概览与研究框架",
                    "role": "界定范围并建立问题树",
                    "core_questions": ["研究对象和关键口径是什么"],
                    "analysis_dimensions": ["产品", "地域", "时间"],
                    "evidence_forms": ["分类表", "市场规模"],
                    "output_function": "为后续章节建立统一比较口径",
                },
                {
                    "title": "供需、库存与价格周期",
                    "role": "交叉验证周期位置",
                    "core_questions": ["价格改善是否具备持续性"],
                    "analysis_dimensions": ["供给", "需求", "库存", "价格"],
                    "evidence_forms": ["时间序列表", "同比环比计算"],
                    "output_function": "形成周期阶段判断及失效条件",
                },
                {
                    "title": "竞争、盈利与投资映射",
                    "role": "把行业判断映射到产业链和行动",
                    "core_questions": ["哪些环节获得更高盈利弹性"],
                    "analysis_dimensions": ["竞争", "盈利", "估值"],
                    "evidence_forms": ["厂商对比表", "情景矩阵"],
                    "output_function": "形成投资启示与风险边界",
                },
            ],
            "toc_hierarchy": [
                {
                    "level": 1,
                    "number": "一",
                    "title": "行业基础与市场结构",
                    "role": "建立研究边界、产品分类和市场口径",
                    "source_page": 3,
                    "evidence_ids": evidence_ids[:1],
                },
                {
                    "level": 2,
                    "number": "1.1",
                    "title": "存储产品分类与应用边界",
                    "role": "区分 DRAM、NAND Flash 与 HBM",
                    "source_page": 4,
                    "evidence_ids": evidence_ids[:1],
                },
                {
                    "level": 3,
                    "number": "1.1.1",
                    "title": "产品性能与成本比较",
                    "role": "形成可比较的产品指标体系",
                    "source_page": 5,
                    "evidence_ids": evidence_ids[:1],
                },
                {
                    "level": 1,
                    "number": "二",
                    "title": "供需、库存与价格周期",
                    "role": "交叉验证周期位置和持续性",
                    "source_page": 12,
                    "evidence_ids": evidence_ids[-1:],
                },
                {
                    "level": 2,
                    "number": "2.1",
                    "title": "供给纪律与库存去化",
                    "role": "判断供给侧约束是否成立",
                    "source_page": 13,
                    "evidence_ids": evidence_ids[-1:],
                },
            ],
            "argument_flow": [
                "先定义产品和市场口径",
                "再用供需库存价格交叉判断周期",
                "最后映射竞争盈利并给出情景风险",
            ],
            "exhibit_patterns": ["时间序列表", "厂商对比表", "情景矩阵"],
            "visual_exhibit_patterns": [
                {
                    "exhibit_type": "时间序列图",
                    "analytical_role": "展示价格、库存和资本开支的阶段性拐点",
                    "variables": ["时间", "价格指数", "库存周数"],
                    "preferred_chart_types": ["line", "area"],
                    "placement": "供需与周期章节，在周期判断文字之前",
                    "source_notation": "图下注明来源、数据截止日和产品口径",
                    "evidence_ids": evidence_ids[:2],
                },
                {
                    "exhibit_type": "厂商结构比较图",
                    "analytical_role": "比较份额、产品结构与盈利弹性",
                    "variables": ["厂商", "市场份额", "产品结构"],
                    "preferred_chart_types": ["bar", "pie", "table"],
                    "placement": "竞争格局与产业链章节",
                    "source_notation": "图下注明公司披露或研究机构来源及时点",
                    "evidence_ids": evidence_ids[-2:],
                },
            ],
            "writing_style": {
                "toc_present": True,
                "hierarchy_depth": 3,
                "dominant_structures": ["总分结构", "问题—证据—判断"],
                "conclusion_style": "先给核心判断，再说明证据、限定和风险",
            },
            "document_statistics": dict(
                context.get("document_statistics")
                or {"text_chars": 30000, "page_count": 40, "span_count": 40}
            ),
            "dimensions": ["供需", "库存", "价格", "盈利"],
            "evidence_ids": evidence_ids[:8],
        }

    @staticmethod
    def _cards(context: Dict[str, Any]) -> Dict[str, Any]:
        document_id = str(context["document_id"])
        evidence_ids = list(context.get("evidence_ids", []))
        if not evidence_ids:
            evidence_ids = [f"{document_id}:span-0001"]
        return {
            "schema_version": "1.0",
            "document_id": document_id,
            "cards": [
                {
                    "method_id": f"{document_id}-cycle",
                    "title": "库存—价格—供给纪律联合判断周期",
                    "dimension": "cycle",
                    "objective": "识别存储行业所处周期阶段及拐点可信度",
                    "questions": [
                        "渠道和原厂库存是否同步改善",
                        "现货价与合同价的变化是否相互验证",
                        "减产与资本开支纪律是否持续",
                    ],
                    "inputs": [
                        "渠道库存",
                        "原厂库存天数",
                        "现货价格",
                        "合同价格",
                        "稼动率与资本开支",
                    ],
                    "steps": [
                        "统一各指标时间和产品口径",
                        "先判断库存阶段",
                        "用现货价格验证边际变化",
                        "用合同价格和供给纪律判断持续性",
                    ],
                    "reasoning": [
                        "库存下降但供给未收缩时，价格改善可能缺乏持续性",
                        "库存、价格和供给纪律共振时，周期判断置信度提高",
                    ],
                    "outputs": ["周期阶段", "拐点信号", "结论置信度"],
                    "visual_outputs": [
                        {
                            "chart_type": "line",
                            "analytical_purpose": "并列展示价格与库存的拐点是否共振",
                            "title_template": "{产品}价格与库存变化（{起始期}—{截止期}）",
                            "required_fields": ["时间", "价格指数", "库存周数"],
                            "source_requirements": ["数据来源", "截止日期", "产品口径"],
                        }
                    ],
                    "applicability": ["行业周期跟踪", "供需与价格分析"],
                    "risks": ["混用位元增长和收入增长", "只根据单一价格信号判断"],
                    "writing_guidance": [
                        "先给证据，再解释传导，最后给出限定条件"
                    ],
                    "evidence_ids": evidence_ids[:4],
                    "confidence": 0.8,
                },
                {
                    "method_id": f"{document_id}-profit",
                    "title": "价格与产品结构向盈利的传导分析",
                    "dimension": "profitability",
                    "objective": "判断价格改善对收入和毛利率的影响",
                    "questions": [
                        "价格变化对应哪些产品",
                        "成本、良率和产品结构如何变化",
                        "合同价格传导存在多长时滞",
                    ],
                    "inputs": [
                        "平均销售价格（ASP）",
                        "产品组合",
                        "单位成本",
                        "良率",
                        "毛利率",
                    ],
                    "steps": [
                        "拆分销量、价格和产品结构",
                        "识别成本与良率变化",
                        "建立价格到毛利率的时滞关系",
                    ],
                    "reasoning": [
                        "ASP 上升只有在成本与产品组合不恶化时才转化为盈利改善"
                    ],
                    "outputs": ["盈利方向", "传导时点", "敏感性"],
                    "visual_outputs": [
                        {
                            "chart_type": "waterfall",
                            "analytical_purpose": "拆解价格、成本和产品结构对盈利的贡献",
                            "title_template": "{期间}毛利率变化因素拆解",
                            "required_fields": ["影响因素", "贡献值"],
                            "source_requirements": ["公司披露", "计算口径", "报告期"],
                        }
                    ],
                    "applicability": ["行业盈利分析", "公司映射"],
                    "risks": ["忽略产品口径", "把收入增长直接等同于毛利改善"],
                    "writing_guidance": ["显式区分事实、推导和情景假设"],
                    "evidence_ids": evidence_ids[-4:],
                    "confidence": 0.75,
                },
            ],
        }

    @staticmethod
    def _library(context: Dict[str, Any]) -> Dict[str, Any]:
        cards = list(context.get("cards", []))
        source_document_ids = sorted(
            {str(card.get("source_document_id")) for card in cards}
        )
        source_document_ids = [
            item for item in source_document_ids if item and item != "None"
        ]
        dimensions = []
        for index, card in enumerate(cards, 1):
            card_value = card.get("card", {})
            if card_value:
                dimensions.append(
                    {
                        "dimension_id": f"mock-dimension-{index}",
                        "title": card_value["title"],
                        "objective": card_value["objective"],
                        "questions": card_value["questions"],
                        "inputs": card_value["inputs"],
                        "steps": card_value["steps"],
                        "reasoning": card_value.get("reasoning", []),
                        "outputs": card_value["outputs"],
                        "visual_outputs": card_value["visual_outputs"],
                        "applicability": card_value["applicability"],
                        "risks": card_value["risks"],
                        "writing_guidance": card_value.get(
                            "writing_guidance", []
                        ),
                        "supporting_document_ids": [
                            str(card["source_document_id"])
                        ],
                    }
                )
        return {
            "schema_version": "1.0",
            "scope_summary": "面向半导体存储行业的周期、供需、价格、技术与盈利分析",
            "skeletons": [
                {
                    "name": "存储行业周期分析",
                    "purpose": "判断行业周期位置、拐点及盈利传导",
                    "sections": [
                        "任务与口径",
                        "需求",
                        "供给",
                        "库存",
                        "价格",
                        "盈利传导",
                        "情景与风险",
                    ],
                    "toc_template": [
                        {"level": 1, "title": "研究边界与核心结论", "role": "界定范围并概括判断"},
                        {"level": 2, "title": "研究口径与关键假设", "role": "统一时间、产品和数据口径"},
                        {"level": 1, "title": "行业基础与市场结构", "role": "建立产品和产业链认知"},
                        {"level": 2, "title": "产品分类与应用场景", "role": "比较不同存储产品的功能"},
                        {"level": 3, "title": "性能、成本与技术路线", "role": "形成产品比较指标"},
                        {"level": 1, "title": "供需、库存与价格周期", "role": "判断周期位置和拐点"},
                        {"level": 2, "title": "供给纪律与库存变化", "role": "验证供给侧约束"},
                        {"level": 2, "title": "需求结构与价格传导", "role": "验证需求与盈利传导"},
                        {"level": 1, "title": "竞争格局与产业链映射", "role": "识别受益环节和主体"},
                        {"level": 1, "title": "情景展望与风险", "role": "给出情景、跟踪指标和边界"},
                    ],
                    "required_dimensions": [
                        item["dimension_id"] for item in dimensions
                    ],
                }
            ],
            "dimensions": dimensions,
            "reasoning_patterns": [
                "使用主张—证据—推理—限定—反证结构",
                "先统一时间、单位和产品口径，再做方向判断",
                "用多个独立领先与滞后指标交叉验证周期拐点",
            ],
            "writing_rules": [
                "每节按问题—证据—分析—判断—限定—含义组织",
                "执行摘要只能使用正文已经证明的结论",
            ],
            "quality_rules": [
                "关键数字必须有来源和 as_of_date",
                "不得把相关性直接写成因果",
                "信息不足时明确降级，不得编造事实",
                "工具数据的内部实现字段只用于宿主审计，不得写入报告正文",
            ],
            "capability_requirements": [
                {
                    "capability_id": "industry_news.search",
                    "required": True,
                    "purpose": "获取指定时间窗内的行业动态",
                },
                {
                    "capability_id": "market_data.snapshot",
                    "required": True,
                    "purpose": "获取带口径和时点的最新指标",
                },
                {
                    "capability_id": "market_data.series",
                    "required": True,
                    "purpose": "分析价格、库存和需求的时间序列",
                },
                {
                    "capability_id": "company_filings.search",
                    "required": True,
                    "purpose": "交叉验证公司披露与经营信息",
                },
                {
                    "capability_id": "calculation.evaluate",
                    "required": False,
                    "purpose": "执行确定性计算与单位换算",
                },
                {
                    "capability_id": "report_chart.compose",
                    "required": True,
                    "purpose": "把核验后的数据编译为前端可稳定渲染的标准图表",
                },
            ],
            "source_document_ids": source_document_ids,
        }

    @staticmethod
    def _report_blueprints(context: Dict[str, Any]) -> Dict[str, Any]:
        profiles = list(context.get("profiles", []))
        library = dict(context.get("method_library", {}))
        source_document_ids = sorted(
            {
                str(profile.get("document_id") or "")
                for profile in profiles
                if profile.get("document_id")
            }
        ) or list(library.get("source_document_ids", []))
        dimension_ids = [
            str(item.get("dimension_id"))
            for item in library.get("dimensions", [])
            if item.get("dimension_id")
        ]
        required_dimension = dimension_ids[:1]
        capability_ids = [
            str(item.get("capability_id"))
            for item in library.get("capability_requirements", [])
            if item.get("capability_id")
        ]
        required_capabilities = capability_ids[:1] or ["industry_news.search"]
        evidence_by_document: Dict[str, List[str]] = {
            str(profile.get("document_id") or ""): [
                str(item) for item in profile.get("evidence_ids") or []
            ]
            for profile in profiles
            if profile.get("document_id")
        }
        for report in context.get("per_report_methods", []):
            document_id = str(report.get("document_id") or "")
            values = evidence_by_document.setdefault(document_id, [])
            for card in report.get("cards") or []:
                for evidence_id in card.get("evidence_ids") or []:
                    if str(evidence_id) not in values:
                        values.append(str(evidence_id))
        method_ids_by_document: Dict[str, List[str]] = {}
        for report in context.get("per_report_methods", []):
            document_id = str(report.get("document_id") or "")
            method_ids_by_document[document_id] = [
                str(card.get("method_id"))
                for card in report.get("cards") or []
                if card.get("method_id")
            ]

        def source_anchor(structure: str, ordinal: int) -> Dict[str, Any]:
            anchor_document_id = (
                source_document_ids[ordinal % len(source_document_ids)]
                if source_document_ids
                else "doc-a"
            )
            evidence_ids = evidence_by_document.get(anchor_document_id) or [
                f"{anchor_document_id}:span-0001"
            ]
            method_ids = method_ids_by_document.get(anchor_document_id) or [
                "method-cycle"
            ]
            return {
                "document_id": anchor_document_id,
                "evidence_ids": [evidence_ids[ordinal % len(evidence_ids)]],
                "method_ids": [method_ids[ordinal % len(method_ids)]],
                "inherited_structure": structure,
            }

        def theme(theme_id: str, name: str, aliases: List[str]) -> Dict[str, Any]:
            chapter_names = [
                "研究边界与核心结论",
                "行业基础与市场结构",
                "供需、价格与周期机制",
                "技术演进与需求场景",
                "竞争格局与产业链映射",
                "情景展望、风险提示、数据来源与口径及行动建议",
            ]
            included_topics = (
                ["库存周期", "供需平衡", "价格传导"]
                if theme_id == "market-cycle"
                else ["技术路线", "需求场景", "量产约束"]
            )

            def chapter(index: int, chapter_name: str) -> Dict[str, Any]:
                sections = []
                section_pairs = [
                    ("范围口径与核心问题", "结论总览与验证框架"),
                    ("产品分类与价值分布", "市场规模与结构变化"),
                    ("供给产能与资本开支", "需求库存与价格传导"),
                    ("技术路线与量产约束", "应用场景与需求测算"),
                    ("主要厂商横向比较", "产业链盈利与受益顺序"),
                    ("基准乐观悲观情景", "风险来源口径与行动建议"),
                ]
                for section_index, suffix in enumerate(
                    section_pairs[(index - 1) % len(section_pairs)], 1
                ):
                    section_id = (
                        f"{theme_id}-chapter-{index}-section-{section_index}"
                    )
                    sections.append(
                        {
                            "section_id": section_id,
                            "title": f"{chapter_name}：{suffix}",
                            "objective": f"完成{chapter_name}中{suffix}的证据闭环。",
                            "questions": [f"{suffix}如何支持本章核心结论？"],
                            "evidence_requirements": ["至少一项带时点、口径和来源的证据"],
                            "analysis_methods": ["比较趋势、差异和传导机制"],
                            "required_outputs": ["事实结论、机制解释和限定条件"],
                            "visual_requirements": [
                                {
                                    "chart_type": "line" if section_index == 1 else "bar",
                                    "analytical_purpose": "把本节核心比较关系转化为可核验图形",
                                    "data_requirements": ["分类或时间维度", "可比数值"],
                                    "source_requirements": ["来源名称", "数据截止日", "指标口径"],
                                }
                            ],
                            "source_anchors": [
                                source_anchor(
                                    f"继承来源报告中{chapter_name}的{suffix}分析动作",
                                    index * 3 + section_index,
                                )
                            ],
                            "subsections": [
                                {
                                    "subsection_id": f"{section_id}-subsection-1",
                                    "title": f"{suffix}的关键证据",
                                    "purpose": "展开关键变量、对比基准与变化原因。",
                                    "required_outputs": ["一项细分结论及其证据"],
                                }
                            ],
                        }
                    )
                return {
                    "chapter_id": f"{theme_id}-chapter-{index}",
                    "title": chapter_name,
                    "objective": f"完成{chapter_name}的事实、机制和判断闭环。",
                    "required_dimensions": required_dimension,
                    "questions": [f"{chapter_name}需要回答哪些决策问题？"],
                    "evidence_requirements": ["至少提供一项带口径和时点的证据"],
                    "analysis_methods": ["按事实、比较、机制、判断和限定条件展开"],
                    "required_outputs": ["形成明确结论和对后续章节的衔接"],
                    "writing_requirements": ["避免资料堆砌，先给证据再给判断"],
                    "source_anchors": [
                        source_anchor(
                            f"继承来源报告中{chapter_name}的章节功能",
                            index,
                        )
                    ],
                    "sections": sections,
                }

            return {
                "theme_id": theme_id,
                "name": name,
                "description": f"围绕{name}形成完整、可审计的行业研究报告。",
                "abstraction_level": "domain-and-decision-task",
                "scope_boundary": {
                    "primary_decision_task": f"从{name}视角回答行业决策问题",
                    "included_topics": included_topics,
                    "excluded_topics": ["与本视角无关的完整行业百科"],
                    "specific_topics_as_subsections": [
                        "人工智能",
                        "高带宽内存",
                        "软件定义存储",
                    ],
                },
                "differentiation": "以核心决策任务区分相邻研究视角，不按单项技术命名。",
                "cross_report_support": [
                    {
                        "document_id": document_id,
                        "support_role": "core",
                        "whole_report_basis": [
                            "完整目录包含该研究视角的连续章节",
                            "全文分块方法卡覆盖事实、机制与判断",
                        ],
                        "evidence_ids": (
                            evidence_by_document.get(document_id) or [
                                f"{document_id}:span-0001"
                            ]
                        )[:4],
                    }
                    for document_id in source_document_ids
                ],
                "aliases": aliases,
                "use_when": [f"用户明确关注{name}", "用户选择该报告方向"],
                "source_document_ids": source_document_ids,
                "default_title": f"存储行业{name}深度报告",
                "target_readers": ["行业研究人员", "经营与投资决策者"],
                "decision_questions": [
                    "当前行业最重要的状态和变化是什么？",
                    "变化通过哪些机制影响供需、竞争与盈利？",
                    "哪些情景会改变结论，决策上应关注什么？",
                ],
                "required_capabilities": required_capabilities,
                "optional_capabilities": capability_ids[1:],
                "outline": [
                    chapter(index, chapter_name)
                    for index, chapter_name in enumerate(chapter_names, 1)
                ],
                "narrative_flow": [
                    "先界定范围和问题",
                    "再用数据建立事实基础",
                    "随后解释机制并映射竞争与产业链",
                    "最后给出情景、风险和行动建议",
                ],
                "quality_gates": {
                    "reference_length_stats": {
                        "source_count": max(1, len(source_document_ids)),
                        "min_chars": 28000,
                        "median_chars": 35000,
                        "max_chars": 48000,
                        "min_pages": 27,
                        "median_pages": 44,
                        "max_pages": 82,
                    },
                    "reference_maturity_stats": {
                        "source_count": max(1, len(source_document_ids)),
                        "median_toc_entries": 20,
                        "maximum_toc_depth": 3,
                        "median_level_1_headings": 5,
                        "median_level_2_headings": 15,
                        "median_level_3_headings": 6,
                        "median_body_visual_exhibits": 36,
                        "median_table_exhibits": 3,
                    },
                    "target_length_chars": "21000—30000字（中文有效正文）",
                    "target_length_min_chars": 21000,
                    "target_length_max_chars": 30000,
                    "target_length_basis": (
                        "依据同主题来源报告正文字符数与页数中位数折算"
                    ),
                    "minimum_chapters": 6,
                    "toc_required": True,
                    "minimum_second_level_sections": 12,
                    "minimum_third_level_sections": 6,
                    "minimum_charts": 6,
                    "chart_contract": "industry-report-chart/v1",
                    "allowed_chart_types": [
                        "line",
                        "bar",
                        "stacked_bar",
                        "area",
                        "pie",
                        "scatter",
                        "waterfall",
                    ],
                    "minimum_quantitative_exhibits": 4,
                    "minimum_tables": 3,
                    "minimum_source_items": 5,
                    "required_final_sections": ["风险提示", "数据来源与口径"],
                },
            }

        return {
            "schema_version": "1.0",
            "clarification_prompt": (
                "用户未说明报告方向时，先请其在主题选项中选择，再进入取数和写作。"
            ),
            "theme_taxonomy": {
                "abstraction_axis": "domain-and-decision-task",
                "granularity_rule": "每个主题由同粒度研究对象域与可独立展开完整报告的核心决策任务共同定义。",
                "specific_topic_policy": "单项技术、年份和观点默认降级为章节或小节。",
                "minimum_core_report_support": min(
                    2, max(1, len(source_document_ids))
                ),
            },
            "themes": [
                theme(
                    "market-cycle",
                    "市场周期与供需景气",
                    ["周期", "供需", "价格", "投资"],
                ),
                theme(
                    "technology-demand",
                    "技术路线与需求演进",
                    ["技术", "人工智能", "高带宽内存", "市场空间"],
                ),
            ],
        }

    @staticmethod
    def _standard_blueprint_mapping(
        context: Dict[str, Any],
    ) -> Dict[str, Any]:
        framework = dict(context.get("standard_framework") or {})
        library = dict(context.get("method_library") or {})
        dimensions = list(library.get("dimensions") or [])
        dimension_ids = [
            str(item.get("dimension_id"))
            for item in dimensions
            if item.get("dimension_id")
        ]
        selected_dimension_ids = dimension_ids[: min(3, len(dimension_ids))]
        report_methods = list(context.get("per_report_methods") or [])
        anchors = []
        for report in report_methods[:2]:
            document_id = str(report.get("document_id") or "")
            cards = list(report.get("cards") or [])
            if not document_id or not cards:
                continue
            card = cards[0]
            method_id = str(card.get("method_id") or "")
            evidence_ids = [
                str(item) for item in card.get("evidence_ids") or []
            ]
            if method_id and evidence_ids:
                anchors.append(
                    {
                        "document_id": document_id,
                        "evidence_ids": evidence_ids[:2],
                        "method_ids": [method_id],
                        "inherited_structure": "继承来源研报中的问题、证据、比较和判断分析动作",
                    }
                )
        visuals = []
        if dimensions:
            for visual in dimensions[0].get("visual_outputs") or []:
                chart_type = str(visual.get("chart_type") or "line")
                if chart_type not in {
                    "line",
                    "bar",
                    "stacked_bar",
                    "area",
                    "pie",
                    "scatter",
                    "waterfall",
                    "table",
                    "diagram",
                }:
                    chart_type = "line"
                visuals.append(
                    {
                        "chart_type": chart_type,
                        "analytical_purpose": str(
                            visual.get("analytical_purpose")
                            or "支撑本节核心比较和趋势判断"
                        ),
                        "data_requirements": list(
                            visual.get("required_fields")
                            or ["时间或分类维度", "可比指标"]
                        ),
                        "source_requirements": list(
                            visual.get("source_requirements")
                            or ["来源", "时点", "统计口径"]
                        ),
                    }
                )

        sections = []

        def collect(items: List[Dict[str, Any]]) -> None:
            for item in items:
                sections.append(item)
                collect(list(item.get("children") or []))

        collect(list(framework.get("outline") or []))
        status = "covered" if selected_dimension_ids else "gap"
        return {
            "schema_version": "1.0",
            "framework_id": str(framework.get("framework_id") or ""),
            "mappings": [
                {
                    "section_id": str(section.get("section_id") or ""),
                    "dimension_ids": list(selected_dimension_ids),
                    "coverage_status": status,
                    "mapping_reason": (
                        "所选方法能够支持本节的问题拆解、证据比较和结论形成。"
                        if selected_dimension_ids
                        else "当前方法库中没有可可靠支撑本节的分析方法。"
                    ),
                    "gap_description": (
                        ""
                        if selected_dimension_ids
                        else "需要补充与本节目标直接对应的方法卡。"
                    ),
                    "analysis_methods": [
                        "按本节问题建立指标口径，组织证据、比较、机制、判断和反证。"
                    ],
                    "writing_requirements": [
                        "先给来源、时点和口径，再呈现比较结果、结论及成立条件。"
                    ],
                    "source_anchors": list(anchors),
                    "visual_requirements": (
                        list(visuals)
                        if int(section.get("level") or 1) >= 2
                        else []
                    ),
                }
                for section in sections
            ],
            "unmapped_dimension_ids": [
                item
                for item in dimension_ids
                if item not in selected_dimension_ids
            ],
        }
