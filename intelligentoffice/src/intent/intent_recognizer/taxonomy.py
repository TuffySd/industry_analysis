from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
import json


@dataclass
class IntentDefinition:
    """单个意图的定义，用于构建意图树/意图矩阵的基础单元。

    这里的 "type" 一般对应识别出来的意图类型，例如:
    - QUERY.MARKET.REAL_TIME
    - TRADE.BUY.LIMIT_ORDER
    - ADVISORY.PORTFOLIO_REBALANCE
    - NEWS.POLICY.INTERPRETATION
    """

    id: str
    type: str
    name: str
    level: int
    parent_id: Optional[str] = None
    category: Optional[str] = None  # 查询类 / 交易类 / 投顾类 / 资讯类
    description: str = ""
    slots: List[str] = field(default_factory=list)


class IntentTaxonomy:
    """意图树 / 意图矩阵定义

    支持:
    - 内置默认意图体系
    - 从外部 JSON / Dict 动态加载
    """

    def __init__(self, intents: Dict[str, IntentDefinition]):
        # key: intent id or type
        self._intents_by_id: Dict[str, IntentDefinition] = {}
        self._intents_by_type: Dict[str, IntentDefinition] = {}
        for intent in intents.values():
            self._intents_by_id[intent.id] = intent
            self._intents_by_type[intent.type] = intent

    # -------- 加载 / 构建 --------

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "IntentTaxonomy":
        intents: Dict[str, IntentDefinition] = {}
        for item in data.get("intents", []):
            intent = IntentDefinition(
                id=item["id"],
                type=item["type"],
                name=item.get("name", item["id"]),
                level=item.get("level", 1),
                parent_id=item.get("parent_id"),
                category=item.get("category"),
                description=item.get("description", ""),
                slots=item.get("slots", []),
            )
            intents[intent.id] = intent
        return cls(intents)

    @classmethod
    def from_json_file(cls, path: str) -> "IntentTaxonomy":
        """从 JSON 文件动态加载意图矩阵。

        JSON 结构示例:
        {
          "intents": [
            {"id": "QUERY_MARKET_RT", "type": "QUERY.MARKET.REAL_TIME", ...},
            ...
          ]
        }
        """

        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return cls.from_dict(data)

    # -------- 查询 / 辅助 --------

    def get_by_id(self, intent_id: str) -> Optional[IntentDefinition]:
        return self._intents_by_id.get(intent_id)

    def get_by_type(self, intent_type: str) -> Optional[IntentDefinition]:
        return self._intents_by_type.get(intent_type)

    def children_of(self, parent_id: str) -> List[IntentDefinition]:
        return [i for i in self._intents_by_id.values() if i.parent_id == parent_id]

    def as_tree(self) -> Dict[str, Any]:
        """以嵌套结构导出意图树（便于注入到提示词中）。"""

        children_map: Dict[str, List[IntentDefinition]] = {}
        for intent in self._intents_by_id.values():
            if intent.parent_id:
                children_map.setdefault(intent.parent_id, []).append(intent)

        def build_node(intent: IntentDefinition) -> Dict[str, Any]:
            return {
                "id": intent.id,
                "type": intent.type,
                "name": intent.name,
                "category": intent.category,
                "description": intent.description,
                "slots": intent.slots,
                "children": [build_node(c) for c in children_map.get(intent.id, [])],
            }

        roots = [i for i in self._intents_by_id.values() if i.parent_id is None]
        return {"roots": [build_node(r) for r in roots]}


# ---- 内置默认意图矩阵：根据你的层级示例预置一份 ----


def build_default_taxonomy() -> IntentTaxonomy:
    data = {
        "intents": [
            {
                "id": "CHAT",
                "type": "CHAT",
                "name": "闲聊",
                "level": 1,
                "category": "闲聊",
                "description": "日常闲聊、问候等非业务对话",
            }
        ]
    }
    return IntentTaxonomy.from_dict(data)


DEFAULT_TAXONOMY = build_default_taxonomy()
