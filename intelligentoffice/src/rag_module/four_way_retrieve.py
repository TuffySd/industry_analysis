#!/usr/bin/python
# -*- coding:utf-8
import sys
import numpy as np
import os
from typing import Any, Dict, List

import base64
import json
import re

import requests
from loguru import logger
from src.app.config import settings
import datetime
import random
from xml.sax.saxutils import escape
from src.rag_module.trs_select import execute_select_vector, execute_select_text, query_embedding, build_esf_request, parse_esf_response


def rag_embedding_d_trs(user_id, query, emb_filter_expr, k, log_prefix):
    '''
    query 文档检索： query向量化--trs向量检索
    :param query:  输入的问题
    :emb_filter_expr: 额外过滤条件
    :param k: 返回前K 条
    :param log_prefix:
    :return:
    '''
    base_expr = "(type : \"D\"  OR type: \"G\") AND status: 1 AND NOT knowledge_2nd_lev='以事找人' AND NOT source_system: \"客服知识库\" " + emb_filter_expr
    try:
        # 第一步 query向量化
        embeddings_str = query_embedding(query, user_id, log_prefix)
        if embeddings_str and len(embeddings_str) > 0:
            # 第二步 trs向量库检索
            ret_val = execute_select_vector(base_expr, embeddings_str, k, log_prefix)
            logger.info(log_prefix + "d-知识段落检索结果：" + str(ret_val))
            return ret_val

    except Exception as e:
        logger.error(log_prefix + f'd-知识段落向量化检索失败:{e}')


def rag_employee_search_trs(user_id, query, emb_filter_expr, k, log_prefix):
    '''
    以事找人检索： query向量化--trs向量检索
    :param query: 输入的问题
    :param emb_filter_expr: 额外过滤条件
    :param k: 返回前K 条
    :param log_prefix: 日志前缀
    :return:
    '''
    base_expr = "knowledge_2nd_lev: \"以事找人\" AND status: 1 " + emb_filter_expr
    try:
        embeddings_str = query_embedding(query, user_id, log_prefix)
        if embeddings_str and len(embeddings_str) > 0:
            ret_val = execute_select_vector(base_expr, embeddings_str, k, log_prefix)
            logger.info(log_prefix + "以事找人检索结果：" + str(ret_val))
            return ret_val

    except Exception as e:
        logger.error(log_prefix + f'以事找人向量化检索失败:{e}')


def rag_employee_keyword_search_trs(keyword, emb_filter_expr, k, log_prefix):
    '''
    以事找人关键字检索： 使用关键字进行全文检索
    :param keyword: 关键字，用于content字段的全文检索
    :param emb_filter_expr: 额外过滤条件
    :param k: 返回前K 条
    :param log_prefix: 日志前缀
    :return:
    '''
    base_expr = "knowledge_2nd_lev: \"以事找人\" AND status: 1 AND content: " + keyword + emb_filter_expr
    try:
        ret_val = execute_select_text(base_expr, keyword, k, log_prefix)
        logger.info(log_prefix + "以事找人关键字检索结果：" + str(ret_val))
        return ret_val if ret_val else {}
    except Exception as e:
        logger.error(log_prefix + f'以事找人关键字检索失败:{e}')
        return {}


# def rag_embedding_d_esf(user_id, query, emb_filter_expr, k, url, headers, label, scene, knowledge_base,
#                         log_prefix):
#     base_expr = "metadata['is_valid'] == 1 and metadata['type'] == 'd'"
#     add_cond = base_expr + ' and ' + emb_filter_expr
#     filt = add_cond if emb_filter_expr else base_expr
#
#     body = {
#         "scene": scene,
#         "question": query,
#         "filter": filt,
#         "metric_type": "L2",
#         "knowledge_base": knowledge_base,
#         "channel": "web",
#         "n": k,
#         "return_content_vector": 0
#     }
#     request_body_json = json.dumps(body)
#
#     # esf 逻辑
#     # 注：输入xml先用escape()转换特殊字符
#     pairs = escape(request_body_json)
#     # 接口传输必备参数
#     current_date = datetime.date.today().strftime('%Y%m%d')
#     current_time = datetime.datetime.now().time().strftime('%H%M%S')
#     send_global_seq_no = current_date + datetime.datetime.now().strftime('%H%M%S%f') + str(random.randint(10, 99))
#     consumer_sys_id = knowledge_esf_consumer_sys_id
#     source_sys_id = knowledge_esf_source_sys_id
#     esf_api = knowledge_esf_api
#     url_knowledge = knowledge_esf_url_knowledge
#     # 接口入参拼接
#     params = API_PARAM_KNOWLEDGE.format(esf_api=esf_api,
#                                         current_date=current_date,
#                                         current_time=current_time,
#                                         consumer_sys_id=consumer_sys_id,
#                                         source_sys_id=source_sys_id,
#                                         send_global_seq_no=send_global_seq_no,
#                                         params_data=pairs
#                                         )
#     data_params = {
#         "empId": user_id,
#         "question": "",
#         "requestId": f'{consumer_sys_id}{send_global_seq_no}',
#         "sessionId": "",
#         "sjjcCurrentEmployeeNo": "",
#         "sysType": "COMBINE-ANSWER",
#         "objectMap": {
#             "globalSeqNo": f'{consumer_sys_id}{send_global_seq_no}',
#             "requestXml": params,
#             "serviceAction": "AIIfcCptyGtwStmSvc",
#             "serviceAdr": 'S120021484',
#             "tranDate": current_date,
#             "tranTime": current_time
#         },
#     }
#     headers = {'Content-Type': "application/json"}
#
#     try:
#         logger.info(log_prefix + f"发送knowledge-d esf请求：{params.encode('utf-8').decode('unicode_escape')}")
#         # 发送post esf请求调用知识库
#         response = requests.post(call_esf_url, data=json.dumps(data_params), headers=headers)
#         result = json.loads(response.text)
#
#         logger.info(log_prefix + f"接口收到knowledge-d esf信息：{result['data']}, {type(result['data'])}")
#         soup = BeautifulSoup(result['data'], features="xml")
#         body_content = soup.find('Body')
#         if not body_content:
#             # 链接失败
#             logger.error(log_prefix + f"knowledge-d esf请求连接失败，状态码")
#         else:
#             # ReturnCode是esf接口返回，000000000000代表返回正常
#             if soup.find('ReturnCode').text == '000000000000' or soup.find('ReturnCode').text == '704300010003':
#                 receive_msg = soup.find('UnvslKV').text
#                 receive_msg = base64.b64decode(receive_msg).decode('utf-8')  ## base64解码utf8
#                 if receive_msg:
#                     # receive_msg = re.sub(r'^[^{]*|[^}]*$', '', receive_msg)
#                     receive_msg_json = json.loads(receive_msg)
#                     logger.info(log_prefix + "knowledge-d esf receive_msg_json：" + str(receive_msg_json))
#                     ret_val = receive_msg_json
#                     ret_val = ret_val['data']['source_documents']
#                     ret_val = {ret.get('content_no', ''): [ret.get('relevance', 0.001), ret] for ret in ret_val}
#
#                 else:
#                     # 接口返回为空
#                     logger.error(log_prefix + f"knowledge-d esf请求接口结果返回为空'")
#                     ret_val = {}
#             else:
#                 logger.error(log_prefix + f"knowledge-d esf请求接口CODE无效'")
#                 ret_val = {}
#     except Exception as e:
#         logger.error(log_prefix + f'{e}')
#         logger.error(log_prefix + '知识段落检索失败')
#         ret_val = {}
#
#     return ret_val


def rrf_rerank(emb_ret, es_ret, weight, b, k):
    rank_list_emb = {no: [1 / (i + 1 + b) * weight[0], ret[1]]
                     for i, (no, ret) in enumerate(emb_ret.items())}
    rank_list_es = {no: [1 / (i + 1 + b) * weight[1], ret[1]]
                    for i, (no, ret) in enumerate(es_ret.items())}
    mix_dict = {}
    for rank_lis in [rank_list_emb, rank_list_es]:
        for no, ret in rank_lis.items():
            cur_score = mix_dict.get(no, [0, {}])[0] + ret[0]
            mix_dict[no] = [cur_score, ret[1]]
    top_k_ret = dict(sorted(mix_dict.items(), key=lambda x: x[1][0], reverse=True)[:k])
    top_k_ret = list(top_k_ret.items())
    return top_k_ret


# bge_rerank精排
def bge_rerank_esf(user_id, query, all_ret, k, rerank_TH, consumer_sys_id,
                   source_sys_id, esf_api, log_prefix):
    logger.info(log_prefix + "输入rerank模型知识数量：" + str(len(all_ret)))

    pairs = [(escape(query), escape(ret[1].get('content', ''))) for no, ret in all_ret.items()]

    if all_ret:
        pairs_data = {"pairs": pairs, "threshold": -3}
        request_body, _ = build_esf_request(
            api_name=settings.KLG_RERANK_ESF_API,
            payload_data=pairs_data,
            consumer_sys_id=consumer_sys_id,
            source_sys_id=source_sys_id,
            log_prefix=log_prefix
        )

        headers = {'Content-Type': 'application/json'}

        try:
            logger.info(log_prefix + f"发送rerank esf请求：{json.dumps(request_body)}")
            response = requests.post(settings.KLG_CALL_ESF_URL, data=json.dumps(request_body), headers=headers)
            result = json.loads(response.text)
            logger.info(log_prefix + f"接口收到rerank esf信息：{result}")

            receive_msg_json = parse_esf_response(result, log_prefix)
            if receive_msg_json:
                scores = receive_msg_json.get('scores', [])
                if scores:
                    reranked_ret = {no: [scores[i], ret[1]] for i, (no, ret) in enumerate(all_ret.items())}
                    reranked_ret = dict(sorted(reranked_ret.items(), key=lambda x: x[1][0], reverse=True))

                    logger.info(log_prefix + 'rerank模型全量结果：' + f'{reranked_ret}')
                    logger.info(log_prefix + 'rerank模型全量结果数：' + str(len(reranked_ret)))
                    logger.info(log_prefix + 'rerank模型全量结果语料最大得分为：' + str(max(scores)))
                else:
                    logger.error(log_prefix + "rerank esf响应缺少scores")
                    reranked_ret = all_ret
            else:
                logger.error(log_prefix + "rerank esf请求接口结果返回为空")
                reranked_ret = all_ret

        except Exception as e:
            logger.error(log_prefix + f'{e}')
            try:
                logger.error(log_prefix + 'bge_rerank error, use rrf')
                reranked_ret = rrf_rerank(all_ret, weight=[1, 1], b=30, k=k)
            except:
                logger.error(log_prefix + 'bge_rerank error, rrf error, not reranked')
                reranked_ret = all_ret

        reranked_ret = dict(sorted(reranked_ret.items(), key=lambda x: x[1][0], reverse=True)[:k])
        reranked_ret = {k: v for k, v in reranked_ret.items() if v[0] >= rerank_TH}
        reranked_ret = list(reranked_ret.items())
        logger.info(log_prefix + '筛选后的精排content结果：' + f'{reranked_ret}')
        logger.info(log_prefix + '筛选后的精排content结果数：' + str(len(reranked_ret)))
        return reranked_ret
    else:
        return []


def bge_rerank(query, all_ret, k, rerank_TH, rerank_url, log_prefix):
    logger.info(log_prefix + "输入rerank模型知识数量：" + str(len(all_ret)))

    pairs = [(query, ret[1].get('content', '')) for no, ret in all_ret.items()]

    headers = {"Content-Type": "application/json"}
    if all_ret:
        body = {
            "pairs": pairs,
            "threshold": -3,
        }
        request_body_json = json.dumps(body)
        url = rerank_url
        try:
            response = requests.post(url, headers=headers, data=request_body_json)
            ret_val = json.loads(response.text)
            scores = ret_val['scores']
            reranked_ret = {no: [scores[i], ret[1]] for i, (no, ret) in enumerate(all_ret.items())}
            reranked_ret = dict(sorted(reranked_ret.items(), key=lambda x: x[1][0], reverse=True))
            logger.info(log_prefix + 'rerank模型全量结果：' + f'{reranked_ret}')
            logger.info(log_prefix + 'rerank模型全量结果数：' + str(len(reranked_ret)))
            logger.info(log_prefix + 'rerank模型全量结果语料最大得分为：' + str(max(scores)))
        except Exception as e:
            logger.error(log_prefix + f'{e}')
            try:
                logger.error(log_prefix + 'bge_rerank error, use rrf')
                reranked_ret = rrf_rerank(all_ret, weight=[1, 1], b=30, k=k)
            except:
                logger.error(log_prefix + 'bge_rerank error, rrf error, not reranked')
                reranked_ret = all_ret

        reranked_ret = dict(sorted(reranked_ret.items(), key=lambda x: x[1][0], reverse=True)[:k])
        reranked_ret = {k: v for k, v in reranked_ret.items() if v[0] >= rerank_TH}
        reranked_ret = list(reranked_ret.items())
        logger.info(log_prefix + '筛选后的精排content结果：' + f'{reranked_ret}')
        logger.info(log_prefix + '筛选后的精排content结果数：' + str(len(reranked_ret)))
        return reranked_ret
    else:
        return []


# corpus去重，并设置corpus最长限制
def get_corpus(result_rerank, lenPrompt, topK=100):
    final_reference, corpus_all, cur_len = [], [], 0

    if result_rerank:
        for result in result_rerank:
            tmp_dict = {}
            if 'id' in result[1][1].keys():
                content_no = result[0]
                content = result[1][1]['content']
                corpus = result[1][1]['metadata']['corpus']
                metadata = result[1][1]['metadata']
                type = metadata['type']
            else:
                corpus = result[1][1]['metadata']['corpus']
                content_no = result[1][1]['content_no']
                content = result[1][1]['content']
                metadata = result[1][1]['metadata']
                type = metadata['type']
            if corpus not in corpus_all:
                corpus_all.append(corpus)
                cur_len += len(corpus)

                try:
                    tmp_dict["content_no"] = content_no
                    tmp_dict["content"] = content
                    tmp_dict["metadata"] = metadata
                    if type == "G":
                        res = re.search(r'(?<=\$\$正文图片start\$\$).*?(?=\$\$正文图片end\$\$)', corpus, re.DOTALL)
                        corpus_G = settings.PIC_URL_PRE + res.group() if res else ''
                        corpus_G = corpus_G.replace("sfs:///", "sfs/")
                        metadata["corpus"] = corpus_G
                        tmp_dict["metadata"] = metadata
                    final_reference.append(tmp_dict)
                except Exception as e:
                    logger.error(f"处理reference报错：{e}")
                if cur_len > lenPrompt or len(tmp_dict) >= topK:
                    break
    return final_reference


def build_person_text(person: Dict[str, Any]) -> str:
    """构建用于rerank的员工文本

    Args:
        person: 员工信息字典

    Returns:
        用于rerank的文本
    """
    parts = []
    job_description = person.get("jobDescription", "")

    if job_description:
        parts.append(f"job_description: {job_description}")


    return " | ".join(parts)


def rerank_persons(
    persons: List[Dict[str, Any]],
    query: str,
    top_k: int = 50,
    rerank_k: int = 10
) -> List[Dict[str, Any]]:
    """对员工列表进行精排

    Args:
        persons: 员工信息列表
        query: 查询文本，用于rerank
        top_k: 精排输入数量
        rerank_k: 精排输出数量

    Returns:
        精排后的员工列表
    """
    if not persons or not query:
        return persons

    log_prefix = "员工精排: "

    all_ret = {}
    for idx, person in enumerate(persons):
        person_text = build_person_text(person)
        all_ret[str(idx)] = [0.0, {"content": person_text, "person": person}]

    if not all_ret:
        return persons

    logger.info(log_prefix + f"精排输入数量: {len(all_ret)}")

    result_rerank = []
    try:
        result_rerank = bge_rerank_esf(
            "tool_call",
            query,
            all_ret,
            min(top_k, len(all_ret)),
            settings.RERANK_THRESHOLD,
            settings.KLG_RERANK_ESF_CONSUMER_SYS_ID,
            settings.KLG_RERANK_ESF_SOURCE_SYS_ID,
            settings.KLG_RERANK_ESF_API,
            log_prefix
        )
    except Exception as e:
        logger.error(log_prefix + f"bge_rerank_esf 失败: {e}")
        if settings.KLG_RERANK_URL:
            try:
                result_rerank = bge_rerank(
                    query,
                    all_ret,
                    min(top_k, len(all_ret)),
                    settings.RERANK_THRESHOLD,
                    settings.KLG_RERANK_URL,
                    log_prefix
                )
            except Exception as e2:
                logger.error(log_prefix + f"bge_rerank 失败: {e2}")

    if not result_rerank:
        return persons

    reranked_persons = []
    max_score = float('-inf')
    min_score = float('inf')

    for item in result_rerank:
        if isinstance(item, tuple) and len(item) == 2:
            _, score_content = item
            if isinstance(score_content, list) and len(score_content) == 2 and score_content[0] > 0:
                score = float(score_content[0])
                person = score_content[1].get("person", {})
                person["rerank_score"] = score
                reranked_persons.append(person)
                max_score = max(max_score, score)
                min_score = min(min_score, score)

    logger.info(log_prefix + f"精排输出数量: {len(reranked_persons)}")

    if not reranked_persons:
        return persons

    score_range = max_score - min_score if max_score != min_score else 1.0
    for person in reranked_persons:
        person["rerank_score"] = (person["rerank_score"] - min_score) / score_range

    return reranked_persons[:rerank_k] if len(reranked_persons) > rerank_k else reranked_persons
