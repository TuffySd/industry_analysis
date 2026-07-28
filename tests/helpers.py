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
        ],
        "source_document_ids": ["doc-a"],
    }
