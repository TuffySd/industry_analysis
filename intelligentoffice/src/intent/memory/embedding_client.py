"""
长期记忆向量化客户端

走行内 ESF 网关（settings.KLG_CALL_ESF_URL）调用 `bge-m3-fengxian-new` 模型，
为 LongTermMemory 提供 `async def embed(text) -> List[float]` 单一公开接口。

配置（pydantic Settings 读取 .env）：
- KLG_CALL_ESF_URL                 : ESF 转发地址
- KLG_EMBEDDING_ESF_API            : API 名（默认 bge-m3-fengxian-new）
- KLG_EMBEDDING_ESF_CONSUMER_SYS_ID: 消费方系统 ID
- KLG_EMBEDDING_ESF_SOURCE_SYS_ID  : 源系统 ID
- KLG_EMBEDDING_ESF_RESPONSE_PATH  : 响应中 embedding 字段的点分路径
"""
from __future__ import annotations

import datetime
import json
import random
from typing import List, Optional
from xml.sax.saxutils import escape

import httpx
from loguru import logger

from src.app.config import settings


def _build_esf_request(api_name: str, payload_data: dict, consumer_sys_id: str, source_sys_id: str) -> dict:
    """构造 ESF 旧式请求体（与 trs_select.build_esf_request 等价）。"""
    current_date = datetime.date.today().strftime('%Y%m%d')
    send_global_seq_no = (
        current_date
        + datetime.datetime.now().strftime('%H%M%S%f')
        + str(random.randint(10, 99))
    )
    return {
        "Header": {
            "ReqHeader": {
                "SourceSysId": source_sys_id,
                "ConsumerId": consumer_sys_id,
                "ServiceAdr": settings.ESF_SERVICE_ADR,
                "ServiceAction": settings.ESF_SERVICE_ACTION,
                "ReplyAdr": "",
                "ExtendContent": "",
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
                "TerminalCode": "",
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
                "UnvslKVInfo": {"UnvslKV": json.dumps(payload_data)},
                "UnvslNmbKV": None,
                "UnvslNmbKVInfo": None,
                "UnvslLstKVInfo3": {"UnvslLstKV": None},
                "AddItInNal19": None,
            },
        },
    }


def _parse_esf_response(result: dict) -> Optional[dict]:
    """解析 ESF 响应中嵌套的 UnvslKV JSON（与 trs_select.parse_esf_response 等价）。"""
    try:
        rsp_header = result.get("Body", {}).get("RspSvcHeader", {})
        if rsp_header.get("ReturnCode") != "000000000000":
            logger.error(f"[Embedding] ESF 失败 ReturnCode={rsp_header.get('ReturnCode')}")
            return None
        svc_body = result.get("Body", {}).get("SvcBody", {})
        unvsl_kv_info = svc_body.get("UnvslKVInfo1", [])
        if not unvsl_kv_info:
            unvsl_kv = svc_body.get("UnvslKVInfo", {}).get("UnvslKV")
            if unvsl_kv:
                return json.loads(unvsl_kv)
            return None
        unvsl_kv = unvsl_kv_info[0].get("UnvslKV", "")
        if not unvsl_kv:
            return None
        return json.loads(unvsl_kv)
    except Exception as e:
        logger.error(f"[Embedding] 解析 ESF 响应失败: {e}")
        return None


class EmbeddingClient:
    """长期记忆向量化客户端：走 ESF 网关 `bge-m3-fengxian-new`。"""

    def __init__(
        self,
        url: Optional[str] = None,
        api_name: Optional[str] = None,
        consumer_sys_id: Optional[str] = None,
        source_sys_id: Optional[str] = None,
        response_path: Optional[str] = None,
        timeout: float = 30.0,
    ):
        self._url = url or settings.KLG_CALL_ESF_URL
        self._api_name = api_name or settings.KLG_EMBEDDING_ESF_API
        self._consumer_sys_id = consumer_sys_id or settings.KLG_EMBEDDING_ESF_CONSUMER_SYS_ID
        self._source_sys_id = source_sys_id or settings.KLG_EMBEDDING_ESF_SOURCE_SYS_ID
        self._response_path = response_path or settings.KLG_EMBEDDING_ESF_RESPONSE_PATH
        self._timeout = timeout

    async def embed(self, text: str) -> List[float]:
        """文本 → 向量。失败返回空列表（下游会自动降级到关键词检索）。"""
        if not text:
            return []
        payload = {"data": {"data": {"input": [escape(text)]}}}
        request_body = _build_esf_request(
            api_name=self._api_name,
            payload_data=payload,
            consumer_sys_id=self._consumer_sys_id,
            source_sys_id=self._source_sys_id,
        )
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                resp = await client.post(
                    self._url,
                    content=json.dumps(request_body),
                    headers={"Content-Type": "application/json"},
                )
                result = resp.json()
            inner = _parse_esf_response(result)
            if not inner:
                return []
            # 按 KLG_EMBEDDING_ESF_RESPONSE_PATH 取嵌套字段
            embedding_data = inner
            for part in self._response_path.split("."):
                if isinstance(embedding_data, dict):
                    embedding_data = embedding_data.get(part)
                elif isinstance(embedding_data, list) and part.isdigit():
                    embedding_data = embedding_data[int(part)]
                else:
                    embedding_data = None
                    break
            if not embedding_data:
                logger.warning(f"[Embedding] ESF 响应未取到向量, path={self._response_path}")
                return []
            return [float(x) for x in embedding_data]
        except Exception as e:
            logger.error(f"[Embedding] ESF 调用失败: {e}")
            return []
