#!/usr/bin/python
# -*- coding:utf-8
from src.app.config import settings
from src.hybaseapi.TRSConnection import TRSConnection
from src.hybaseapi.ConnectParams import ConnectParams
from src.hybaseapi.SearchParams import SearchParams
import json
import datetime
import requests
from loguru import logger
from xml.sax.saxutils import escape
import random
import numpy as np


def build_esf_request(api_name, payload_data, consumer_sys_id, source_sys_id, log_prefix):
    current_date = datetime.date.today().strftime('%Y%m%d')
    current_time = datetime.datetime.now().strftime('%H%M%S')
    send_global_seq_no = current_date + datetime.datetime.now().strftime('%H%M%S%f') + str(random.randint(10, 99))

    request_body = {
        "Header": {
            "ReqHeader": {
                "SourceSysId": source_sys_id,
                "ConsumerId": consumer_sys_id,
                "ServiceAdr": settings.ESF_SERVICE_ADR,
                "ServiceAction": settings.ESF_SERVICE_ACTION,
                "ReplyAdr": "",
                "ExtendContent": ""
            }
        },
        "Body": {
            "ReqSvcHeader": {
                "TranTellerNo": settings.ESF_TRAN_TELLER_NO,
                "TranSeqNo": send_global_seq_no,
                "ConsumerId": consumer_sys_id,
                "GlobalSeqNo": send_global_seq_no,
                "SourceSysId": source_sys_id,
                "BranchId": settings.ESF_BRANCH_ID,
                "TerminalCode": ""
            },
            "SvcBody": {
                "BizId": "MLP",
                "ApiName": api_name,
                "AplSroNo1": 1,
                "BussId4": 1,
                "CmntInfo": 1,
                "BrwsrInfo1": 1,
                "TaskTypeName": 1,
                "TranTpCdSet": 1,
                "BussType4": 1,
                "Vchr": 1,
                "UnvslKVInfo": {
                    "UnvslKV": payload_data if isinstance(payload_data, str) else json.dumps(payload_data)
                },
                "UnvslNmbKV": None,
                "UnvslNmbKVInfo": None,
                "UnvslLstKVInfo3": {
                    "UnvslLstKV": None
                },
                "AddItInNal19": None
            }
        }
    }
    return request_body, send_global_seq_no


def parse_esf_response(result, log_prefix, result_key_path=None):
    try:
        rsp_header = result.get('Body', {}).get('RspSvcHeader', {})
        if rsp_header.get('ReturnCode') != '000000000000':
            logger.error(log_prefix + f"ESF请求失败, ReturnCode: {rsp_header.get('ReturnCode')}")
            return None

        svc_body = result.get('Body', {}).get('SvcBody', {})
        unvsl_kv_info = svc_body.get('UnvslKVInfo1', [])
        if not unvsl_kv_info:
            unvsl_kv = svc_body.get('UnvslKVInfo', {}).get('UnvslKV')
            if unvsl_kv:
                return json.loads(unvsl_kv)
            logger.error(log_prefix + "ESF响应结果返回为空")
            return None

        unvsl_kv = unvsl_kv_info[0].get('UnvslKV', '')
        if not unvsl_kv:
            logger.error(log_prefix + "ESF响应结果返回为空")
            return None

        return json.loads(unvsl_kv)
    except Exception as e:
        logger.error(log_prefix + f"解析ESF响应失败:{e}")
        return None


def execute_select_vector(base_expr, embeddings_str, k, log_prefix):
    '''
    查询trs向量数据库
    :param base_expr: 基础查询过滤条件
    :param embeddings_str: query的embedding
    :param k: 返回前k条数据
    trs向量库检索
    '''
    trs_db_urls = settings.TRS_DATABASE_IP.split(";")
    trs_db_port = settings.TRS_DATABASE_PORT
    trs_db_user = settings.TRS_DATABASE_USER
    trs_db_pd = settings.TRS_DATABASE_PD
    trs_db_db = settings.TRS_DATABASE_DB
    trs_db_table = settings.TRS_DATABASE_NAME
    param = SearchParams()
    param.setSortMethod("-RELEVANCE")  # 设置结果排序方式为相关度排序 -倒排
    param.setProperty("search.booleanfilter.query", base_expr)
    param.setProperty("search.read.strong.consistency", "false")  # 设置不开启强一致性
    param.setProperty("search.vector.candidates", str(100))  # 设置候选节点数(按需，可以不设,默认为recordNum的值)
    logger.info(log_prefix + f"向量库查询筛选条件： {base_expr}")

    query = "feature:\"" + embeddings_str + "\""
    success = False
    for url in trs_db_urls:
        trs_url = f"http://{url}:{trs_db_port}"
        try:
            conn = TRSConnection(trs_url, trs_db_user, trs_db_pd, ConnectParams())
            result_set = conn.executeSelect(f"{trs_db_db}.{trs_db_table}", query, 0, k, param)
            logger.info(log_prefix + f"Successfully connected to {trs_url}")
            # 结构化查询结果
            if result_set.size() > 0:
                result_list = []
                i = 0
                while i < result_set.size():
                    result_set.moveNext()
                    re = result_set.get()
                    result_dict = {}
                    metadata_dict = {}
                    metadata_dict["doc_id"] = re.getString("doc_id")
                    metadata_dict["name"] = re.getString("doc_name")
                    metadata_dict["corpus"] = re.getString("corpus")
                    metadata_dict["sharing_scope"] = re.getString("sharing_scope")
                    metadata_dict["department"] = re.getString("department")
                    metadata_dict["knowledge_field"] = re.getString("knowledge_field")
                    metadata_dict["knowledge_type"] = re.getString("knowledge_type")
                    metadata_dict["knowledge_column"] = re.getString("knowledge_column")
                    metadata_dict["type"] = re.getString("type")
                    metadata_dict["is_valid"] = re.getString("status")
                    metadata_dict["datetime"] = re.getString("source_timestamp")
                    metadata_dict["chunk_id"] = re.getString("chunk_id")
                    metadata_dict["scene"] = re.getString("scene")
                    metadata_dict["source_system"] = re.getString("source_system")
                    metadata_dict["faq_associated_info"] = re.getString("faq_associated_info")
                    metadata_dict["knowledge_column_1st_lev"] = re.getString("knowledge_column_1st_lev")
                    metadata_dict["knowledge_column_2nd_lev"] = re.getString("knowledge_column_2nd_lev")
                    metadata_dict["knowledge_column_3rd_lev"] = re.getString("knowledge_column_3rd_lev")
                    metadata_dict["knowledge_column_4th_lev"] = re.getString("knowledge_column_4th_lev")
                    metadata_dict["knowledge_1st_lev"] = re.getString("knowledge_1st_lev")
                    metadata_dict["knowledge_2nd_lev"] = re.getString("knowledge_2nd_lev")
                    metadata_dict["knowledge_3rd_lev"] = re.getString("knowledge_3rd_lev")
                    metadata_dict["knowledge_4th_lev"] = re.getString("knowledge_4th_lev")
                    metadata_dict["multimodal_info_path"] = re.getString("multimodal_info_path")
                    metadata_dict["file_info_path"] = re.getString("file_info_path")
                    result_dict["content_no"] = re.getString("chunk_id")
                    result_dict["content"] = re.getString("content")
                    result_dict["relevance"] = re.getRelevance()
                    result_dict["metadata"] = metadata_dict
                    result_list.append(result_dict)
                    i += 1
                ret_val = {ret.get('content_no', ''): [ret.get('relevance', 0.001), ret] for ret in result_list}
            else:
                # trs向量检索返回为空
                logger.error(log_prefix + f"trs向量库检索结果返回为空'")
                ret_val = {}

            success = True
            break  # 成功后退出循环
        except Exception as e:
            logger.info(log_prefix + f"Failed to connect to {trs_url}:{e}")
            continue  # 尝试下一个url
    if not success:
        logger.info(log_prefix + "trs向量库 ALL URL are unavailable.")
        return None
    conn.close()  # 关闭数据库连接
    return ret_val

def execute_select_text(base_expr, query, k, log_prefix):
    """
    查询trs向量数据库
    :param base_expr: 基础查询过滤条件
    :param embeddings_str: query的embedding
    :param k: 返回前k条数据
    trs向量库检索
    """
    trs_db_urls = settings.TRS_DATABASE_IP.split(";")
    trs_db_port = settings.TRS_DATABASE_PORT
    trs_db_user = settings.TRS_DATABASE_USER
    trs_db_pd = settings.TRS_DATABASE_PD
    trs_db_db = settings.TRS_DATABASE_DB
    trs_db_table = settings.TRS_DATABASE_NAME
    
    # 去除筛选条件中的特殊字符
    # base_expr = base_expr.replace(":", " ")
    # base_expr = base_expr.replace("&", " ")

    param = SearchParams()
    param.setSortMethod("-RELEVANCE")  # 设置结果排序方式为相关度排序 -倒排
    param.setProperty("search.booleanfilter.query", base_expr)
    param.setProperty("search.read.strong.consistency", "false")  # 设置不开启强一致性
    param.setProperty("search.relevance.shrink", "true")
    logger.info(log_prefix + f"全文匹配筛选条件： {base_expr}")

    success = False
    for url in trs_db_urls:
        trs_url = f"http://{url}:{trs_db_port}"
        try:
            conn = TRSConnection(trs_url, trs_db_user, trs_db_pd, ConnectParams())
            result_set = conn.executeSelect(f"{trs_db_db}.{trs_db_table}", query, 0, k, param)
            logger.info(log_prefix + f"Successfully connected to {trs_url}")
            # 结构化查询结果
            if result_set.size() > 0:
                result_list = []
                i = 0
                while i < result_set.size():
                    result_set.moveNext()
                    re = result_set.get()
                    result_dict = {}
                    metadata_dict = {}
                    metadata_dict["doc_id"] = re.getString("doc_id")
                    metadata_dict["name"] = re.getString("doc_name")
                    metadata_dict["corpus"] = re.getString("corpus")
                    metadata_dict["sharing_scope"] = re.getString("sharing_scope")
                    metadata_dict["department"] = re.getString("department")
                    metadata_dict["knowledge_field"] = re.getString("knowledge_field")
                    metadata_dict["knowledge_type"] = re.getString("knowledge_type")
                    metadata_dict["knowledge_column"] = re.getString("knowledge_column")
                    metadata_dict["type"] = re.getString("type")
                    metadata_dict["is_valid"] = re.getString("status")
                    metadata_dict["datetime"] = re.getString("source_timestamp")
                    metadata_dict["chunk_id"] = re.getString("chunk_id")
                    metadata_dict["scene"] = re.getString("scene")
                    metadata_dict["source_system"] = re.getString("source_system")
                    metadata_dict["faq_associated_info"] = re.getString("faq_associated_info")
                    metadata_dict["knowledge_column_1st_lev"] = re.getString("knowledge_column_1st_lev")
                    metadata_dict["knowledge_column_2nd_lev"] = re.getString("knowledge_column_2nd_lev")
                    metadata_dict["knowledge_column_3rd_lev"] = re.getString("knowledge_column_3rd_lev")
                    metadata_dict["knowledge_column_4th_lev"] = re.getString("knowledge_column_4th_lev")
                    metadata_dict["knowledge_1st_lev"] = re.getString("knowledge_1st_lev")
                    metadata_dict["knowledge_2nd_lev"] = re.getString("knowledge_2nd_lev")
                    metadata_dict["knowledge_3rd_lev"] = re.getString("knowledge_3rd_lev")
                    metadata_dict["knowledge_4th_lev"] = re.getString("knowledge_4th_lev")
                    metadata_dict["multimodal_info_path"] = re.getString("multimodal_info_path")
                    metadata_dict["file_info_path"] = re.getString("file_info_path")
                    metadata_dict["knowledge_batch"] = re.getString("knowledge_batch")
                    metadata_dict["knowledge_validity_period"] = re.getString("knowledge_validity_period")
                    result_dict["content_no"] = re.getString("chunk_id")
                    result_dict["content"] = re.getString("content")
                    result_dict["relevance"] = re.getRelevance()
                    result_dict["metadata"] = metadata_dict
                    result_list.append(result_dict)
                    i += 1
                ret_val = {ret.get('content_no', ''): [ret.get('relevance', 0.001), ret] for ret in result_list}
            else:
                # trs向量检索返回为空
                logger.info(log_prefix + f"全文检索结果返回为空'")
                ret_val = {}

            success = True
            break  # 成功后退出循环
        except Exception as e:
            logger.info(log_prefix + f"Failed to connect to {trs_url}:{e}")
            continue  # 尝试下一个url
    if not success:
        logger.info(log_prefix + "全文检索 ALL URL are unavailable.")
        return None
    conn.close()  # 关闭数据库连接
    return ret_val

def query_embedding(query, user_id, log_prefix):
    '''
    query向量化
    :param query: 待embedding query
    :param user_id:
    :param log_prefix:
    :return:  向量化后的query字符串
    '''
    payload_data = {"data": {"data": {"input": [escape(query)]}}}
    request_body, _ = build_esf_request(
        api_name=settings.KLG_EMBEDDING_ESF_API,
        payload_data=payload_data,
        consumer_sys_id=settings.KLG_EMBEDDING_ESF_CONSUMER_SYS_ID,
        source_sys_id=settings.KLG_EMBEDDING_ESF_SOURCE_SYS_ID,
        log_prefix=log_prefix
    )

    headers = {"Content-Type": "application/json"}
    logger.info(log_prefix + f"发送query-embedding esf请求：{json.dumps(request_body)}")

    try:
        response = requests.post(settings.KLG_CALL_ESF_URL, data=json.dumps(request_body), headers=headers)
        result = json.loads(response.text)
        logger.info(log_prefix + f"接口收到query-embedding esf信息：{result}")

        receive_msg_json = parse_esf_response(result, log_prefix)
        if receive_msg_json:
            path_parts = settings.KLG_EMBEDDING_ESF_RESPONSE_PATH.split('.')
            embedding_data = receive_msg_json
            for part in path_parts:
                if isinstance(embedding_data, dict):
                    embedding_data = embedding_data.get(part)
                elif isinstance(embedding_data, list) and part.isdigit():
                    embedding_data = embedding_data[int(part)]
                else:
                    embedding_data = None
                    break

            if embedding_data:
                result_embedding = np.array(embedding_data, dtype=np.float32)
                return ",".join([str(n) for n in result_embedding])

        return ""
    except Exception as e:
        logger.error(log_prefix + f'query-embedding esf失败:{e}')
        return ""
