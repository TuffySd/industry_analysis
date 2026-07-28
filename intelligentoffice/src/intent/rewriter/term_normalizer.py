"""
术语标准化模块

将用户术语转换为标准术语：
- 用户术语库
- 术语映射
- 上下文相关术语替换
"""

from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass


@dataclass
class TermPair:
    """术语对"""
    user_term: str  # 用户术语
    standard_term: str  # 标准术语
    category: str  # 术语类别
    context_required: bool = False  # 是否需要上下文


class TermMapping:
    """
    术语映射库
    
    维护用户术语到标准术语的映射关系
    """
    
    def __init__(self):
        """初始化术语映射"""
        # 交易类术语
        self.trade_terms = [
            TermPair("割肉", "止损平仓", "trade"),
            TermPair("抄底", "低位建仓", "trade"),
            TermPair("追高", "高位买入", "trade"),
            TermPair("清仓", "全部卖出", "trade"),
            TermPair("满仓", "全仓持有", "trade"),
            TermPair("空仓", "无持仓", "trade"),
            TermPair("加码", "加仓", "trade"),
            TermPair("减持", "减仓", "trade"),
            TermPair("打新", "申购新股", "trade"),
        ]
        
        # 市场类术语
        self.market_terms = [
            TermPair("牛市", "上涨行情", "market"),
            TermPair("熊市", "下跌行情", "market"),
            TermPair("横盘", "震荡整理", "market"),
            TermPair("涨停", "达到涨幅上限", "market"),
            TermPair("跌停", "达到跌幅下限", "market"),
            TermPair("放量", "成交量放大", "market"),
            TermPair("缩量", "成交量萎缩", "market"),
        ]
        
        # 产品类术语
        self.product_terms = [
            TermPair("宝宝类", "货币基金", "product"),
            TermPair("固收", "固定收益产品", "product"),
            TermPair("权益", "股票型基金", "product"),
            TermPair("混合", "混合型基金", "product"),
        ]
        
        # 指标类术语
        self.indicator_terms = [
            TermPair("市盈率", "PE比率", "indicator"),
            TermPair("市净率", "PB比率", "indicator"),
            TermPair("净资产收益率", "ROE", "indicator"),
            TermPair("市销率", "PS比率", "indicator"),
        ]
        
        # 上下文相关术语
        self.context_terms = [
            TermPair("那个产品", "<CONTEXT_PRODUCT>", "context", context_required=True),
            TermPair("刚才说的", "<CONTEXT_REFERENCE>", "context", context_required=True),
            TermPair("它", "<CONTEXT_IT>", "context", context_required=True),
        ]
        
        # 合并所有术语
        self.all_terms = (
            self.trade_terms +
            self.market_terms +
            self.product_terms +
            self.indicator_terms +
            self.context_terms
        )
    
    def get_all(self) -> List[TermPair]:
        """获取所有术语对"""
        return self.all_terms
    
    def get_by_category(self, category: str) -> List[TermPair]:
        """按类别获取术语对"""
        return [t for t in self.all_terms if t.category == category]
    
    def find_mapping(self, user_term: str) -> Optional[TermPair]:
        """查找术语映射"""
        for term_pair in self.all_terms:
            if term_pair.user_term == user_term:
                return term_pair
        return None


class TermNormalizer:
    """
    术语标准化器
    
    将用户术语转换为标准金融术语
    """
    
    def __init__(self):
        """初始化术语标准化器"""
        self.term_map = TermMapping()
    
    def normalize(
        self,
        text: str,
        context: Optional[Dict] = None
    ) -> Tuple[str, Dict[str, str]]:
        """
        标准化文本中的术语
        
        Args:
            text: 输入文本
            context: 上下文信息（用于解析上下文相关术语）
            
        Returns:
            (标准化后的文本, 应用的映射字典)
        """
        normalized_text = text
        applied_mappings = {}
        
        # 应用术语映射
        for term_pair in self.term_map.get_all():
            if term_pair.user_term in normalized_text:
                if term_pair.context_required:
                    # 需要上下文的术语
                    replacement = self._resolve_context_term(
                        term_pair,
                        context or {}
                    )
                else:
                    # 直接替换
                    replacement = term_pair.standard_term
                
                if replacement:
                    normalized_text = normalized_text.replace(
                        term_pair.user_term,
                        replacement
                    )
                    applied_mappings[term_pair.user_term] = replacement
        
        return normalized_text, applied_mappings
    
    def _resolve_context_term(
        self,
        term_pair: TermPair,
        context: Dict
    ) -> Optional[str]:
        """
        解析上下文相关术语
        
        Args:
            term_pair: 术语对
            context: 上下文
            
        Returns:
            解析后的标准术语
        """
        if term_pair.standard_term == "<CONTEXT_PRODUCT>":
            # 从上下文提取最后提到的产品
            if 'long_term_context' in context:
                product = self._extract_last_product(
                    context['long_term_context']
                )
                if product:
                    product_id = context.get('product_id', '')
                    return f"{product}（产品ID: {product_id}）" if product_id else product
        
        elif term_pair.standard_term == "<CONTEXT_REFERENCE>":
            # 从短期记忆提取引用
            if 'short_term_memory' in context:
                last_msg = context['short_term_memory'][-1] if context['short_term_memory'] else None
                if last_msg and hasattr(last_msg, 'content'):
                    return f"[引用: {last_msg.content[:30]}...]"
        
        elif term_pair.standard_term == "<CONTEXT_IT>":
            # 从上下文推断"它"的指代
            if 'last_mentioned_entity' in context:
                return context['last_mentioned_entity']
        
        return None
    
    def _extract_last_product(self, context_text: str) -> Optional[str]:
        """
        从上下文文本提取最后提到的产品
        
        Args:
            context_text: 上下文文本
            
        Returns:
            产品名称
        """
        # 简化实现：查找产品类关键词
        product_keywords = ['基金', '股票', '债券', '理财']
        
        for keyword in product_keywords:
            if keyword in context_text:
                # 提取产品名称（简单规则）
                import re
                pattern = f'([\\u4e00-\\u9fa5]+){keyword}'
                matches = re.findall(pattern, context_text)
                if matches:
                    return matches[-1] + keyword  # 返回最后一个
        
        return None
    
    def preprocess(self, msg_content: str, msg_metadata: Dict) -> Dict:
        """
        消息预处理接口
        
        Args:
            msg_content: 消息内容
            msg_metadata: 消息元数据
            
        Returns:
            更新后的元数据
        """
        # 获取已纠正的文本（如果有）
        text = msg_metadata.get('corrected_text', msg_content)
        
        # 构建上下文
        context = {
            'long_term_context': msg_metadata.get('long_term_context', ''),
            'short_term_memory': msg_metadata.get('short_term_memory', []),
            'last_mentioned_entity': msg_metadata.get('last_mentioned_entity')
        }
        
        # 标准化术语
        normalized_text, mappings = self.normalize(text, context)
        
        # 更新元数据
        msg_metadata['normalized_text'] = normalized_text
        msg_metadata['term_mappings'] = mappings
        msg_metadata['has_term_normalization'] = len(mappings) > 0
        
        return msg_metadata
    
    def add_custom_term(
        self,
        user_term: str,
        standard_term: str,
        category: str = "custom"
    ):
        """
        添加自定义术语映射
        
        Args:
            user_term: 用户术语
            standard_term: 标准术语
            category: 类别
        """
        term_pair = TermPair(user_term, standard_term, category)
        self.term_map.all_terms.append(term_pair)
    
    def get_applied_mappings_summary(self, mappings: Dict[str, str]) -> str:
        """
        生成术语映射摘要
        
        Args:
            mappings: 应用的映射字典
            
        Returns:
            摘要文本
        """
        if not mappings:
            return "未进行术语标准化"
        
        summary_items = [
            f"{user} → {standard}"
            for user, standard in mappings.items()
        ]
        
        return f"术语标准化: {'; '.join(summary_items)}"
