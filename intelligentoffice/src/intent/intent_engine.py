"""
意图执行引擎

封装意图模块的全部能力，包括：
1. 实体识别（NER）
2. 语义改写（Semantic Rewrite）
3. 术语标准化（Term Normalization）
4. 上下文增强（Context Enrichment）
5. 意图识别（Intent Classification）
6. 策略加载（Strategy Loading）

每个能力可通过配置独立开关控制。
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field

from src.app.config import settings
from src.intent.rewriter import RewriterPipeline, RewriteResult
from src.intent.intent_recognizer import IntentTreeBuilder, UserContext, IntentTree
from src.intent.intent_recognizer.classifier import IntentClassifier, ClassifiedIntentResult
from src.intent.strategy.skill_mapper import SkillMapper, get_skill_mapper
import time
from datetime import datetime


@dataclass
class IntentEngineResult:
    """意图引擎执行结果

    标准化输出，外层（chat_service / OneAgent）可直接通过以下字段接入：

    ·  intent_type       : 主意图类型字符串，如 "QUERY.STOCK_ANALYSIS.FUNDAMENTAL.VALUATION"
    ·  stock_entities    : NER 识别到的 stock 实体列表，每项 {code, name, market}
    ·  is_fallback       : True 表示使用了兜底意图 GENERAL_ADVICE
    ·  skill_names       : 路径规划阶段匹配到的技能名称列表
    ·  rewritten_text    : 改写后的用户问题（直接传给 Agent）
    """

    # 原始输入
    original_text: str

    # 改写结果
    rewrite_result: Optional[RewriteResult] = None
    rewritten_text: Optional[str] = None

    # 意图识别结果
    classified_result: Optional[ClassifiedIntentResult] = None
    intent_tree: Optional[IntentTree] = None
    active_node: Optional[Any] = None

    # ── 便捷字段（外层直接使用）──
    intent_type: str = "GENERAL_ADVICE"       # 主意图类型
    stock_entities: List[Dict[str, Any]] = field(default_factory=list)  # 识别到的股票
    is_fallback: bool = True                   # 是否兜底意图
    skill_names: List[str] = field(default_factory=list)  # 规划的技能名称

    # 策略执行结果（统一格式：{skill, skills, intent_type, intent_name}，由 SkillMapper 产出）
    strategy_result: Optional[Any] = None

    # 元信息
    stages_executed: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典（供日志/前端展示）"""
        return {
            "original_text": self.original_text,
            "rewritten_text": self.rewritten_text,
            # ── 意图 ──
            "intent_type": self.intent_type,
            "is_fallback": self.is_fallback,
            "active_node_type": self.active_node.type if self.active_node else None,
            "intent_nodes": [
                {"type": n.type, "confidence": n.confidence, "slots": n.slots}
                for n in (self.classified_result.nodes if self.classified_result else [])
            ],
            # ── 实体 ──
            "stock_entities": self.stock_entities,
            "entities": self.rewrite_result.entities if self.rewrite_result else {},
            # ── 策略/技能 ──
            "strategy_name": self.strategy_result.get("skill") if isinstance(self.strategy_result, dict) else None,
            "skill_names": self.skill_names,
            "strategy_result": str(self.strategy_result) if self.strategy_result else None,
            # ── 元信息 ──
            "stages_executed": self.stages_executed,
            "errors": self.errors,
        }


class IntentEngine:
    """
    意图执行引擎

    统一封装意图模块的全部能力，提供简洁的调用接口。
    各能力可通过全局配置开关控制。
    """

    def __init__(
        self,
        llm_client: Optional[Any] = None,
        intent_definitions_path: Optional[str] = None,
    ):
        """
        初始化意图引擎

        Args:
            llm_client: LLM 客户端（用于上下文增强等）
            intent_definitions_path: 意图定义 JSON 文件路径
        """
        self.llm_client = llm_client

        # 初始化改写管道（内部会根据配置决定启用哪些组件）
        self.rewriter = RewriterPipeline(
            enable_ner=True,
            enable_correction=True,
            enable_normalization=True,
            enable_enrichment=True,
            llm_client=llm_client,
        )

        # 初始化意图识别器（传入 llm_client 启用 LLM 分类）
        self.intent_classifier = IntentClassifier(
            llm_client=llm_client,
            intent_definitions_path=intent_definitions_path,
        )
        self.intent_builder = IntentTreeBuilder()

        # 初始化 SkillMapper（基于 intent_skill_mapping.json）
        self.skill_mapper = get_skill_mapper()

    def process(
        self,
        text: str,
        user_id: str,
        session_id: str,
        user_context: Optional[UserContext] = None,
        short_term_memory: Optional[List] = None,
        long_term_memory: Optional[str] = None,
        user_profile: Optional[Dict] = None,
        prev_intent_tree: Optional[IntentTree] = None,
    ) -> IntentEngineResult:
        """
        执行完整的意图处理流程

        Args:
            text: 用户输入文本
            user_id: 用户 ID
            session_id: 会话 ID
            user_context: 用户上下文（可选，不传则自动构建）
            short_term_memory: 短期记忆
            long_term_memory: 长期记忆
            user_profile: 用户画像
            prev_intent_tree: 上一轮意图树（用于多轮对话）

        Returns:
            意图引擎执行结果
        """
        result = IntentEngineResult(original_text=text)

        # ===== Stage 1: 问题改写 =====
        # print("rewrite_start_time: >>>>>", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        rewrite_start_time = time.perf_counter()
        rewritten_text = text
        if self._any_rewrite_enabled():
            try:
                rewrite_result = self.rewriter.rewrite(
                    text=text,
                    user_id=user_id,
                    session_id=session_id,
                    short_term_memory=short_term_memory,
                    long_term_memory=long_term_memory,
                    user_profile=user_profile,
                )
                result.rewrite_result = rewrite_result
                rewritten_text = rewrite_result.final_text
                result.stages_executed.append("REWRITE")
            except Exception as e:
                result.errors.append(f"改写失败: {e}")

        result.rewritten_text = rewritten_text

        rewrite_end_time = time.perf_counter()
        rewrite_time_cost = rewrite_end_time - rewrite_start_time
        # print("rewrite_end_time: >>>>>", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        print(f'问题改写耗时》》》》{rewrite_time_cost:.4f}')

        # ===== Stage 2: 构建用户上下文 =====
        # print("history_start_time: >>>>>", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        history_start_time = time.perf_counter()
        if user_context is None:
            user_context = UserContext(
                user_id=user_id,
                risk_level=user_profile.get("risk_tolerance") if user_profile else None,
                session_id=session_id,
            )
        history_end_time = time.perf_counter()
        history_time_cost = history_end_time - history_start_time
        # print("history_end_time: >>>>>", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        print(f'历史上下文处理耗时》》》》{history_time_cost:.4f}')

        # ===== Stage 3: 意图识别 =====
        # print("intent_classify_start_time: >>>>>", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        intent_classify_start_time = time.perf_counter()
        if settings.ENABLE_INTENT_CLASSIFICATION:
            try:
                # 将 NER 识别到的实体传入分类器，提升分类精度
                # short_term_memory 用于多轮上下文（例如：上轮返回地址列表，本轮"1016"应识别为续对话）
                # print("intent_classify_time_01:ner： ", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                ner_entities = result.rewrite_result.entities if result.rewrite_result else {}
                # print("intent_classify_time_02:实例化intent_classifier： ", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                classified = self.intent_classifier.classify(
                    rewritten_text,
                    user_context,
                    entities=ner_entities,
                    short_term_memory=short_term_memory,
                )
                result.classified_result = classified
                result.stages_executed.append("INTENT_CLASSIFICATION")

                # 构建意图树
                # print("intent_classify_time_03:构建意图树： ", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                intent_tree = self.intent_builder.build(
                    nodes=classified.nodes,
                    switch_signal=classified.switch_signal,
                    user_ctx=user_context,
                    prev_tree=prev_intent_tree,
                )
                result.intent_tree = intent_tree
                result.active_node = intent_tree.get_active_leaf()
                result.stages_executed.append("INTENT_TREE_BUILD")

                # ── 填充便捷字段 ──
                # print("intent_classify_time_04:填充便捷字段： ", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                result.intent_type = classified.primary_intent_type
                result.is_fallback = classified.is_fallback
                # stock 实体列表
                # print("intent_classify_time_05:stock实体列表： ", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                result.stock_entities = ner_entities.get("stock", [])
            except Exception as e:
                result.errors.append(f"意图识别失败: {e}")
            intent_classify_end_time = time.perf_counter()
            intent_classify_time_cost = intent_classify_end_time - intent_classify_start_time
            # print("intent_classify_end_time: >>>>>", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            print(f'意图识别耗时》》》》{intent_classify_time_cost:.4f}')

        # ===== Stage 4: Skill 映射 =====
        # 根据意图类型直接从 intent_skill_mapping.json 查找 Skill 列表。
        # SKILL.md 内容由 AgentScope 通过 toolkit.get_agent_skill_prompt() 自动注入，
        # 此处只决定加载哪些 skill，不生成任何 prompt。
        # 如果意图识别被禁用，则加载所有 Skill
        if settings.ENABLE_STRATEGY_EXECUTION:
            # print("strategy_start_time: ", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            strategy_start_time = time.perf_counter()
            try:
                # 提取股票实体
                stock_code = ""
                stock_name = ""
                stocks = result.stock_entities or []
                # print("strategy_time_01:进入try： ", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                if stocks:
                    first = stocks[0] if isinstance(stocks[0], dict) else {}
                    stock_code = first.get("code", first.get("name", ""))
                    stock_name = first.get("name", "")

                import logging as _log

                # 判断意图识别是否启用
                # print("strategy_time_02:判断意图识别是否启用： ", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                if settings.ENABLE_INTENT_CLASSIFICATION and result.intent_type != "GENERAL_ADVICE":
                    # 意图识别开启：根据意图类型映射 Skill
                    _log.getLogger(__name__).info(
                        f"[IntentEngine] Stage4 Skill映射: intent_type={result.intent_type}, "
                        f"stock={stock_name}({stock_code})"
                    )

                    skill_result = self.skill_mapper.map(
                        intent_type=result.intent_type,
                        stock_code="",
                        stock_name="",
                        stocks=[],
                    )
                    # print("strategy_time_03:启用后map结束： ", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                    if skill_result:
                        result.strategy_result = skill_result
                        result.skill_names = skill_result.get("skills", [])
                        result.stages_executed.append("SKILL_MAPPING")
                        _log.getLogger(__name__).info(
                            f"[IntentEngine] Skill映射成功: skill={skill_result.get('skill')}, "
                            f"mapped_intent={skill_result.get('intent_type')}"
                        )
                    else:
                        _log.getLogger(__name__).warning(
                            f"[IntentEngine] Skill映射失败: 无匹配项 intent_type={result.intent_type}"
                        )
                else:
                    # 意图识别关闭：加载所有 Skill
                    # print("strategy_time_04:意图识别关闭：加载所有 Skill： ", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                    _log.getLogger(__name__).info(
                        f"[IntentEngine] Stage4 意图识别已禁用，加载所有 Skills, "
                        f"stock={stock_name}({stock_code})"
                    )

                    skill_result = self.skill_mapper.map_all_skills(
                        stock_code=stock_code,
                        stock_name=stock_name,
                        stocks=stocks,
                    )
                    result.strategy_result = skill_result
                    result.skill_names = skill_result.get("skills", [])
                    result.stages_executed.append("ALL_SKILLS_MAPPING")
                    _log.getLogger(__name__).info(
                        f"[IntentEngine] 已加载所有 Skills: count={len(result.skill_names)}"
                    )
                    # print("strategy_time_04:意图识别关闭：完成加载所有 Skill： ",
                    #       datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

            except Exception as e:
                result.errors.append(f"Skill 映射失败: {e}")

            strategy_end_time = time.perf_counter()
            time_cost = strategy_end_time - strategy_start_time
            current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            # print("strategy_end_time: ", current_time)
            print(f'skill映射耗时》》》》{time_cost:.4f}')
        return result

    def _any_rewrite_enabled(self) -> bool:
        """检查是否有任何改写能力启用"""
        return (
            settings.ENABLE_ENTITY_RECOGNITION
            or settings.ENABLE_SEMANTIC_REWRITE
            or settings.ENABLE_TERM_NORMALIZATION
            or settings.ENABLE_CONTEXT_ENRICHMENT
        )

    # ===== 单独调用各能力的便捷方法 =====

    def rewrite_only(
        self,
        text: str,
        user_id: str,
        session_id: str,
        short_term_memory: Optional[List] = None,
        long_term_memory: Optional[str] = None,
        user_profile: Optional[Dict] = None,
    ) -> RewriteResult:
        """只执行问题改写"""
        return self.rewriter.rewrite(
            text=text,
            user_id=user_id,
            session_id=session_id,
            short_term_memory=short_term_memory,
            long_term_memory=long_term_memory,
            user_profile=user_profile,
        )

    def classify_only(
        self,
        text: str,
        user_context: UserContext,
    ) -> ClassifiedIntentResult:
        """只执行意图分类"""
        return self.intent_classifier.classify(text, user_context)

    def build_intent_tree(
        self,
        classified: ClassifiedIntentResult,
        user_context: UserContext,
        prev_tree: Optional[IntentTree] = None,
    ) -> IntentTree:
        """只构建意图树"""
        return self.intent_builder.build(
            nodes=classified.nodes,
            switch_signal=classified.switch_signal,
            user_ctx=user_context,
            prev_tree=prev_tree,
        )


# 全局单例
_intent_engine: Optional[IntentEngine] = None


def get_intent_engine(
    llm_client: Optional[Any] = None,
    intent_definitions_path: Optional[str] = None,
) -> IntentEngine:
    """获取意图引擎单例

    Args:
        llm_client: LLM 客户端
        intent_definitions_path: 意图定义 JSON 文件路径
    """
    global _intent_engine
    print("I AM Initing IntentEngine")
    if _intent_engine is None:
        _intent_engine = IntentEngine(
            llm_client=llm_client,
            intent_definitions_path=intent_definitions_path,
        )
    return _intent_engine
