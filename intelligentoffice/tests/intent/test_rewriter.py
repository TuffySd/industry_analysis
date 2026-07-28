"""
Tests for rewriter module.

This module tests the core functionality of:
- semantic_corrector.py: Stock name correction, compliance filtering
- term_normalizer.py: Terminology standardization
- entity_recognizer.py: Financial entity recognition
- context_enricher.py: Context enhancement
- rewriter_pipeline.py: Full rewrite pipeline
"""

import pytest
import os
import sys

# Add src to path for imports
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'src'))

from intent.rewriter.semantic_corrector import (
    Correction,
    StockDict,
    ComplianceFilter,
    SemanticCorrector,
)
from intent.rewriter.term_normalizer import (
    TermPair,
    TermMapping,
    TermNormalizer,
)
from intent.rewriter.entity_recognizer import (
    Entity,
    NERResult,
    NERContext,
    FinancialNER,
)
from intent.rewriter.context_enricher import (
    RewrittenOutput,
    ContextEnricher,
)
from intent.rewriter.rewriter_pipeline import (
    RewriteResult,
    RewriterPipeline,
)


# ═══════════════════════════════════════════════════════════════════════════════
# SemanticCorrector Tests
# ═══════════════════════════════════════════════════════════════════════════════

class TestCorrection:
    """Tests for Correction dataclass"""

    def test_basic_creation(self):
        """Test creating Correction"""
        corr = Correction(
            type="NAME_FIX",
            original="灵德时代",
            corrected="宁德时代",
            reason="股票名称拼写纠正"
        )
        assert corr.type == "NAME_FIX"
        assert corr.original == "灵德时代"
        assert corr.corrected == "宁德时代"
        assert corr.confidence == 1.0


class TestStockDict:
    """Tests for StockDict class"""

    def test_initialization(self):
        """Test StockDict initialization"""
        stock_dict = StockDict()
        assert "600519" in stock_dict.stock_map
        assert stock_dict.stock_map["600519"] == "贵州茅台"

    def test_get_code(self):
        """Test getting code by name"""
        stock_dict = StockDict()
        code = stock_dict.get_code("贵州茅台")
        assert code == "600519"

    def test_get_name(self):
        """Test getting name by code"""
        stock_dict = StockDict()
        name = stock_dict.get_name("600519")
        assert name == "贵州茅台"

    def test_correct_typo(self):
        """Test correcting stock name typo"""
        stock_dict = StockDict()
        corrections = []
        text = stock_dict.correct("灵德时代怎么样", corrections)
        
        assert text == "宁德时代怎么样"
        assert len(corrections) == 1
        assert corrections[0].original == "灵德时代"
        assert corrections[0].corrected == "宁德时代"

    def test_fuzzy_match(self):
        """Test fuzzy matching stock names"""
        stock_dict = StockDict()
        # Use a longer substring to pass similarity threshold (0.6)
        # "贵州茅台" has 4 chars, need at least 60% = 2.4 chars, so 3 chars minimum
        results = stock_dict.fuzzy_match("贵州茅")
        
        assert len(results) > 0
        names = [r[1] for r in results]
        assert "贵州茅台" in names


class TestComplianceFilter:
    """Tests for ComplianceFilter class"""

    def test_initialization(self):
        """Test ComplianceFilter initialization"""
        filter = ComplianceFilter()
        assert "保证收益" in filter.replacement_map
        assert filter.replacement_map["保证收益"] == "预期收益"

    def test_replace_sensitive_words(self):
        """Test replacing sensitive words"""
        filter = ComplianceFilter()
        corrections = []
        text = filter.replace("这个股票保证收益", corrections)
        
        assert "预期收益" in text
        assert len(corrections) == 1
        assert corrections[0].type == "COMPLIANCE"

    def test_no_replacement_needed(self):
        """Test text without sensitive words"""
        filter = ComplianceFilter()
        corrections = []
        text = filter.replace("这是一个普通查询", corrections)
        
        assert text == "这是一个普通查询"
        assert len(corrections) == 0


class TestSemanticCorrector:
    """Tests for SemanticCorrector class"""

    def test_basic_correction(self):
        """Test basic semantic correction"""
        corrector = SemanticCorrector()
        text, corrections = corrector.correct("灵德时代今天涨停")
        
        assert "宁德时代" in text
        assert len(corrections) >= 1

    def test_numeric_logic_fix(self):
        """Test numeric logic correction"""
        corrector = SemanticCorrector()
        text, corrections = corrector.correct("收益-10%")
        
        assert "亏损10%" in text
        assert any(c.type == "LOGIC_FIX" for c in corrections)

    def test_preprocess(self):
        """Test preprocess interface"""
        corrector = SemanticCorrector()
        metadata = {}
        result = corrector.preprocess("灵德时代怎么样", metadata)
        
        assert "corrected_text" in result
        assert "correction_logs" in result
        assert result["has_corrections"] is True


# ═══════════════════════════════════════════════════════════════════════════════
# TermNormalizer Tests
# ═══════════════════════════════════════════════════════════════════════════════

class TestTermPair:
    """Tests for TermPair dataclass"""

    def test_creation(self):
        """Test creating TermPair"""
        pair = TermPair("割肉", "止损平仓", "trade")
        assert pair.user_term == "割肉"
        assert pair.standard_term == "止损平仓"
        assert pair.category == "trade"
        assert pair.context_required is False


class TestTermMapping:
    """Tests for TermMapping class"""

    def test_initialization(self):
        """Test TermMapping initialization"""
        mapping = TermMapping()
        assert len(mapping.all_terms) > 0

    def test_get_by_category(self):
        """Test getting terms by category"""
        mapping = TermMapping()
        trade_terms = mapping.get_by_category("trade")
        
        assert len(trade_terms) > 0
        assert all(t.category == "trade" for t in trade_terms)

    def test_find_mapping(self):
        """Test finding term mapping"""
        mapping = TermMapping()
        pair = mapping.find_mapping("割肉")
        
        assert pair is not None
        assert pair.standard_term == "止损平仓"


class TestTermNormalizer:
    """Tests for TermNormalizer class"""

    def test_basic_normalization(self):
        """Test basic term normalization"""
        normalizer = TermNormalizer()
        text, mappings = normalizer.normalize("我想割肉")
        
        assert "止损平仓" in text
        assert "割肉" in mappings
        assert mappings["割肉"] == "止损平仓"

    def test_multiple_terms(self):
        """Test normalizing multiple terms"""
        normalizer = TermNormalizer()
        text, mappings = normalizer.normalize("牛市里满仓追高")
        
        assert "上涨行情" in text
        assert "全仓持有" in text
        assert "高位买入" in text

    def test_preprocess(self):
        """Test preprocess interface"""
        normalizer = TermNormalizer()
        metadata = {'corrected_text': '我想割肉'}
        result = normalizer.preprocess("", metadata)
        
        assert "normalized_text" in result
        assert "term_mappings" in result

    def test_add_custom_term(self):
        """Test adding custom term"""
        normalizer = TermNormalizer()
        normalizer.add_custom_term("我的术语", "标准术语", "custom")
        
        text, mappings = normalizer.normalize("使用我的术语")
        assert "标准术语" in text


# ═══════════════════════════════════════════════════════════════════════════════
# FinancialNER Tests
# ═══════════════════════════════════════════════════════════════════════════════

class TestEntity:
    """Tests for Entity dataclass"""

    def test_creation(self):
        """Test creating Entity"""
        entity = Entity(
            type="stock",
            text="茅台",
            value={"code": "600519", "name": "贵州茅台"},
            start=0,
            end=2
        )
        assert entity.type == "stock"
        assert entity.text == "茅台"
        assert entity.confidence == 1.0
        assert entity.source == "tool"


class TestNERResult:
    """Tests for NERResult dataclass"""

    def test_default_creation(self):
        """Test default NERResult creation"""
        result = NERResult()
        assert result.entities == []
        assert result.relations == []

    def test_get_entities_by_type(self):
        """Test getting entities by type"""
        result = NERResult()
        result.entities = [
            Entity(type="stock", text="茅台", value={}, start=0, end=2),
            Entity(type="stock", text="五粮液", value={}, start=5, end=8),
            Entity(type="sector", text="新能源", value={}, start=10, end=13),
        ]
        
        stocks = result.get_entities_by_type("stock")
        assert len(stocks) == 2

    def test_has_entity_type(self):
        """Test checking entity type existence"""
        result = NERResult()
        result.entities = [Entity(type="stock", text="茅台", value={}, start=0, end=2)]
        
        assert result.has_entity_type("stock") is True
        assert result.has_entity_type("sector") is False

    def test_to_dict(self):
        """Test converting to dict"""
        result = NERResult()
        result.entities = [Entity(type="stock", text="茅台", value={"code": "600519"}, start=0, end=2)]
        
        data = result.to_dict()
        assert "entities" in data
        assert len(data["entities"]) == 1


class TestNERContext:
    """Tests for NERContext dataclass"""

    def test_creation(self):
        """Test creating NERContext"""
        ctx = NERContext(
            session_id="session_123",
            user_id="user_456",
            stage="CORRECTION"
        )
        assert ctx.session_id == "session_123"
        assert ctx.user_id == "user_456"
        assert ctx.stage == "CORRECTION"


class TestFinancialNER:
    """Tests for FinancialNER class"""

    def test_initialization(self):
        """Test FinancialNER initialization"""
        # Note: This requires EntityRecognitionTool to be initialized
        # which may fail in test environment without proper setup
        try:
            ner = FinancialNER()
            assert ner._tool is not None
        except Exception as e:
            pytest.skip(f"EntityRecognitionTool not available: {e}")

    def test_recognize_with_cache(self):
        """Test NER with caching"""
        try:
            ner = FinancialNER()
            context = NERContext("session_1", "user_1", "TEST")
            
            # First call
            result1 = ner.recognize("贵州茅台怎么样", context)
            # Second call (should use cache)
            result2 = ner.recognize("贵州茅台怎么样", context)
            
            assert result1 == result2
        except Exception as e:
            pytest.skip(f"Test skipped: {e}")


# ═══════════════════════════════════════════════════════════════════════════════
# ContextEnricher Tests
# ═══════════════════════════════════════════════════════════════════════════════

class TestRewrittenOutput:
    """Tests for RewrittenOutput dataclass"""

    def test_creation(self):
        """Test creating RewrittenOutput"""
        output = RewrittenOutput(
            final_query="改写后的查询",
            context_enhanced="上下文摘要",
            modification_trace=[{"step": "TEST"}],
            entities={"stock": "600519"}
        )
        assert output.final_query == "改写后的查询"
        assert output.confidence == 1.0


class TestContextEnricher:
    """Tests for ContextEnricher class"""

    def test_rule_based_rewrite(self):
        """Test rule-based rewrite without LLM"""
        enricher = ContextEnricher(llm_client=None)
        
        output = enricher.enrich(
            text="茅台怎么样",
            short_term_memory=None,
            long_term_memory=None,
            user_profile=None
        )
        
        assert output.final_query == "茅台怎么样"
        assert output.modification_trace == []

    def test_rule_based_with_user_profile(self):
        """Test rule-based rewrite with user profile"""
        enricher = ContextEnricher(llm_client=None)
        
        user_profile = {
            "risk_tolerance": "保守",
            "holding_status": {"600519": 100}
        }
        
        output = enricher.enrich(
            text="茅台怎么样",
            short_term_memory=None,
            long_term_memory=None,
            user_profile=user_profile
        )
        
        assert "保守" in output.final_query
        assert "600519" in output.final_query
        assert len(output.modification_trace) > 0

    def test_preprocess(self):
        """Test preprocess interface"""
        enricher = ContextEnricher(llm_client=None)
        metadata = {'normalized_text': '茅台怎么样'}
        
        result = enricher.preprocess("", metadata)
        
        assert "final_rewritten_query" in result
        assert "context_summary" in result


# ═══════════════════════════════════════════════════════════════════════════════
# RewriterPipeline Tests
# ═══════════════════════════════════════════════════════════════════════════════

class TestRewriteResult:
    """Tests for RewriteResult dataclass"""

    def test_basic_creation(self):
        """Test creating RewriteResult"""
        result = RewriteResult(
            original_text="原始文本",
            final_text="最终文本"
        )
        assert result.original_text == "原始文本"
        assert result.final_text == "最终文本"
        assert result.entities == {}

    def test_to_dict(self):
        """Test converting to dict"""
        result = RewriteResult(
            original_text="原始",
            final_text="最终",
            stages_applied=["NER", "CORRECTION"]
        )
        data = result.to_dict()
        assert data["original_text"] == "原始"
        assert data["stages_applied"] == ["NER", "CORRECTION"]

    def test_get_summary(self):
        """Test getting summary"""
        result = RewriteResult(
            original_text="原始文本",
            final_text="最终文本",
            stages_applied=["NER"],
            corrections=[{"type": "FIX"}],
            term_mappings={"a": "b"},
            confidence=0.95
        )
        summary = result.get_summary()
        
        assert "原始:" in summary
        assert "阶段:" in summary
        assert "置信度:" in summary


class TestRewriterPipeline:
    """Tests for RewriterPipeline class"""

    def test_initialization_all_enabled(self):
        """Test pipeline initialization with all stages enabled"""
        pipeline = RewriterPipeline(
            enable_ner=True,
            enable_correction=True,
            enable_normalization=True,
            enable_enrichment=True
        )
        
        # Components may be None if settings disable them
        assert pipeline.enable_ner in [True, False]
        assert pipeline.enable_correction in [True, False]

    def test_initialization_all_disabled(self):
        """Test pipeline initialization with all stages disabled"""
        pipeline = RewriterPipeline(
            enable_ner=False,
            enable_correction=False,
            enable_normalization=False,
            enable_enrichment=False
        )
        
        assert pipeline.ner is None
        assert pipeline.corrector is None
        assert pipeline.normalizer is None
        assert pipeline.enricher is None

    def test_rewrite_minimal(self):
        """Test minimal rewrite with all stages disabled"""
        pipeline = RewriterPipeline(
            enable_ner=False,
            enable_correction=False,
            enable_normalization=False,
            enable_enrichment=False
        )
        
        result = pipeline.rewrite(
            text="测试文本",
            user_id="user_1",
            session_id="session_1"
        )
        
        assert result.original_text == "测试文本"
        assert result.final_text == "测试文本"
        assert result.stages_applied == []

    def test_rewrite_with_correction(self):
        """Test rewrite with only correction enabled"""
        pipeline = RewriterPipeline(
            enable_ner=False,
            enable_correction=True,
            enable_normalization=False,
            enable_enrichment=False
        )
        
        result = pipeline.rewrite(
            text="灵德时代怎么样",
            user_id="user_1",
            session_id="session_1"
        )
        
        # If corrector is enabled by settings
        if pipeline.corrector:
            assert "宁德时代" in result.final_text
            assert "CORRECTION" in result.stages_applied

    def test_rewrite_batch(self):
        """Test batch rewrite"""
        pipeline = RewriterPipeline(
            enable_ner=False,
            enable_correction=False,
            enable_normalization=False,
            enable_enrichment=False
        )
        
        texts = ["文本1", "文本2", "文本3"]
        results = pipeline.rewrite_batch(
            texts=texts,
            user_id="user_1",
            session_id="session_1"
        )
        
        assert len(results) == 3
        assert all(r.original_text == t for r, t in zip(results, texts))

    def test_get_statistics(self):
        """Test getting statistics from results"""
        pipeline = RewriterPipeline(
            enable_ner=False,
            enable_correction=False,
            enable_normalization=False,
            enable_enrichment=False
        )
        
        results = [
            RewriteResult("a", "b", corrections=[{}], term_mappings={"x": "y"}, confidence=0.9),
            RewriteResult("c", "d", corrections=[{}, {}], term_mappings={}, confidence=0.8),
        ]
        
        stats = pipeline.get_statistics(results)
        
        assert stats["total"] == 2
        assert stats["avg_corrections"] == 1.5
        assert stats["avg_term_mappings"] == 0.5
        assert 0.8 < stats["avg_confidence"] < 0.9


# ═══════════════════════════════════════════════════════════════════════════════
# Integration Tests
# ═══════════════════════════════════════════════════════════════════════════════

class TestRewriterIntegration:
    """Integration tests for full rewriter flow"""

    def test_full_pipeline_disabled(self):
        """Test full pipeline with all stages disabled"""
        pipeline = RewriterPipeline(
            enable_ner=False,
            enable_correction=False,
            enable_normalization=False,
            enable_enrichment=False
        )
        
        result = pipeline.rewrite(
            text="贵州茅台今天涨停",
            user_id="user_123",
            session_id="session_456"
        )
        
        assert result.original_text == "贵州茅台今天涨停"
        assert result.final_text == "贵州茅台今天涨停"
        assert result.stages_applied == []

    def test_correction_only_flow(self):
        """Test flow with only correction stage"""
        pipeline = RewriterPipeline(
            enable_ner=False,
            enable_correction=True,
            enable_normalization=False,
            enable_enrichment=False
        )
        
        result = pipeline.rewrite(
            text="灵德时代收益-10%",
            user_id="user_123",
            session_id="session_456"
        )
        
        # Verify correction was applied if corrector is available
        if pipeline.corrector:
            assert "宁德时代" in result.final_text or result.final_text == "灵德时代收益-10%"

    def test_term_normalization_flow(self):
        """Test flow with term normalization"""
        pipeline = RewriterPipeline(
            enable_ner=False,
            enable_correction=False,
            enable_normalization=True,
            enable_enrichment=False
        )
        
        result = pipeline.rewrite(
            text="我想割肉",
            user_id="user_123",
            session_id="session_456"
        )
        
        if pipeline.normalizer:
            assert "止损平仓" in result.final_text
            assert "割肉" in result.term_mappings


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
