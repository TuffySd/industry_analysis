from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol


@dataclass
class LLMRequest:
    operation: str
    messages: List[Dict[str, str]]
    response_schema: Optional[Dict[str, Any]] = None
    context: Dict[str, Any] = field(default_factory=dict)
    temperature: Optional[float] = None
    max_output_tokens: Optional[int] = None
    idempotency_key: Optional[str] = None


@dataclass
class LLMResponse:
    text: str
    parsed: Optional[Dict[str, Any]]
    model: str
    request_id: Optional[str]
    finish_reason: Optional[str]
    usage: Dict[str, Any]
    latency_seconds: float
    retries: int


class LLMClient(Protocol):
    def health_check(self) -> Dict[str, Any]:
        ...

    def generate_text(self, request: LLMRequest) -> LLMResponse:
        ...

    def generate_structured(self, request: LLMRequest) -> LLMResponse:
        ...

