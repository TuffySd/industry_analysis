from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


@dataclass
class Entity:
    type: str
    text: str
    value: Any
    start: int
    end: int
    confidence: float = 1.0
    source: str = "tool"
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class NERResult:
    entities: List[Entity] = field(default_factory=list)
    relations: List[Dict[str, Any]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def get_entities_by_type(self, entity_type: str) -> List[Entity]:
        return [e for e in self.entities if e.type == entity_type]

    def has_entity_type(self, entity_type: str) -> bool:
        return any(e.type == entity_type for e in self.entities)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entities": [
                {
                    "type": e.type,
                    "text": e.text,
                    "value": e.value,
                    "start": e.start,
                    "end": e.end,
                    "confidence": e.confidence,
                    "source": e.source,
                    "metadata": e.metadata,
                }
                for e in self.entities
            ],
            "relations": self.relations,
            "metadata": self.metadata,
        }


@dataclass
class NERContext:
    session_id: str
    user_id: str
    stage: str
    user_profile: Optional[Dict[str, Any]] = None


class StockKnowledgeBase:
    pass


class FinancialNER:
    """
    金融实体识别主类 - 基于 EntityRecognitionTool
    """

    def __init__(
        self,
        llm_client: Optional[Any] = None,
        cache_size: int = 512,
        enable_llm: bool = True,
    ) -> None:
        from src.tools.tools import EntityRecognitionTool
        self._tool = EntityRecognitionTool.get_instance()
        self._tool.initialize()
        self._cache_size = cache_size
        self._cache: Dict[str, NERResult] = {}

    def recognize(self, text: str, context: NERContext) -> NERResult:
        cache_key = f"{text}|{context.stage}|{context.user_id}"
        if cache_key in self._cache:
            return self._cache[cache_key]

        result = self._do_recognize(text, context)

        if len(self._cache) >= self._cache_size:
            oldest = next(iter(self._cache))
            del self._cache[oldest]
        self._cache[cache_key] = result
        return result

    def _do_recognize(self, text: str, context: NERContext) -> NERResult:
        result = NERResult()
        all_entities: List[Entity] = []

        try:
            tool_result = self._tool._execute_sync(text, enable_correction=True)
            
            if tool_result.get("code") == 0 and tool_result.get("data"):
                for item in tool_result["data"]:
                    entity_type = item.get("type", "未知")
                    entity_value = {
                        "code": item.get("code", ""),
                        "name": item.get("name", ""),
                        "market": item.get("market", ""),
                    }
                    start_pos = text.find(item.get("name", ""))
                    end_pos = start_pos + len(item.get("name", "")) if start_pos != -1 else 0
                    
                    all_entities.append(Entity(
                        type="stock",
                        text=item.get("name", ""),
                        value=entity_value,
                        start=start_pos,
                        end=end_pos,
                        confidence=0.95,
                        source="tool",
                        metadata={"code": item.get("code", ""), "market": item.get("market", "")},
                    ))

            result.entities = self._deduplicate(all_entities)
            result.metadata["stage"] = context.stage
            result.metadata["entity_count"] = len(result.entities)
            result.metadata["layers_used"] = self._summarize_sources(result.entities)
            
        except Exception as e:
            logger.error(f"FinancialNER recognize error: {e}")
            result.metadata["error"] = str(e)

        return result

    @staticmethod
    def _deduplicate(entities: List[Entity]) -> List[Entity]:
        result: List[Entity] = []
        for e in sorted(entities, key=lambda x: -x.confidence):
            if not FinancialNER._overlaps(e, result):
                result.append(e)
        return sorted(result, key=lambda x: x.start)

    @staticmethod
    def _overlaps(entity: Entity, existing: List[Entity]) -> bool:
        for e in existing:
            if not (entity.end <= e.start or entity.start >= e.end):
                return True
        return False

    @staticmethod
    def _summarize_sources(entities: List[Entity]) -> Dict[str, int]:
        sources: Dict[str, int] = {}
        for e in entities:
            sources[e.source] = sources.get(e.source, 0) + 1
        return sources
