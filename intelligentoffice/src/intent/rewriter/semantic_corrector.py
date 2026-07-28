"""
语义改写模块

进行语义层面的纠错和规范化：
- 股票名称纠错
- 数值逻辑校验
- 合规敏感词过滤
"""

from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
import re


@dataclass
class Correction:
    """纠正记录"""
    type: str  # 纠正类型: NAME_FIX/LOGIC_FIX/COMPLIANCE
    original: str  # 原始文本
    corrected: str  # 纠正后文本
    reason: str  # 纠正原因
    confidence: float = 1.0


class StockDict:
    """
    股票字典
    
    维护股票代码-名称映射，支持模糊匹配和纠错
    """
    
    def __init__(self):
        """初始化股票字典"""
        # 股票代码-名称映射（示例数据）
        self.stock_map = {
            "600519": "贵州茅台",
            "000858": "五粮液",
            "300750": "宁德时代",
            "000333": "美的集团",
            "601318": "中国平安",
            "600036": "招商银行",
            "000001": "平安银行",
            "601012": "隆基绿能",
        }
        
        # 名称-代码映射
        self.name_to_code = {v: k for k, v in self.stock_map.items()}
        
        # 常见错误映射（手工维护）
        self.typo_map = {
            "灵德时代": "宁德时代",
            "灵德": "宁德时代",
            "茅泰": "贵州茅台",
            "五浪液": "五粮液",
            "招商银航": "招商银行",
        }
    
    def correct(self, text: str, corrections: List[Correction]) -> str:
        """
        纠正文本中的股票名称错误
        
        Args:
            text: 输入文本
            corrections: 纠正记录列表（输出参数）
            
        Returns:
            纠正后的文本
        """
        corrected_text = text
        
        # 应用typo映射
        for typo, correct_name in self.typo_map.items():
            if typo in corrected_text:
                corrected_text = corrected_text.replace(typo, correct_name)
                corrections.append(Correction(
                    type="NAME_FIX",
                    original=typo,
                    corrected=correct_name,
                    reason=f"股票名称拼写纠正",
                    confidence=1.0
                ))
        
        return corrected_text
    
    def get_code(self, name: str) -> Optional[str]:
        """根据名称获取股票代码"""
        return self.name_to_code.get(name)
    
    def get_name(self, code: str) -> Optional[str]:
        """根据代码获取股票名称"""
        return self.stock_map.get(code)
    
    def fuzzy_match(self, query: str, threshold: float = 0.6) -> List[Tuple[str, str, float]]:
        """
        模糊匹配股票名称
        
        Args:
            query: 查询文本
            threshold: 相似度阈值
            
        Returns:
            匹配结果列表 [(代码, 名称, 相似度)]
        """
        results = []
        
        for code, name in self.stock_map.items():
            # 简单的子串匹配
            if query in name or name in query:
                similarity = len(query) / len(name) if len(name) > 0 else 0
                if similarity >= threshold:
                    results.append((code, name, similarity))
        
        # 按相似度排序
        results.sort(key=lambda x: x[2], reverse=True)
        
        return results


class ComplianceFilter:
    """
    合规过滤器
    
    过滤和替换不合规的表达
    """
    
    def __init__(self):
        """初始化合规过滤器"""
        # 敏感词-替换词映射
        self.replacement_map = {
            "代客理财": "个人投资",
            "保证收益": "预期收益",
            "稳赚": "稳健",
            "包赚": "预期盈利",
            "内幕消息": "市场信息",
            "必涨": "看好",
            "必跌": "看空",
            "割韭菜": "市场波动",
        }
    
    def replace(self, text: str, corrections: List[Correction]) -> str:
        """
        替换敏感词
        
        Args:
            text: 输入文本
            corrections: 纠正记录列表
            
        Returns:
            过滤后的文本
        """
        filtered_text = text
        
        for sensitive, replacement in self.replacement_map.items():
            if sensitive in filtered_text:
                filtered_text = filtered_text.replace(sensitive, replacement)
                corrections.append(Correction(
                    type="COMPLIANCE",
                    original=sensitive,
                    corrected=replacement,
                    reason="合规要求替换",
                    confidence=1.0
                ))
        
        return filtered_text


class SemanticCorrector:
    """
    语义纠正器
    
    整合股票名称纠错、逻辑校验、合规过滤
    """
    
    def __init__(self):
        """初始化语义纠正器"""
        self.stock_dict = StockDict()
        self.compliance_filter = ComplianceFilter()
    
    def correct(
        self,
        text: str,
        metadata: Optional[Dict] = None
    ) -> Tuple[str, List[Correction]]:
        """
        执行语义纠正
        
        Args:
            text: 输入文本
            metadata: 元数据
            
        Returns:
            (纠正后的文本, 纠正记录列表)
        """
        corrected = text
        corrections = []
        
        # 1. 股票名称纠错
        corrected = self.stock_dict.correct(corrected, corrections)
        
        # 2. 数值逻辑校验
        corrected = self._fix_numeric_logic(corrected, corrections)
        
        # 3. 合规敏感词过滤
        corrected = self.compliance_filter.replace(corrected, corrections)
        
        return corrected, corrections
    
    def _fix_numeric_logic(self, text: str, corrections: List[Correction]) -> str:
        """
        修复数值逻辑错误
        
        例如："收益-10%" 应为 "亏损10%"
        """
        corrected_text = text
        
        # 规则1: 收益为负值应改为亏损
        pattern = r'收益\s*-\s*(\d+\.?\d*)%?'
        matches = list(re.finditer(pattern, corrected_text))
        
        for match in matches:
            original = match.group(0)
            percentage = match.group(1)
            corrected = f"亏损{percentage}%"
            
            corrected_text = corrected_text.replace(original, corrected)
            corrections.append(Correction(
                type="LOGIC_FIX",
                original=original,
                corrected=corrected,
                reason="收益负值应为亏损",
                confidence=1.0
            ))
        
        # 规则2: 盈利为负值
        pattern = r'盈利\s*-\s*(\d+\.?\d*)'
        matches = list(re.finditer(pattern, corrected_text))
        
        for match in matches:
            original = match.group(0)
            amount = match.group(1)
            corrected = f"亏损{amount}"
            
            corrected_text = corrected_text.replace(original, corrected)
            corrections.append(Correction(
                type="LOGIC_FIX",
                original=original,
                corrected=corrected,
                reason="盈利负值应为亏损",
                confidence=1.0
            ))
        
        return corrected_text
    
    def preprocess(self, msg_content: str, msg_metadata: Dict) -> Dict:
        """
        消息预处理接口
        
        Args:
            msg_content: 消息内容
            msg_metadata: 消息元数据
            
        Returns:
            更新后的元数据
        """
        corrected_text, corrections = self.correct(msg_content, msg_metadata)
        
        # 更新元数据
        msg_metadata['corrected_text'] = corrected_text
        msg_metadata['correction_logs'] = [
            {
                'type': c.type,
                'original': c.original,
                'corrected': c.corrected,
                'reason': c.reason,
                'confidence': c.confidence
            }
            for c in corrections
        ]
        msg_metadata['has_corrections'] = len(corrections) > 0
        
        return msg_metadata
