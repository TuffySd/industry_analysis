import base64
import json
from xml.sax.saxutils import escape
import datetime
import random
import re
import requests
from bs4 import BeautifulSoup
from loguru import logger
import sys
import numpy as np
import os
import time
import requests
import json
from src.rag_module.trs_select import execute_select_vector, query_embedding, execute_select_text


def rag_text_matching_raw_trs(query, type, emb_filter_expr, k, log_prefix):
    base_expr = "(type : \"D\"  OR type: \"G\") AND NOT knowledge_2nd_lev='以事找人' AND NOT source_system: \"客服知识库\" AND status: 1 AND content:" + query + emb_filter_expr
    try:

        if query :
            ret_val = execute_select_text(base_expr, query, k, log_prefix)
            if ret_val and len(ret_val) > 0:
                # 数据处理：将corpus改为“问：|答：”格式
                for value in ret_val.values():
                    if (value[1]['content'][:2] == 'Q：') | (value[1]['content'][:2] == 'Q:') | (
                            value[1]['metadata']['corpus'][2:] == 'A：'):
                        # 去掉Q和A的前缀
                        value[1]['content'] = value[1]['content'][2:]
                        value[1]['metadata']['corpus'] = "问：" + value[1]['content'] + "|答：" + \
                                                         value[1]['metadata']['corpus'][2:]
                    else:
                        value[1]['metadata']['corpus'] = "问：" + value[1]['content'] + "|答：" + \
                                                         value[1]['metadata']['corpus']

            return ret_val
    except Exception as e:
        logger.error(log_prefix + f'FAQ-全文本检索失败:{e}')

def rag_embedding_qa_raw_trs(user_id, query, emb_filter_expr, k, log_prefix):
    '''
    query FQA检索： query向量化--trs向量检索
    :param query:  输入的问题
    :emb_filter_expr: 额外过滤条件
    :param k: 返回前K 条
    :param log_prefix:
    :return:
    '''
    base_expr = "type : \"QA\" AND status: 1 AND NOT source_system: \"客服知识库\" " + emb_filter_expr
    try:
        # 第一步 query向量化
        embeddings_str = query_embedding(query, user_id, log_prefix)
        if embeddings_str and len(embeddings_str) > 0:
            # 第二步 trs向量库查询
            ret_val = execute_select_vector(base_expr, embeddings_str, k, log_prefix)
            logger.info(log_prefix + "FAQ-检索结果：" + str(ret_val))
            if ret_val and len(ret_val) > 0:
                # 数据处理：将corpus改为“问：|答：”格式
                for value in ret_val.values():
                    if (value[1]['content'][:2] == 'Q：') | (value[1]['content'][:2] == 'Q:') | (
                            value[1]['metadata']['corpus'][2:] == 'A：'):
                        # 去掉Q和A的前缀
                        value[1]['content'] = value[1]['content'][2:]
                        value[1]['metadata']['corpus'] = "问：" + value[1]['content'] + "|答：" + \
                                                         value[1]['metadata']['corpus'][2:]
                    else:
                        value[1]['metadata']['corpus'] = "问：" + value[1]['content'] + "|答：" + \
                                                         value[1]['metadata']['corpus']

            return ret_val

    except Exception as e:
        logger.error(log_prefix + f'FAQ-向量化检索失败:{e}')


# def rag_embedding_qa_raw_esf(user_id, query, emb_filter_expr, k, url, headers, label, scene, knowledge_base,
#                              log_prefix):
#     base_expr = "metadata['is_valid'] == 1 and metadata['type'] == 'qa'"  # "metadata['is_valid'] == 1 and metadata['type'] == 'qa'"
#     add_cond = base_expr + ' and ' + emb_filter_expr  # "metadata['is_valid'] == 1 and metadata['type'] == 'qa' and "
#     filt = add_cond if emb_filter_expr else base_expr  # "metadata['is_valid'] == 1 and metadata['type'] == 'qa'"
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
#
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
#     # headers = {'Content-Type': 'application/xml;charset=utf-8'}
#     headers = {'Content-Type': "application/json"}
#     try:
#         logger.info(log_prefix + f"发送knowledge-qa esf请求：{params.encode('utf-8').decode('unicode_escape')}")
#         # 发送post esf请求调用知识库
#         # response = requests.post(url_knowledge, data=params, headers=headers)
#         response = requests.post(call_esf_url, data=json.dumps(data_params), headers=headers)
#         result = json.loads(response.text)
#
#         logger.info(log_prefix + f"接口收到knowledge-qa esf信息：{result['data']}, {type(result['data'])}")
#         soup = BeautifulSoup(result['data'], features="xml")
#
#         body_content = soup.find('Body')
#         if not body_content:
#             # 链接失败
#             receive_code = 101
#             logger.error(log_prefix + f"knowledge-qa esf请求连接失败，状态码" + f'{receive_code}')
#         else:
#             # ReturnCode是esf接口返回，000000000000代表返回正常
#             if soup.find('ReturnCode').text == '000000000000' or soup.find('ReturnCode').text == '704300010003':
#                 receive_msg = soup.find('UnvslKV').text
#                 receive_msg = base64.b64decode(receive_msg).decode('utf-8')  # base64解码utf8
#                 if receive_msg:
#                     receive_msg_json = json.loads(receive_msg)
#                     logger.info(log_prefix + "knowledge-qa esf receive_msg_json：" + str(receive_msg_json))
#                     ret_val = receive_msg_json
#                     ret_val = ret_val['data']['source_documents']
#                     ret_val = {ret.get('content_no', ''): [ret.get('relevance', 0.001), ret] for ret in ret_val}
#
#                     # 数据处理：将corpus改为“问：|答：”格式
#                     for value in ret_val.values():
#                         if (value[1]['content'][:2] == 'Q：') | (value[1]['content'][:2] == 'Q:') | (
#                                 value[1]['metadata']['corpus'][2:] == 'A：'):
#                             # 去掉Q和A的前缀
#                             value[1]['content'] = value[1]['content'][2:]
#                             value[1]['metadata']['corpus'] = "问：" + value[1]['content'] + "|答：" + \
#                                                              value[1]['metadata']['corpus'][2:]
#                         else:
#                             value[1]['metadata']['corpus'] = "问：" + value[1]['content'] + "|答：" + \
#                                                              value[1]['metadata']['corpus']
#
#                 else:
#                     # 接口返回为空
#                     logger.error(log_prefix + f"knowledge-qa esf请求接口结果返回为空'")
#                     ret_val = {}
#             else:
#                 logger.error(log_prefix + f"knowledge-qa esf请求接口CODE无效'")
#                 ret_val = {}
#     except Exception as e:
#         logger.error(log_prefix + f'{e}')
#         logger.error(log_prefix + 'FAQ检索失败')
#         ret_val = {}
#
#     return ret_val


def rag_embedding_qa_threshold(ret_val, l2_threshold, log_prefix):
    try:
        new_ret_val = dict()
        ret = ret_val.get(next(iter(ret_val)))[1]
        logger.info(log_prefix + 'FAQ召回第一条的阈值为：' + str(ret.get('relevance', 0.001)))
        if ret.get('relevance', 0.001) >= l2_threshold:
            new_ret = dict()
            new_ret['knowledge_base'] = 'kefu_knowledge_kb'
            new_ret['scene'] = 'kefu_knowledge'
            new_ret['content_no'] = ret['content_no']
            new_ret['content'] = ret['content']
            new_ret['metadata'] = ret['metadata']
            new_ret_val = {ret.get('content_no', ''): [ret.get('relevance', 0.001), new_ret]}
    except Exception as e:
        logger.error(f'{e}')
        new_ret_val = {}
    return new_ret_val
