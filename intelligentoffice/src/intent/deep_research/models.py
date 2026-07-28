from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional
from datetime import datetime


class ResearchStatus(str, Enum):
    """研究状态枚举"""

    ONGOING = "ongoing"
    FINISHED = "finished"
    FAILED = "failed"


class ResearchTaskType(str, Enum):
    """研究任务类型"""

    SEARCH = "search"  # 网络搜索
    SCRAPE = "scrape"  # 内容抓取
    ANALYZE = "analyze"  # 数据分析
    VERIFY = "verify"  # 事实核查
    WRITE = "write"  # 报告撰写


@dataclass
class ResearchTask:
    """研究任务"""

    id: str
    type: ResearchTaskType
    query: str
    status: ResearchStatus = ResearchStatus.ONGOING
    result: Optional[Any] = None
    error: Optional[str] = None
    created_at: datetime = field(default_factory=datetime.now)
    completed_at: Optional[datetime] = None
    dependencies: List[str] = field(default_factory=list)  # 依赖的任务ID
    priority: int = 0  # 优先级


@dataclass
class ResearchPlan:
    """研究计划"""

    topic: str
    key_questions: List[str] = field(default_factory=list)
    tasks: List[ResearchTask] = field(default_factory=list)
    status: ResearchStatus = ResearchStatus.ONGOING
    completed_steps: List[str] = field(default_factory=list)
    next_queries: List[str] = field(default_factory=list)
    reasoning: str = ""
    coverage_rate: float = 0.0  # 关键问题覆盖率


@dataclass
class EvidenceItem:
    """证据项"""

    id: str
    source_url: str
    source_title: str
    content: str  # 原始内容或摘要
    extracted_data: Optional[Dict[str, Any]] = None  # 结构化数据(表格等)
    credibility_score: float = 0.5  # 可信度评分 0-1
    timestamp: datetime = field(default_factory=datetime.now)
    tags: List[str] = field(default_factory=list)  # 标签:如"财报"、"新闻"
    related_queries: List[str] = field(default_factory=list)


@dataclass
class EvidencePool:
    """证据池"""

    items: List[EvidenceItem] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def add(self, evidence: EvidenceItem) -> None:
        self.items.append(evidence)

    def get_by_tag(self, tag: str) -> List[EvidenceItem]:
        return [item for item in self.items if tag in item.tags]

    def get_top_credible(self, n: int = 5) -> List[EvidenceItem]:
        return sorted(self.items, key=lambda x: x.credibility_score, reverse=True)[:n]


@dataclass
class DeepResearchConfig:
    """深度研究配置"""

    max_iterations: int = 10  # 最大迭代次数
    max_token_budget: int = 100000  # 最大Token预算
    min_coverage_rate: float = 0.9  # 关键问题覆盖率阈值
    parallel_tasks: int = 3  # 并行任务数
    authority_sources: List[str] = field(
        default_factory=lambda: [
            ".gov",
            ".edu",
            "bloomberg.com",
            "reuters.com",
            "sse.com.cn",  # 上交所
            "szse.cn",  # 深交所
        ]
    )
    blacklist_sources: List[str] = field(default_factory=lambda: ["xueqiu.com", "guba.eastmoney.com"])  # 过滤低质源
