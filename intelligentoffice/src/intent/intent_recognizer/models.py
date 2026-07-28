from enum import Enum
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


class IntentRelation(str, Enum):
    SEQUENTIAL = "SEQUENTIAL"
    OVERRIDE = "OVERRIDE"
    ABANDON = "ABANDON"
    CONTRAST = "CONTRAST"
    PARALLEL = "PARALLEL"


class SwitchType(str, Enum):
    ABANDON = "ABANDON"
    OVERRIDE = "OVERRIDE"
    CONTRAST = "CONTRAST"


@dataclass
class UserContext:
    """用户上下文，用于意图决策和切换记录。"""

    user_id: str
    risk_level: Optional[str] = None
    profile_tags: Dict[str, Any] = field(default_factory=dict)
    session_id: Optional[str] = None


@dataclass
class IntentNode:
    """LLM输出的原子意图节点。"""

    id: str
    type: str
    slots: Dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    relation: IntentRelation = IntentRelation.SEQUENTIAL
    is_composite: bool = False


@dataclass
class TreeNode:
    """意图树中的节点。"""

    id: str
    type: str
    slots: Dict[str, Any] = field(default_factory=dict)
    children: List["TreeNode"] = field(default_factory=list)
    confidence: float = 1.0
    relation: Optional[IntentRelation] = None


@dataclass
class SwitchSignal:
    """意图切换信号，由上游COT/策略识别。"""

    node_index: int
    type: SwitchType
    from_node_id: Optional[str] = None
    trigger: Optional[str] = None  # 触发原因，如"USER_INTERRUPT"、"RISK_MISMATCH"


@dataclass
class SwitchEvent:
    """一次实际发生的意图切换事件，记录在意图树元数据中。"""

    from_node_id: Optional[str]
    to_node_id: str
    trigger: Optional[str]
    risk_level: Optional[str]


@dataclass
class IntentMetadata:
    """意图树的元数据，用于审计和诊断。"""

    user_context: Optional[UserContext] = None
    switch_events: List[SwitchEvent] = field(default_factory=list)
    raw_model_output: Optional[Dict[str, Any]] = None


@dataclass
class IntentTree:
    """多层意图树结构，支持多意图&切换。"""

    root: Optional[TreeNode] = None
    active_path: List[TreeNode] = field(default_factory=list)
    metadata: IntentMetadata = field(default_factory=IntentMetadata)

    def set_root(self, root: TreeNode) -> None:
        self.root = root

    def set_active_path(self, path: List[TreeNode]) -> None:
        self.active_path = path

    def get_active_leaf(self) -> Optional[TreeNode]:
        if not self.active_path:
            return None
        return self.active_path[-1]
