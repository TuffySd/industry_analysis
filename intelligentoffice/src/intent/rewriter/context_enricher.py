"""
上下文增强模块

结合短期记忆、长期记忆和用户画像进行上下文改写
使用LLM生成合规、精准、无歧义的指令
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass
import json


@dataclass
class RewrittenOutput:
    """改写输出"""
    final_query: str  # 最终改写查询
    context_enhanced: str  # 上下文增强摘要
    modification_trace: List[Dict[str, str]]  # 修改追踪
    entities: Dict[str, Any]  # 提取的实体
    confidence: float = 1.0  # 置信度


class ContextEnricher:
    """
    上下文增强器
    
    综合短期记忆、长期记忆、用户特征进行深度改写
    """
    
    def __init__(self, llm_client=None):
        """
        初始化上下文增强器
        
        Args:
            llm_client: LLM客户端（用于生成改写）
        """
        self.llm_client = llm_client
    
    def enrich(
        self,
        text: str,
        short_term_memory: Optional[List] = None,
        long_term_memory: Optional[str] = None,
        user_profile: Optional[Dict] = None,
        metadata: Optional[Dict] = None
    ) -> RewrittenOutput:
        """
        执行上下文增强
        
        Args:
            text: 基础文本（已经过纠错和术语标准化）
            short_term_memory: 短期记忆
            long_term_memory: 长期记忆摘要
            user_profile: 用户画像
            metadata: 其他元数据
            
        Returns:
            改写输出
        """
        if self.llm_client:
            # 使用LLM进行深度改写
            return self._llm_rewrite(
                text,
                short_term_memory,
                long_term_memory,
                user_profile,
                metadata
            )
        else:
            # 使用规则进行简单改写
            return self._rule_based_rewrite(
                text,
                short_term_memory,
                long_term_memory,
                user_profile,
                metadata
            )
    
    def _llm_rewrite(
        self,
        text: str,
        short_term_memory: Optional[List],
        long_term_memory: Optional[str],
        user_profile: Optional[Dict],
        metadata: Optional[Dict]
    ) -> RewrittenOutput:
        """
        使用LLM进行改写
        
        构建完整提示词，调用LLM生成改写结果
        """
        # 构建提示词
        prompt = self._build_prompt(
            text,
            short_term_memory,
            long_term_memory,
            user_profile,
            metadata
        )
        
        # 调用LLM
        try:

            response = self.llm_client.generate(prompt)

            # 解析JSON响应
            result_json = json.loads(response)

            return RewrittenOutput(
                final_query=result_json.get('final_query', text),
                context_enhanced=result_json.get('context_enhanced', ''),
                modification_trace=result_json.get('modification_trace', []),
                entities=result_json.get('entities', {}),
                confidence=result_json.get('confidence', 0.9)
            )
        except Exception as e:
            print(f"LLM改写失败: {e}")
            # 降级到规则改写
            return self._rule_based_rewrite(
                text, short_term_memory, long_term_memory, user_profile, metadata
            )

    def _rule_based_rewrite(
        self,
        text: str,
        short_term_memory: Optional[List],
        long_term_memory: Optional[str],
        user_profile: Optional[Dict],
        metadata: Optional[Dict]
    ) -> RewrittenOutput:
        """
        基于规则的简单改写

        不使用LLM，通过规则和模板进行改写
        """
        final_query = text
        context_parts = []
        modification_trace = []
        entities = {}

        # 用户画像：只抽实体供下游使用，不再拼进 final_query
        # （分类器 prompt 已不需要 risk_level / 上下文片段，{history} 自带多轮上下文）








        if user_profile:
            risk_level = user_profile.get('risk_tolerance', 'UNKNOWN')
            entities['risk_level'] = risk_level

            holdings = user_profile.get('holding_status', {})
            if holdings:
                entities['holdings'] = list(holdings.keys())















        # 组合最终查询
        if context_parts:
            context_summary = "; ".join(context_parts)
            final_query = f"{text}（{context_summary}）"

            modification_trace.append({
                "step": "CONTEXT",
                "added": context_summary
            })

        return RewrittenOutput(
            final_query=final_query,
            context_enhanced="; ".join(context_parts),
            modification_trace=modification_trace,
            entities=entities
        )

    def _build_prompt(
        self,
        text: str,
        short_term_memory: Optional[List],
        long_term_memory: Optional[str],
        user_profile: Optional[Dict],
        metadata: Optional[Dict]
    ) -> str:
        """
        构建LLM提示词

        生成结构化的提示词，包含所有上下文信息
        """
        # 基础提示词模板
        prompt = """你是一名持牌证券投资顾问，请将以下内容改写为合规、精准、无歧义的指令，要求：
1. 必须包含：股票代码（非简称）、用户风险等级、持仓状态、历史行为
2. 显式标注修改来源：[纠错]、[术语]、[上下文]
3. 输出 JSON 格式：
{
  "final_query": "改写后完整句子",
  "context_enhanced": "关键事实摘要",
  "modification_trace": [
    {"step": "CORRECTION", "from": "原文", "to": "改后"},
    {"step": "TERMINOLOGY", "from": "用户术语", "to": "标准术语"},
    {"step": "CONTEXT", "added": "补充的上下文"}
  ],
  "entities": {"stock": "股票代码", "risk_level": "风险等级"},
  "confidence": 0.95
}

"""

        # 添加原始文本
        prompt += f"\n原始文本：「{text}」\n"

        # 添加短期记忆
        # Why: 续对话场景（如上轮列出地址列表 / 候选项 / 表格，本轮回复"5"或"1016"）
        # 必须把上一轮助手消息完整保留，否则改写阶段会丢失列表条目，导致 LLM 把 "5" 误改成只剩 1 个候选。
        # 之前 [-3:] / [:100] 把表格切到第一行，正是 bug 的现场。
        if short_term_memory:
            mem_texts = []
            recent = list(short_term_memory)[-6:]
            for idx, msg in enumerate(recent):
                if not hasattr(msg, 'content'):
                    continue
                content = msg.content
                if isinstance(content, list):
                    try:
                        content = json.dumps(content, ensure_ascii=False)
                    except Exception:
                        content = str(content)
                content = str(content)
                # 最后一条助手消息保留更长，承载列表/卡片；其余条目控制成本。
                limit = 2000 if idx == len(recent) - 1 else 400
                if len(content) > limit:
                    content = content[:limit] + "..."
                mem_texts.append(content)
            if mem_texts:
                prompt += f"短期记忆：{' | '.join(mem_texts)}\n"
        
        # 添加长期记忆
        if long_term_memory:
            prompt += f"长期记忆：{long_term_memory[:200]}\n"
        
        # 添加用户特征
        if user_profile:
            risk_level = user_profile.get('risk_tolerance', 'UNKNOWN')
            prompt += f"用户特征：risk_level={risk_level}"
            
            holdings = user_profile.get('holding_status', {})
            if holdings:
                prompt += f", holdings={list(holdings.keys())}"
            
            prompt += "\n"
        
        # 添加已应用的修改（从metadata）
        if metadata:
            if metadata.get('correction_logs'):
                corrections = metadata['correction_logs']
                prompt += f"已纠错：{len(corrections)}处\n"
            
            if metadata.get('term_mappings'):
                mappings = metadata['term_mappings']
                prompt += f"已标准化术语：{len(mappings)}个\n"
        
        prompt += "\n→ 请输出JSON格式的改写结果："
        
        return prompt
    
    def preprocess(self, msg_content: str, msg_metadata: Dict) -> Dict:
        """
        消息预处理接口
        
        Args:
            msg_content: 消息内容
            msg_metadata: 消息元数据
            
        Returns:
            更新后的元数据
        """
        # 获取已标准化的文本
        text = msg_metadata.get('normalized_text', msg_content)
        
        # 提取上下文信息
        short_term_memory = msg_metadata.get('short_term_memory', [])
        long_term_memory = msg_metadata.get('long_term_context', '')
        user_profile = msg_metadata.get('user_profile', {})
        
        # 执行上下文增强
        output = self.enrich(
            text,
            short_term_memory,
            long_term_memory,
            user_profile,
            msg_metadata
        )
        
        # 更新元数据
        msg_metadata['final_rewritten_query'] = output.final_query
        msg_metadata['context_summary'] = output.context_enhanced
        msg_metadata['modification_trace'] = output.modification_trace
        msg_metadata['extracted_entities'] = output.entities
        msg_metadata['rewrite_confidence'] = output.confidence
        
        return msg_metadata
    
    def format_trace(self, trace: List[Dict[str, str]]) -> str:
        """
        格式化修改追踪信息
        
        Args:
            trace: 修改追踪列表
            
        Returns:
            格式化的追踪文本
        """
        if not trace:
            return "无修改记录"
        
        lines = []
        for item in trace:
            step = item.get('step', 'UNKNOWN')
            if 'from' in item and 'to' in item:
                lines.append(f"[{step}] {item['from']} → {item['to']}")
            elif 'added' in item:
                lines.append(f"[{step}] 添加: {item['added']}")
        
        return "\n".join(lines)
