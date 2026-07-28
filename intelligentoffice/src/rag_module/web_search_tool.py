#!/usr/bin/python
# -*- coding:utf-8
import requests
import json
import uuid
import datetime
import random
from loguru import logger
from src.config.all_params import (
    API_PARAM_WEB_SEARCH, web_search_system_prompt, web_search_user_prompt, 
    web_search_back_knowledge, web_search_api_url, web_search_api_key, web_search_agent_api_key, 
    web_search_consumer_sys_id, web_search_source_sys_id, web_search_api_bot, web_search_user_id
)


def esf_web_search(question, history, emp_id, stream: bool=False, log_prefix=''):
    """
    调用ESF联网搜索接口
    
    参数：
    question (str): 用户问题
    history (list): 用户会话历史
    log_prefix (str): 日志前缀
    
    返回：
    联网搜索的回答内容，类型：str
    """
    try:
        # 生成UUID作为消息ID
        msg_id = str(uuid.uuid4())

        agent_api_token = f"Bearer {web_search_agent_api_key}"

        # 生成交易日期和时间
        tran_date = datetime.date.today().strftime('%Y%m%d')
        tran_time = datetime.datetime.now().time().strftime('%H%M%S')
        today = datetime.date.today().strftime("%Y-%m-%d %A ")

        # 生成流水号（使用时间戳+随机数）
        send_global_seq_no = tran_date + datetime.datetime.now().strftime('%H%M%S%f')  + str(random.randint(10, 99))
        tran_seq_no = f"{web_search_consumer_sys_id}{send_global_seq_no}"
        tran_teller_no = f"{web_search_consumer_sys_id}{send_global_seq_no}"
        global_seq_no = f"{web_search_consumer_sys_id}{send_global_seq_no}"

        # 生成系统提示词和用户问题
        system_content = web_search_system_prompt.format(today=today)
        user_content = web_search_user_prompt.format(query=question)
        knowledge_content = ""

        # 构建实际搜索请求体
        messages = []
        messages.append({"role": "system", "content": system_content})
        if history:
            messages.extend(history)
        messages.append({"role": "user", "content": user_content})

        apl_param_object = {
            "bot_id": web_search_api_bot,
            "stream": stream,
            "messages": messages,
            "user_id": web_search_user_id, 
            "knowledge": knowledge_content
        }
        apl_param_object_str = json.dumps(apl_param_object, ensure_ascii=False)
        apl_param_object_str = apl_param_object_str.replace('\\', '\\\\')
        apl_param_object_str = apl_param_object_str.replace('"', '\\"')

        # 构建请求头
        rsrv_fld1 = {
            "Authorization": agent_api_token,
            "Content-Type": "application/json"
        }
        rsrv_fld1_str = json.dumps(rsrv_fld1, ensure_ascii=False)

        # 使用模板构建请求报文
        request_body_str = API_PARAM_WEB_SEARCH.format(
            emp_id=emp_id,
            msg_id=msg_id,
            ggxx_token=web_search_api_key, 
            consumer_sys_id=web_search_consumer_sys_id,
            source_sys_id=web_search_source_sys_id,
            send_global_seq_no=send_global_seq_no,
            current_date=tran_date,
            current_time=tran_time,
            apl_param_objct=apl_param_object_str,
            rsrv_fld1=rsrv_fld1_str.replace('"', '\\"')
        )
        
        logger.info(f'{log_prefix}联网搜索ESF请求开始, 问题: {question}')
        logger.info(f'{log_prefix}联网搜索ESF请求报文: {request_body_str}')
        
        # 发送POST请求
        headers = {
            "Content-Type": "application/json"
        }
        
        response = requests.post(
            web_search_api_url,
            headers=headers,
            data=request_body_str.encode('utf-8'),
            timeout=30
        )
        
        # 检查响应状态
        if response.status_code != 200:
            error_msg = f'联网搜索失败，HTTP状态码: {response.status_code}'
            logger.error(f'{log_prefix}{error_msg}')
            logger.error(f'{log_prefix}响应内容: {response.text}')
            return {
                "web_answer": error_msg,
                "web_references": []
            }
        
        # 解析响应报文
        response_data = response.json()
        logger.info(f'{log_prefix}HTTP响应状态码: {response.status_code}')
        
        # 检查外层code字段
        code = response_data.get('code')
        if not code or code != 200:
            msg = response_data.get('msg', '未知错误')
            error_msg = f'联网搜索失败，业务返回码: {code}, 错误信息: {msg}'
            logger.error(f'{log_prefix}{error_msg}')
            return {
                "web_answer": error_msg,
                "web_references": []
            }
        
        # 检查业务返回码
        return_code = response_data.get('data', {}).get('Body', {}).get('RspSvcHeader', {}).get('ReturnCode', '')
        if return_code and return_code != '000000000000':
            return_msg = response_data.get('data', {}).get('Body', {}).get('RspSvcHeader', {}).get('ReturnMsg', '未知错误')
            error_msg = f'联网搜索失败，业务返回码: {return_code}, 错误信息: {return_msg}'
            logger.error(f'{log_prefix}{error_msg}')
            return {
                "web_answer": error_msg,
                "web_references": []
            }
        
        # 提取RetCntnt字段
        ret_cntnt_str = response_data.get('data', {}).get('Body', {}).get('SvcBody', {}).get('RetCntnt', '')
        
        if not ret_cntnt_str:
            error_msg = '联网搜索失败，响应中未找到RetCntnt字段'
            logger.error(f'{log_prefix}{error_msg}')
            return {
                "web_answer": error_msg,
                "web_references": []
            }
        
        # 解析RetCntnt（JSON字符串）
        ret_cntnt = json.loads(ret_cntnt_str)
        
        # 提取content字段作为web_answer
        choices = ret_cntnt.get('choices', [])
        if not choices:
            error_msg = '联网搜索失败，响应中未找到choices字段'
            logger.error(f'{log_prefix}{error_msg}')
            return {
                "web_answer": error_msg,
                "web_references": []
            }
        
        web_answer = choices[0].get('message', {}).get('content', '')
        
        if not web_answer:
            error_msg = '联网搜索失败，响应中未找到content字段'
            logger.error(f'{log_prefix}{error_msg}')
            return {
                "web_answer": error_msg,
                "web_references": []
            }
        
        # 提取references字段作为web_references
        references = ret_cntnt.get('references', [])
        web_references = []
        
        for ref in references:
            web_ref = {
                "id": ref.get('id', ''),
                "source_type": ref.get('sourceType', ''),
                "title": ref.get('title', ''),
                "summary": ref.get('summary', ''),
                "publish_time": ref.get('publish_time', ''),
                "url": ref.get('url', '')
            }
            web_references.append(web_ref)
        
        logger.info(f'{log_prefix}联网搜索成功，返回答案长度: {len(web_answer)}, 引用数量: {len(web_references)}')
        
        return {
            "web_answer": web_answer,
            "web_references": web_references
        }

    except requests.exceptions.Timeout:
        error_msg = '联网搜索失败，请求超时'
        logger.error(f'{log_prefix}{error_msg}')
        return {
            "web_answer": error_msg,
            "web_references": []
        }
    except requests.exceptions.RequestException as e:
        error_msg = f'联网搜索失败，网络请求异常: {str(e)}'
        logger.error(f'{log_prefix}{error_msg}')
        return {
            "web_answer": error_msg,
            "web_references": []
        }
    except json.JSONDecodeError as e:
        error_msg = f'联网搜索失败，JSON解析错误: {str(e)}'
        logger.error(f'{log_prefix}{error_msg}')
        return {
            "web_answer": error_msg,
            "web_references": []
        }
    except Exception as e:
        error_msg = f'联网搜索失败，未知错误: {str(e)}'
        logger.error(f'{log_prefix}{error_msg}')
        return {
            "web_answer": error_msg,
            "web_references": []
        }


if __name__ == "__main__":
    query = "介绍一下浦发银行"

    emp_id = ""
    consumer_sys_id = "10460001"
    source_sys_id = "10460001"
    bot_id = "7545001383481574939"
    api_key = web_search_api_key
    api_url = "http://21.64.99.141:7018/esf/common"

    result = web_search(query, emp_id, consumer_sys_id, source_sys_id, bot_id, api_url, api_key, False, '')
    print(result)