"""
问题改写管道

整合实体识别、语义改写、术语标准化和上下文增强
提供统一的改写接口
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field
from src.app.config import settings
from .entity_recognizer import FinancialNER, NERContext
from .semantic_corrector import SemanticCorrector
from .term_normalizer import TermNormalizer
from .context_enricher import ContextEnricher


@dataclass
class RewriteResult:
    """改写结果"""
    original_text: str  # 原始文本
    final_text: str  # 最终改写文本
    
    # 各阶段结果
    corrected_text: Optional[str] = None
    normalized_text: Optional[str] = None
    enriched_text: Optional[str] = None
    
    # 识别的实体
    entities: Dict[str, Any] = field(default_factory=dict)
    
    # 修改记录
    corrections: List[Dict] = field(default_factory=list)
    term_mappings: Dict[str, str] = field(default_factory=dict)
    modification_trace: List[Dict] = field(default_factory=list)
    
    # 元信息
    stages_applied: List[str] = field(default_factory=list)
    confidence: float = 1.0
    
    def to_dict(self) -> Dict[str, Any]:
        """转换为字典"""
        return {
            "original_text": self.original_text,
            "final_text": self.final_text,
            "corrected_text": self.corrected_text,
            "normalized_text": self.normalized_text,
            "enriched_text": self.enriched_text,
            "entities": self.entities,
            "corrections": self.corrections,
            "term_mappings": self.term_mappings,
            "modification_trace": self.modification_trace,
            "stages_applied": self.stages_applied,
            "confidence": self.confidence
        }
    
    def get_summary(self) -> str:
        """获取改写摘要"""
        lines = [
            f"原始: {self.original_text}",
            f"最终: {self.final_text}",
            f"阶段: {' → '.join(self.stages_applied)}",
            f"纠错: {len(self.corrections)}处",
            f"术语: {len(self.term_mappings)}个",
            f"置信度: {self.confidence:.2f}"
        ]
        return "\n".join(lines)


class RewriterPipeline:
    """
    问题改写管道
    
    按顺序执行：
    1. 实体识别（可选）
    2. 语义改写（纠错）
    3. 术语标准化
    4. 上下文增强
    """
    
    def __init__(
        self,
        enable_ner: bool = True,
        enable_correction: bool = True,
        enable_normalization: bool = True,
        enable_enrichment: bool = True,
        llm_client=None
    ):
        """
        初始化改写管道
        
        Args:
            enable_ner: 启用实体识别
            enable_correction: 启用语义纠正
            enable_normalization: 启用术语标准化
            enable_enrichment: 启用上下文增强
            llm_client: LLM客户端（用于上下文增强）
        """
        self.enable_ner = enable_ner
        self.enable_correction = enable_correction
        self.enable_normalization = enable_normalization
        self.enable_enrichment = enable_enrichment
        
        # 初始化各组件（受配置控制）
        if enable_ner and settings.ENABLE_ENTITY_RECOGNITION:
            self.ner = FinancialNER()
        else:
            self.ner = None
            self.enable_ner = False
        
        if enable_correction and settings.ENABLE_SEMANTIC_REWRITE:
            self.corrector = SemanticCorrector()
        else:
            self.corrector = None
            self.enable_correction = False
        
        if enable_normalization and settings.ENABLE_TERM_NORMALIZATION:
            self.normalizer = TermNormalizer()
        else:
            self.normalizer = None
            self.enable_normalization = False
        
        if enable_enrichment and settings.ENABLE_CONTEXT_ENRICHMENT:
            self.enricher = ContextEnricher(llm_client=llm_client)
        else:
            self.enricher = None
            self.enable_enrichment = False
    
    def rewrite(
        self,
        text: str,
        user_id: str,
        session_id: str,
        short_term_memory: Optional[List] = None,
        long_term_memory: Optional[str] = None,
        user_profile: Optional[Dict] = None
    ) -> RewriteResult:
        """
        执行完整的问题改写
        
        Args:
            text: 原始文本
            user_id: 用户ID
            session_id: 会话ID
            short_term_memory: 短期记忆
            long_term_memory: 长期记忆
            user_profile: 用户画像
            
        Returns:
            改写结果
        """
        result = RewriteResult(original_text=text, final_text=text)
        current_text = text
        metadata = {}
        
        # Stage 1: 实体识别（用于后续阶段）
        if self.enable_ner:
            ner_context = NERContext(
                session_id=session_id,
                user_id=user_id,
                stage="CORRECTION",
                user_profile=user_profile
            )
            ner_result = self.ner.recognize(current_text, ner_context)
            # 按类型聚合成列表，保留所有识别到的实体
            entities_dict: Dict[str, List] = {}
            for entity in ner_result.entities:
                entities_dict.setdefault(entity.type, []).append(entity.value)
            result.entities = entities_dict
            result.stages_applied.append("NER")
            
            # ===== 调试：打印实体识别结果 =====
            import sys
            import json
            sys.stderr.write("\n" + "="*60 + "\n")
            sys.stderr.write("🔍 [实体识别结果 - rewriter_pipeline]\n")
            sys.stderr.write("="*60 + "\n")
            sys.stderr.write(f"输入文本: {current_text}\n")
            sys.stderr.write(f"识别结果 JSON:\n")
            sys.stderr.write(json.dumps(entities_dict, ensure_ascii=False, indent=2))
            sys.stderr.write("\n" + "="*60 + "\n")
            sys.stderr.flush()
        
        # Stage 2: 语义纠正
        if self.enable_correction:
            corrected_text, corrections = self.corrector.correct(
                current_text,
                metadata
            )
            result.corrected_text = corrected_text
            result.corrections = [
                {
                    'type': c.type,
                    'original': c.original,
                    'corrected': c.corrected,
                    'reason': c.reason
                }
                for c in corrections
            ]
            current_text = corrected_text
            result.stages_applied.append("CORRECTION")
        
        # Stage 3: 术语标准化
        if self.enable_normalization:
            context = {
                'long_term_context': long_term_memory or '',
                'short_term_memory': short_term_memory or [],
            }
            normalized_text, mappings = self.normalizer.normalize(
                current_text,
                context
            )
            result.normalized_text = normalized_text
            result.term_mappings = mappings
            current_text = normalized_text
            result.stages_applied.append("TERMINOLOGY")
        
        # Stage 4: 上下文增强
        if self.enable_enrichment:
            enriched_output = self.enricher.enrich(
                current_text,
                short_term_memory,
                long_term_memory,
                user_profile,
                {
                    'correction_logs': result.corrections,
                    'term_mappings': result.term_mappings
                }
            )
            result.enriched_text = enriched_output.final_query
            result.modification_trace = enriched_output.modification_trace
            # 合并上下文增强阶段的实体（追加不覆盖）
            for k, v in enriched_output.entities.items():
                if k in result.entities and isinstance(result.entities[k], list):
                    if isinstance(v, list):
                        result.entities[k].extend(v)
                    else:
                        result.entities[k].append(v)
                else:
                    result.entities[k] = v if isinstance(v, list) else [v]
            result.confidence = enriched_output.confidence
            current_text = enriched_output.final_query
            result.stages_applied.append("CONTEXT")
        
        # 设置最终文本
        result.final_text = current_text
        
        return result
    
    def rewrite_batch(
        self,
        texts: List[str],
        user_id: str,
        session_id: str,
        **kwargs
    ) -> List[RewriteResult]:
        """
        批量改写
        
        Args:
            texts: 文本列表
            user_id: 用户ID
            session_id: 会话ID
            **kwargs: 其他参数
            
        Returns:
            改写结果列表
        """
        results = []
        
        for text in texts:
            result = self.rewrite(
                text,
                user_id,
                session_id,
                **kwargs
            )
            results.append(result)
        
        return results
    
    def get_statistics(self, results: List[RewriteResult]) -> Dict[str, Any]:
        """
        获取批量改写统计
        
        Args:
            results: 改写结果列表
            
        Returns:
            统计信息
        """
        total = len(results)
        
        stats = {
            "total": total,
            "avg_corrections": sum(len(r.corrections) for r in results) / total if total > 0 else 0,
            "avg_term_mappings": sum(len(r.term_mappings) for r in results) / total if total > 0 else 0,
            "avg_confidence": sum(r.confidence for r in results) / total if total > 0 else 0,
            "stages_usage": {}
        }
        
        # 统计各阶段使用情况
        for result in results:
            for stage in result.stages_applied:
                stats["stages_usage"][stage] = stats["stages_usage"].get(stage, 0) + 1
        
        return stats
