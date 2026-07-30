from typing import Any, Dict


def method_library() -> Dict[str, Any]:
    return {
        "schema_version": "1.0",
        "scope_summary": "Storage-industry supply, demand, price, and profitability.",
        "skeletons": [
            {
                "name": "cycle-analysis",
                "purpose": "Identify cycle position.",
                "sections": ["Scope", "Demand", "Supply", "Inventory", "Price", "Risk"],
                "toc_template": [
                    {"level": 1, "title": "Scope", "role": "Define scope"},
                    {"level": 2, "title": "Products", "role": "Define products"},
                    {"level": 1, "title": "Supply and demand", "role": "Analyze balance"},
                    {"level": 2, "title": "Inventory", "role": "Track inventory"},
                    {"level": 1, "title": "Outlook and risk", "role": "State scenarios"},
                ],
                "required_dimensions": ["cycle"],
            }
        ],
        "dimensions": [
            {
                "dimension_id": "cycle-1",
                "title": "Cross-check inventory and pricing",
                "objective": "Identify inflection points.",
                "questions": ["Are inventories falling?", "Are prices confirming?"],
                "inputs": ["Inventory days", "Spot price", "Contract price"],
                "steps": ["Normalize scope", "Cross-check indicators"],
                "reasoning": ["Concordant signals increase confidence."],
                "outputs": ["Cycle stage"],
                "visual_outputs": [
                    {
                        "chart_type": "line",
                        "analytical_purpose": "Show price and inventory trends",
                        "title_template": "Price and inventory trend",
                        "required_fields": ["Period", "Price", "Inventory"],
                        "source_requirements": ["Source", "As-of date"],
                    }
                ],
                "applicability": ["Cycle tracking"],
                "risks": ["Single-indicator inference"],
                "writing_guidance": ["State evidence before judgment."],
                "supporting_document_ids": ["doc-a"],
            }
        ],
        "reasoning_patterns": ["Use claim, evidence, reasoning, and qualification."],
        "writing_rules": ["State scope before comparisons."],
        "quality_rules": [
            "Critical facts require source and as_of_date.",
            "Mock data is forbidden in production reports.",
        ],
        "capability_requirements": [
            {
                "capability_id": "industry_news.search",
                "required": True,
                "purpose": "Current industry news",
            },
            {
                "capability_id": "market_data.snapshot",
                "required": True,
                "purpose": "Current market metric",
            },
            {
                "capability_id": "report_chart.compose",
                "required": True,
                "purpose": "Compile a safe report chart",
            },
        ],
        "source_document_ids": ["doc-a"],
    }
