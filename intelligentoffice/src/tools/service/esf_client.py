"""
ESF 网关通用 HTTP 客户端

ESF SDK 协议无法在 Python 端直连，必须经由转发服务（如 znwd-manager 的
POST /api/esf/gateway）中转。本客户端只负责通用部分：
    - Header.ReqHeader（含 Mac/MsgId/MacOrgId 等）
    - Body.ReqSvcHeader（含 TranSeqNo/GlobalSeqNo/TranDate/TranTime 等）
    - HTTP POST 与超时/状态码处理

**SvcBody 完全由调用方构造**（不同 ESF 接口的 SvcBody 字段不同），
**响应解析也由调用方自行处理**（不同接口 RspMsg 结构差别很大）。

本模块同时提供 3 个独立的可选 helper（按需复用）：
    - build_parm(key, content, **extras)：构造 Parm 字段（双重 JSON 编码）
    - extract_rsp_msg(resp)：提取 SvcBody.RspMsg（含 ReturnCode 校验）
    - parse_inner_list(rsp_msg)：解析 list 内字符串化 JSON 元素

转发地址通过 .env 的 ESF_GATEWAY_URL 配置，例如：
    ESF_GATEWAY_URL=http://10.x.x.x:8080/api/esf/gateway
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

import httpx
from loguru import logger

from src.app.config import settings


def _global(key: str) -> str:
    """从 pydantic Settings 读取 ESF 通用配置（settings 已加载 .env）。"""
    val = getattr(settings, key, "")
    return "" if val is None else str(val)


# ─────────────────────────────────────────────────────────────────────────────
# 公共字段构造（系统级，与具体业务无关）
# ─────────────────────────────────────────────────────────────────────────────

def _generate_mac(msg_id: str, source_sys_id: str, tran_date: str,
                  tran_time: str, tran_seq_no: str, secret_key: str) -> str:
    """与 Java EsfMacUtil#generateMac 等价：HmacSHA256，前 16 位 hex 大写。"""
    data = f"{msg_id}{source_sys_id}{tran_date}{tran_time}{tran_seq_no}"
    digest = hmac.new(secret_key.encode("utf-8"), data.encode("utf-8"), hashlib.sha256).hexdigest()
    return digest[:16].upper()


def _now_components() -> tuple[str, str]:
    """返回 (TranDate=yyyyMMdd, TranTime=HHmmssSSS)。"""
    now = datetime.now()
    tran_date = now.strftime("%Y%m%d")
    tran_time = now.strftime("%H%M%S") + f"{now.microsecond // 1000:03d}"
    return tran_date, tran_time


def _new_tran_seq_no() -> str:
    """交易流水号：前缀 'A' + 6 位 hex 大写，对齐文档示例 'A123479' 格式。"""
    return "A" + uuid.uuid4().hex[:6].upper()


def _new_global_seq_no(source_sys_id: str) -> str:
    """全局流水号：4 位系统ID + 6 位日期(yyMMdd) + 16 位随机后缀。"""
    src = (source_sys_id + "0000")[:4]
    date_part = datetime.now().strftime("%y%m%d")
    suffix = uuid.uuid4().hex[:16].upper()
    return f"{src}{date_part}{suffix}"


# ─────────────────────────────────────────────────────────────────────────────
# 主调用入口
# ─────────────────────────────────────────────────────────────────────────────

def invoke_esf(
    *,
    svc_body: Dict[str, Any],
    service_adr: str,
    service_action: str,
    source_sys_id: str,
    consumer_id: str,
    gateway_url: Optional[str] = None,
) -> Dict[str, Any]:
    """
    向 ESF 转发服务发起 JSON HTTP 调用，返回原始响应字典（含 Header + Body）。

    业务相关入参（必填，因业务而异）:
        svc_body:       完整的 SvcBody 字典（业务自定义结构）
        service_adr:    服务地址（写入 ReqHeader.ServiceAdr）
        service_action: 服务方法（写入 ReqHeader.ServiceAction）
        source_sys_id:  源系统 ID（写入 ReqHeader.SourceSysId、ReqSvcHeader.SourceSysId、Mac 计算）
        consumer_id:    服务消费者 ID（写入 ReqHeader.ConsumerId、ReqSvcHeader.ConsumerId）
        gateway_url:    覆盖默认的转发服务 URL（默认读 settings.ESF_GATEWAY_URL）

    通用入参（settings 读取）:
        Mac 密钥、Mac 机构号、TranTellerNo、BranchId、TerminalCode、超时

    返回:
        ESF 网关响应字典，结构形如：
            {"Header": {"RspHeader": {...}},
             "Body": {"RspSvcHeader": {...}, "SvcBody": {...}}}
        SvcBody 内具体字段由调用方解析（可借助 extract_rsp_msg / parse_inner_list）。
    """
    msg_id = str(uuid.uuid4())
    tran_date, tran_time = _now_components()
    tran_seq_no = _new_tran_seq_no()
    global_seq_no = _new_global_seq_no(source_sys_id)
    mac = _generate_mac(
        msg_id=msg_id,
        source_sys_id=source_sys_id,
        tran_date=tran_date,
        tran_time=tran_time,
        tran_seq_no=tran_seq_no,
        secret_key=_global("ESF_MAC_SECRET"),
    )

    request_body: Dict[str, Any] = {
        "Header": {
            "ReqHeader": {
                "ConsumerId": consumer_id,
                "ServiceAction": service_action,
                "ServiceAdr": service_adr,
                "SourceSysId": source_sys_id,
                "Mac": mac,
                "MacOrgId": _global("ESF_MAC_ORG_ID"),
                "MsgId": msg_id,
            }
        },
        "Body": {
            "ReqSvcHeader": {
                "TranTellerNo": _global("ESF_TRAN_TELLER_NO"),
                "TranSeqNo": tran_seq_no,
                "ConsumerId": consumer_id,
                "GlobalSeqNo": global_seq_no,
                "SourceSysId": source_sys_id,
                "BranchId": _global("ESF_BRANCH_ID"),
                "TerminalCode": _global("ESF_TERMINAL_CODE"),
                "TranDate": tran_date,
                "TranTime": tran_time,
            },
            "SvcBody": svc_body,
        },
    }

    url = gateway_url or _global("ESF_GATEWAY_URL")
    if not url:
        raise RuntimeError(
            "ESF 转发服务地址未配置：请在 .env 中设置 ESF_GATEWAY_URL "
            "（例如 http://host:8080/api/esf/gateway）"
        )
    timeout = float(_global("ESF_TIMEOUT") or 50)

    request_json = json.dumps(request_body, ensure_ascii=False)
    logger.info(
        f"[ESF] >>> POST {url} "
        f"(MsgId={msg_id} TranSeqNo={tran_seq_no} ServiceAdr={service_adr})"
    )
    logger.info(f"[ESF] request body: {request_json}")

    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(
                url,
                json=request_body,
                headers={"Content-Type": "application/json;charset=UTF-8"},
            )
    except httpx.HTTPError as e:
        logger.error(f"[ESF] <<< HTTP error [{url}] MsgId={msg_id}: {e}")
        raise RuntimeError(f"ESF 网关 HTTP 调用失败 [{url}]: {e}") from e

    raw_text = resp.text or ""
    logger.info(
        f"[ESF] <<< {resp.status_code} {url} MsgId={msg_id} "
        f"content_type={resp.headers.get('content-type', '<missing>')} "
        f"body_len={len(raw_text)}"
    )
    logger.info(f"[ESF] response body: {raw_text}")

    if resp.status_code >= 400:
        body_preview = raw_text[:300].replace("\n", " ")
        raise RuntimeError(
            f"ESF 网关返回 HTTP {resp.status_code} [{url}]; "
            f"body[:300]={body_preview!r}"
        )

    if not raw_text.strip():
        raise RuntimeError(
            f"ESF 网关返回空响应 [{url}]; status={resp.status_code} "
            f"content_type={resp.headers.get('content-type', '<missing>')}"
        )

    try:
        return resp.json()
    except json.JSONDecodeError as e:
        body_preview = raw_text[:300].replace("\n", " ")
        ctype = resp.headers.get("content-type", "<missing>")
        raise RuntimeError(
            f"ESF 网关返回非 JSON 响应 [{url}]; status={resp.status_code} "
            f"content_type={ctype} parse_error={e.msg} body[:300]={body_preview!r}"
        ) from e


# ─────────────────────────────────────────────────────────────────────────────
# 可选 helper（按需复用，与 invoke_esf 解耦）
# ─────────────────────────────────────────────────────────────────────────────

def build_parm(key: str, content: Dict[str, Any], **extras: Any) -> str:
    """
    构造 Parm 字段（部分 ESF 接口约定 SvcBody.Parm 为字符串化 JSON）。

    例：
        build_parm(
            key="addfood",
            content={"u_id": "12055262"},
            typedata="[2026-03-22]",
            address_id="1006",
            userid="12049588",
        )
    """
    payload: Dict[str, Any] = {"key": key, "content": content}
    payload.update({k: v for k, v in extras.items() if v is not None})
    return json.dumps(payload, ensure_ascii=False)


def extract_rsp_msg(resp: Dict[str, Any]) -> Any:
    """
    从 ESF 响应中提取 SvcBody.RspMsg（适用于带 RspMsg 字段的接口）。

    ReturnCode 校验：非成功值（"000000000000" / "000000" / "0"）抛 RuntimeError。
    RspMsg 在不同接口中可能是 JSON 字符串或 dict，统一返回解析后的对象。
    """
    body = (resp or {}).get("Body") or {}
    rsp_svc_header = body.get("RspSvcHeader") or {}
    return_code = rsp_svc_header.get("ReturnCode")
    return_msg = rsp_svc_header.get("ReturnMsg")
    if return_code and return_code not in ("000000000000", "000000", "0"):
        raise RuntimeError(f"ESF 业务失败 ReturnCode={return_code} ReturnMsg={return_msg}")

    svc_body = body.get("SvcBody") or {}
    rsp_msg: Any = svc_body.get("RspMsg")
    if isinstance(rsp_msg, str):
        try:
            return json.loads(rsp_msg)
        except json.JSONDecodeError:
            return rsp_msg
    return rsp_msg or {}


def parse_inner_list(rsp_msg: Any) -> list:
    """
    list 元素若是字符串化 JSON（如 "{\\"address_id\\":1006,\\"addressname\\":\\"合肥\\"}"），
    再做一层 json.loads；否则原样返回。
    对文档示例中不规范 JSON（如 typename 值未带引号）做正则容错。
    """
    if not isinstance(rsp_msg, dict):
        return []
    raw = rsp_msg.get("list") or []
    parsed: list = []
    for item in raw:
        if isinstance(item, str):
            stripped = item.strip()
            if stripped.startswith("{") or stripped.startswith("["):
                try:
                    parsed.append(json.loads(stripped))
                    continue
                except json.JSONDecodeError:
                    try:
                        fixed = re.sub(r":\s*([0-9]{4}-[0-9]{2}-[0-9]{2})", r':"\1"', stripped)
                        parsed.append(json.loads(fixed))
                        continue
                    except Exception:
                        pass
            parsed.append(item)
        else:
            parsed.append(item)
    return parsed
