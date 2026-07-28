"""
向量数据库检索工具

用于知识问答场景下的向量数据库查询，返回检索结果列表。
"""
import os
import sys
import json
from typing import Dict, Any, List, Tuple, Callable

from agentscope.tool import ToolResponse
from agentscope.message import TextBlock

from src.rag_module.four_way_retrieve import rag_embedding_d_trs, rag_employee_search_trs, rag_employee_keyword_search_trs, bge_rerank_esf, bge_rerank, get_corpus
from src.rag_module.faq_tool import rag_embedding_qa_raw_trs, rag_text_matching_raw_trs
from src.app.config import settings
from src.common.utils import timing
from loguru import logger


class KnowledgeBaseSearchTool:
    """向量数据库检索工具 - 知识问答场景使用
    
    用于从向量数据库中检索与用户问题相关的知识条目。
    
    入参:
        query: 改写后的问题文本
        top_k: 需要查询多少条（初筛数量）
        rerank_k: 精排后需要多少条
        
    出参:
        List: 检索结果列表，每个元素包含 text、score、source 等字段
    """
    
    name = "knowledge_base_search"
    description = "从向量知识库中检索与问题相关的知识条目。参数 query 是改写后的问题文本，top_k 是初筛数量，rerank_k 是精排后保留的数量。返回检索结果列表。"
    
    def __init__(self, backend_dir: str = None):
        """
        Args:
            backend_dir: 项目根目录，用于解析相对路径
        """
        self._backend_dir = backend_dir or self._detect_backend_dir()
    
    def _detect_backend_dir(self) -> str:
        """自动检测项目根目录"""
        current_dir = os.path.dirname(os.path.abspath(__file__))
        return os.path.dirname(os.path.dirname(os.path.dirname(current_dir)))
    
    @timing()
    def execute(self, query: str, intent: str = "", top_k: int = 20, rerank_k: int = 5, keyword: str = "") -> ToolResponse:
        """执行向量数据库检索

        Args:
            query: 改写后的问题文本
            top_k: 需要查询多少条（初筛数量），默认20
            rerank_k: 精排后需要多少条，默认5
            keyword: 关键字，用于以事找人场景下提高检索精度

        Returns:
            ToolResponse 包含检索结果列表或错误信息
        """
        if not query or not query.strip():
            return ToolResponse(
                content=[TextBlock(type="text", text="错误：查询文本不能为空")]
            )
        
        try:
            top_k = int(top_k) if top_k not in (None, "", "None") else 10
            rerank_k = int(rerank_k) if rerank_k not in (None, "", "None") else 5
        except (ValueError, TypeError):
            return ToolResponse(
                content=[TextBlock(type="text", text="错误：top_k 和 rerank_k 必须是整数")]
            )
        
        if top_k < 1 or top_k > 100:
            return ToolResponse(
                content=[TextBlock(type="text", text="错误：top_k 参数需要在 1-100 之间")]
            )
        
        if rerank_k < 1 or rerank_k > top_k:
            return ToolResponse(
                content=[TextBlock(type="text", text=f"错误：rerank_k 需要在 1-{top_k} 之间")]
            )
        
        try:
            logger.info(f"KnowledgeBaseSearchTool 调用入参: query: {query}, intent: {intent}, top_k: {top_k}, rerank_k: {rerank_k}, keyword: {keyword}")
            results, rec_questions, doc_references = self._real_vector_search(query, top_k, rerank_k, intent, keyword)

            if not results:
                return ToolResponse(
                    content=[TextBlock(type="text", text="未找到相关知识条目，请尝试其他问题")]
                )

            formatted_results = self._format_results_json(results, rec_questions, doc_references, query, intent, keyword, top_k, rerank_k)
            return ToolResponse(
                content=[TextBlock(type="text", text=formatted_results)]
            )
        except Exception as e:
            logger.error(f"知识库检索异常: {str(e)}")
            return ToolResponse(
                content=[TextBlock(type="text", text=f"检索错误: {str(e)}")]
            )
    
    @timing()
    def _real_vector_search(
        self, query: str, top_k: int, rerank_k: int, intent: str = "", keyword: str = ""
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
        """真实向量数据库检索

        调用 RAG 模块进行多路召回和精排，返回最终检索结果。
        支持以事找人意图，使用专门的检索表达式。

        Args:
            query: 查询文本
            top_k: 初筛数量
            rerank_k: 精排后数量
            intent: 意图识别结果，用于判断是否以事找人
            keyword: 关键字，用于以事找人场景下content字段过滤

        Returns:
            检索结果列表
        """
        user_id = "tool_call"
        log_prefix = "知识库检索: "
        
        is_employee_search = "BASE.EMPLOYEE_FIND" in intent if intent else False

        all_ret = {}
        
        faq_query = 'Q：' + query

        if is_employee_search:
            rewrite_query_rag_embedding_d = rag_employee_search_trs(user_id, keyword, '', top_k, log_prefix)
            rewrite_query_result_d_raw_text = rag_employee_keyword_search_trs(keyword, '', top_k, log_prefix)
            rewrite_query_result_qa_raw = {}
        else:
            rewrite_query_result_qa_raw = rag_embedding_qa_raw_trs(user_id, faq_query, '', 5, log_prefix)
            rewrite_query_rag_embedding_d = rag_embedding_d_trs(user_id, query, '', top_k, log_prefix)
            rewrite_query_result_d_raw_text = rag_text_matching_raw_trs(query, "D", '', top_k, log_prefix)

        all_ret.update(rewrite_query_result_d_raw_text or {})
        all_ret.update(rewrite_query_result_qa_raw or {})
        all_ret.update(rewrite_query_rag_embedding_d or {})
        
        if not all_ret:
            logger.warning(log_prefix + "多路召回结果为空")
            return [], [], []

        logger.info(log_prefix + f"多路召回知识条目数量: {len(all_ret)}")

        if is_employee_search:
            all_items = []
            doc_reference_list = []
            for content_no, score_content in all_ret.items():
                if isinstance(score_content, list) and len(score_content) == 2:
                    score, content_dict = score_content
                    all_items.append({
                        "text": content_dict.get("content", ""),
                        "source": content_dict.get("metadata", {}).get("name", "未知来源"),
                        "category": content_dict.get("metadata", {}).get("knowledge_type", "未分类"),
                        "score": float(score),
                        "content_dict": content_dict,
                    })

            all_items.sort(key=lambda x: x["score"], reverse=True)

            results = []
            for item in all_items:
                if float(item["score"]) >= 0.55:
                    results.append({
                        "text": item["text"],
                        "source": item["source"],
                        "category": item["category"],
                        "score": item["score"],
                    })
                    doc_reference_list.append({
                        "content": item["content_dict"].get("content", ""),
                        "metadata": item["content_dict"].get("metadata", {}),
                        "relevance": item["score"]
                    })

            doc_reference_json = merge_doc_reference(doc_reference_list)
            final_rec_questions = []
        else:
            result_rerank = []
            try:
                result_rerank = bge_rerank_esf(
                    user_id, query, all_ret, top_k, settings.RERANK_THRESHOLD,
                    settings.KLG_RERANK_ESF_CONSUMER_SYS_ID, settings.KLG_RERANK_ESF_SOURCE_SYS_ID,
                    settings.KLG_RERANK_ESF_API, log_prefix
                )
            except Exception as e:
                logger.error(log_prefix + f"bge_rerank_esf 函数失败: {e}")
                if settings.KLG_RERANK_URL:
                    try:
                        result_rerank = bge_rerank(
                            query, all_ret, top_k, settings.RERANK_THRESHOLD, settings.KLG_RERANK_URL, log_prefix
                        )
                    except Exception as e2:
                        logger.error(log_prefix + f"bge_rerank 函数失败: {e2}")
            doc_reference_list = get_corpus(result_rerank, settings.REFERENCE_LEN, 100)

            logger.info(log_prefix + '三阶段：实际参考corpus知识条目：' + f'{doc_reference_list}')
            logger.info(log_prefix + '三阶段：实际参考corpus知识条目数：' + str(len(doc_reference_list)))

            doc_reference_json = merge_doc_reference(doc_reference_list)

            final_rec_questions = process_rec_questions(rewrite_query_result_qa_raw, doc_reference_json)
            logger.info(log_prefix + '一阶段：推荐问题实际逻辑处理后返回' + f'{final_rec_questions}')

            results = []
            if result_rerank:
                for item in result_rerank:
                    if isinstance(item, tuple) and len(item) == 2:
                        content_no, score_content = item
                        if isinstance(score_content, list) and len(score_content) == 2:
                            score, content_dict = score_content
                            results.append({
                                "text": content_dict.get("content", ""),
                                "source": content_dict.get("metadata", {}).get("name", "未知来源"),
                                "category": content_dict.get("metadata", {}).get("knowledge_type", "未分类"),
                                "score": float(score) if isinstance(score, (int, float)) else 0.0,
                            })
        
        if not results:
            logger.warning(log_prefix + "精排后结果为空，返回空列表")
            return [], [], []
        
        return results, final_rec_questions, doc_reference_json
    
    def _format_results_json(
        self,
        results: List[Dict[str, Any]],
        rec_questions: List[Dict[str, Any]],
        doc_references: List[Dict[str, Any]],
        query: str = "",
        intent: str = "",
        keyword: str = "",
        top_k: int = 20,
        rerank_k: int = 5
    ) -> str:
        """格式化检索结果为 JSON 字符串

        Args:
            results: 检索结果列表
            rec_questions: 推荐问题列表
            doc_references: 文档参考列表（merge_doc_reference 输出）
            query: 查询文本（用于问题排查）
            intent: 意图识别结果（用于问题排查）
            keyword: 关键字（用于问题排查）
            top_k: 初筛数量（用于问题排查）
            rerank_k: 精排后数量（用于问题排查）

        Returns:
            JSON 格式的字符串
        """
        scores = [item['score'] for item in results]
        max_score = max(scores) if scores else 1.0
        normalizer = max_score if all(s > 1.0 for s in scores) else 1.0
        
        result_map = {}
        for item in results:
            doc_name = item.get('source', '')
            if doc_name not in result_map:
                result_map[doc_name] = {
                    "text": item.get('text', ''),
                    "score": item.get('score', 0.0),
                    "raw_score": round(item.get('score', 0.0), 4)
                }
        
        doc_reference_json = []
        relevance_values = []
        for ref in doc_references:
            doc_name = ref.get('docName', '')
            relevance = 0.001
            if doc_name in result_map:
                raw_score = result_map[doc_name].get('score', 0.0)
                relevance = raw_score / normalizer if normalizer > 0 else 0.001
            relevance_values.append(relevance)
            
            ref_entry = {
                "docId": ref.get('docId', ''),
                "docName": ref.get('docName', ''),
                "corpus": ref.get('corpus', ''),
                "type": ref.get('type', ''),
                "department": ref.get('department', ''),
                "content": ref.get('content', ''),
                "relevance": round(relevance, 4),
                "sharing_scope": ref.get('sharing_scope', ''),
                "knowledge_column": ref.get('knowledge_column', ''),
                "knowledge_type": ref.get('knowledge_type', ''),
                "knowledge_field": ref.get('knowledge_field', ''),
                "scene": ref.get('scene', ''),
                "source_system": ref.get('source_system', ''),
                "faq_associated_info": ref.get('faq_associated_info', ''),
                "knowledge_column_1st_lev": ref.get('knowledge_column_1st_lev', ''),
                "knowledge_column_2nd_lev": ref.get('knowledge_column_2nd_lev', ''),
                "knowledge_column_3rd_lev": ref.get('knowledge_column_3rd_lev', ''),
                "knowledge_column_4th_lev": ref.get('knowledge_column_4th_lev', ''),
                "knowledge_1st_lev": ref.get('knowledge_1st_lev', ''),
                "knowledge_2nd_lev": ref.get('knowledge_2nd_lev', ''),
                "knowledge_3rd_lev": ref.get('knowledge_3rd_lev', ''),
                "knowledge_4th_lev": ref.get('knowledge_4th_lev', ''),
                "multimodal_info_path": ref.get('multimodal_info_path', ''),
                "file_info_path": ref.get('file_info_path', '')
            }
            doc_reference_json.append(ref_entry)
        
        max_relevance = max(relevance_values) if relevance_values else 1.0
        if max_relevance > 1.0:
            for i, entry in enumerate(doc_reference_json):
                entry["relevance"] = round(entry["relevance"] / max_relevance, 4)
        
        rec_questions_formatted = [
            {
                "content": q.get('content', ''),
                "relevance": round(q.get('relevance', 0.0), 4)
            }
            for q in rec_questions
        ]
        
        rec_max = max((q.get('relevance', 0.0) for q in rec_questions), default=1.0)
        if rec_max > 1.0:
            rec_coef = 1.0 / rec_max
            for entry in rec_questions_formatted:
                entry["relevance"] = round(entry["relevance"] * rec_coef, 4)
        
        response_data = {
            "code": 200,
            "message": "success",
            "data": {
                "doc_reference_json": doc_reference_json,
                "rec_questions": rec_questions_formatted,
                "query_conditions": {
                    "query": query,
                    "intent": intent,
                    "keyword": keyword,
                    "top_k": top_k,
                    "rerank_k": rerank_k
                }
            }
        }
        
        return json.dumps(response_data, ensure_ascii=False)
    
    def get_schema(self) -> Dict[str, Any]:
        """获取工具 schema
        
        Returns:
            工具参数 schema 定义
        """
        return {
            "name": self.name,
            "description": self.description,
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "改写后的问题文本，用于在向量数据库中检索相关内容"
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "初筛时需要查询多少条结果，默认10，建议范围 5-50",
                        "default": 10
                    },
                    "rerank_k": {
                        "type": "integer",
                        "description": "精排（重排序）后需要保留多少条结果，默认10，建议范围 5-10",
                        "default": 10
                    },
                    "keyword": {
                        "type": "string",
                        "description": "关键字，用于以事找人场景下提高检索精度，如查询'OA负责人'时传入'OA'"
                    }
                },
                "required": ["query"]
            }
        }


def register_knowledge_base_tools(toolkit, backend_dir: str = None) -> None:
    """
    注册知识库检索工具到 Toolkit
    
    Args:
        toolkit: AgentScope Toolkit 实例
        backend_dir: 项目根目录（可选）
    """
    search_tool = KnowledgeBaseSearchTool(backend_dir=backend_dir)
    
    toolkit.register_tool_function(
        tool_func=search_tool.execute,
        func_name=search_tool.name,
        func_description=search_tool.description,
    )
    print(f"   🔍 注册知识库检索工具: {search_tool.name} ✓")



def merge_doc_reference(doc_reference_list):
    in_doc_map = {}
    img_map = {}
    doc_list = []

    for t in doc_reference_list:
        if not isinstance(t, dict):
            continue

        meta = t.get('metadata', {})
        if not meta:
            continue
        type_str = str(meta.get('type', 'D')).upper()
        doc_id = str(meta.get('doc_id', ''))
        doc_name = str(meta.get('name', ''))
        department = str(meta.get('department', ''))
        content = t.get('content', '')
        relevance = t.get('relevance', 0.001)

        if type_str == "D" or type_str == "QA":
            corpus = str(meta.get('corpus', '')).replace("|", "\n").replace("_x000D_", "\r")
            if doc_name not in in_doc_map:
                doc = {
                    "docId": doc_id,
                    "docName": doc_name,
                    "corpus": corpus,
                    "type": "D",
                    "department": department,
                    "content": content,
                    "relevance": relevance,
                    "sharing_scope": meta.get('sharing_scope', ''),
                    "knowledge_column": meta.get('knowledge_column', ''),
                    "knowledge_type": meta.get('knowledge_type', ''),
                    "knowledge_field": meta.get('knowledge_field', ''),
                    "scene": meta.get('scene', ''),
                    "source_system": meta.get('source_system', ''),
                    "faq_associated_info": meta.get('faq_associated_info', ''),
                    "knowledge_column_1st_lev": meta.get('knowledge_column_1st_lev', ''),
                    "knowledge_column_2nd_lev": meta.get('knowledge_column_2nd_lev', ''),
                    "knowledge_column_3rd_lev": meta.get('knowledge_column_3rd_lev', ''),
                    "knowledge_column_4th_lev": meta.get('knowledge_column_4th_lev', ''),
                    "knowledge_1st_lev": meta.get('knowledge_1st_lev', ''),
                    "knowledge_2nd_lev": meta.get('knowledge_2nd_lev', ''),
                    "knowledge_3rd_lev": meta.get('knowledge_3rd_lev', ''),
                    "knowledge_4th_lev": meta.get('knowledge_4th_lev', ''),
                    "multimodal_info_path": meta.get('multimodal_info_path', ''),
                    "file_info_path": meta.get('file_info_path', '')
                }
                in_doc_map[doc_name] = doc
                # doc_list.append(doc)
            else:
                doc = in_doc_map[doc_name]
                doc["corpus"] = f'{doc.get("corpus", "")}\n\n{corpus}'
        elif type_str == "G":
            corpus = str(meta.get('corpus', ''))
            if doc_name not in img_map:
                doc = {
                    "docId": doc_id,
                    "docName": doc_name,
                    "corpus": corpus,
                    "type": type_str,
                    "department": department,
                    "content": content,
                    "sharing_scope": meta.get('sharing_scope', ''),
                    "knowledge_column": meta.get('knowledge_column', ''),
                    "knowledge_type": meta.get('knowledge_type', ''),
                    "knowledge_field": meta.get('knowledge_field', ''),
                    "scene": meta.get('scene', ''),
                    "source_system": meta.get('source_system', ''),
                    "faq_associated_info": meta.get('faq_associated_info', ''),
                    "knowledge_column_1st_lev": meta.get('knowledge_column_1st_lev', ''),
                    "knowledge_column_2nd_lev": meta.get('knowledge_column_2nd_lev', ''),
                    "knowledge_column_3rd_lev": meta.get('knowledge_column_3rd_lev', ''),
                    "knowledge_column_4th_lev": meta.get('knowledge_column_4th_lev', ''),
                    "knowledge_1st_lev": meta.get('knowledge_1st_lev', ''),
                    "knowledge_2nd_lev": meta.get('knowledge_2nd_lev', ''),
                    "knowledge_3rd_lev": meta.get('knowledge_3rd_lev', ''),
                    "knowledge_4th_lev": meta.get('knowledge_4th_lev', ''),
                    "multimodal_info_path": meta.get('multimodal_info_path', ''),
                    "file_info_path": meta.get('file_info_path', '')
                }
                img_map[doc_name] = doc
        else:
            corpus = str(meta.get('corpus', ''))
            doc = {
                "docId": doc_id,
                "docName": doc_name,
                "corpus": corpus,
                "type": type_str,
                "department": department,
                "content": content,
                "sharing_scope": meta.get('sharing_scope', ''),
                "knowledge_column": meta.get('knowledge_column', ''),
                "knowledge_type": meta.get('knowledge_type', ''),
                "knowledge_field": meta.get('knowledge_field', ''),
                "scene": meta.get('scene', ''),
                "source_system": meta.get('source_system', ''),
                "faq_associated_info": meta.get('faq_associated_info', ''),
                "knowledge_column_1st_lev": meta.get('knowledge_column_1st_lev', ''),
                "knowledge_column_2nd_lev": meta.get('knowledge_column_2nd_lev', ''),
                "knowledge_column_3rd_lev": meta.get('knowledge_column_3rd_lev', ''),
                "knowledge_column_4th_lev": meta.get('knowledge_column_4th_lev', ''),
                "knowledge_1st_lev": meta.get('knowledge_1st_lev', ''),
                "knowledge_2nd_lev": meta.get('knowledge_2nd_lev', ''),
                "knowledge_3rd_lev": meta.get('knowledge_3rd_lev', ''),
                "knowledge_4th_lev": meta.get('knowledge_4th_lev', ''),
                "multimodal_info_path": meta.get('multimodal_info_path', ''),
                "file_info_path": meta.get('file_info_path', '')
            }
            doc_list.append(doc)

    final_result = list(in_doc_map.values()) + list(img_map.values()) + doc_list

    return final_result

def process_rec_questions(data, reference_json):
    '''
    获取推荐的问题 （过滤掉与query完全一样以及完全不一样的问题）
    :param data: 改写后的query召回的FQA
    :param reference_json: 精排结果
    :return: 推荐问题列表
    '''
    # 定义relevance的最小值和最大值
    MIN_RELEVANCE = 0.4
    MAX_RELEVANCE = 0.8

    # 初始化一个空列表，用于存储符合条件的对象
    items = []

    # 获取reference_json中第一个元素的type和content
    if reference_json and isinstance(reference_json, list) and len(reference_json) > 0:
        ref_item = reference_json[0]
        ref_type = ref_item.get('metadata', {}).get('type')
        ref_content = ref_item.get('content') if ref_type == 'QA' else None
    else:
        ref_content = None

    # 遍历data字典的键值对
    for key, value in data.items():
        # 确保value是一个列表
        if isinstance(value, list):
            # 遍历列表中的每个对象
            for obj in value:
                # 确保obj是一个字典
                if isinstance(obj, dict):
                    # 获取relevance值
                    relevance = obj.get('relevance')
                    # 获取content值
                    content = obj.get('content')
                    # 过滤掉不在MIN_RELEVANCE到MAX_RELEVANCE范围内的relevance
                    # 以及过滤掉与ref_content相同的content
                    if MIN_RELEVANCE <= relevance <= MAX_RELEVANCE and content != ref_content:
                        # 将符合条件的对象添加到items列表中
                        items.append({
                            'content': content,
                            'relevance': relevance
                        })

    # 按照relevance进行降序排序
    items.sort(key=lambda x: x['relevance'],reverse=True)

    # 初始化一个空字典，用于记录已经出现过的content及其对应的最大relevance
    seen = {}
    # 初始化一个空列表，用于存储去重后的对象
    unique_items = []

    # 遍历排序后的items列表
    for item in items:
        content = item['content']
        relevance = item['relevance']

        # 如果content没有在seen字典中出现过
        if content not in seen:
            # 将content和relevance添加到seen字典中
            seen[content] = relevance
            # 将对象添加到unique_items列表中
            unique_items.append(item)
        else:
            # 如果当前对象的relevance大于seen字典中记录的relevance
            if relevance > seen[content]:
                # 更新unique_items列表中的对象
                for i in range(len(unique_items)):
                    if unique_items[i]['content'] == content:
                        unique_items[i] = item
                        break
                # 更新seen字典中的relevance
                seen[content] = relevance

    # 最多返回两个对象
    return unique_items[:2]