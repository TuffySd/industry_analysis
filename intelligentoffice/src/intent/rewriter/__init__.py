"""
问题改写模块

在消息传递给Agent前进行多层次改写：
- 实体识别：识别金融实体（股票、金额、日期等）
- 语义改写：纠正错误、规范化表达
- 术语改写：用户术语转标准术语
- 上下文改写：结合记忆和用户画像增强上下文
"""

from .entity_recognizer import FinancialNER, NERResult, NERContext, StockKnowledgeBase, Entity
from .semantic_corrector import SemanticCorrector
from .term_normalizer import TermNormalizer
from .context_enricher import ContextEnricher
from .rewriter_pipeline import RewriterPipeline, RewriteResult

__all__ = [
    "FinancialNER",
    "NERResult",
    "NERContext",
    "StockKnowledgeBase",
    "Entity",
    "SemanticCorrector",
    "TermNormalizer",
    "ContextEnricher",
    "RewriterPipeline",
    "RewriteResult",
]
