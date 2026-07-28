"""
本地工具注册中心

按"意图 → skill → local_tools"链路驱动 Toolkit 注册。
skill-config.yml 的 local_tools 字段写下面 KEY 字符串，
one_agent.py 在请求期把命中 skill 的 local_tools 集合传入 register_many()。

新增本地工具的步骤：
1. 在 local_tools/ 下实现 register_xxx_tools(toolkit, ...)
2. 在下面 _REGISTRY 加一行 wrapper：unpack ctx → 调用 register 函数
3. 在 skill-config.yml 对应 skill 的 local_tools 里加 KEY
"""
from typing import Any, Callable, Dict, Iterable

from agentscope.tool import Toolkit
from src.tools.local_tools.format_card_tools import register_format_card_tools
from src.tools.local_tools.app_navigation_tools import register_app_navigation_tools
from src.tools.local_tools.document_format_conversion_tools import register_format_conversion_tools
from src.tools.local_tools.employee_info_tools import register_employee_info_tools

from src.tools.local_tools.dining_tools import (
    register_dining_application_tools,
    register_dining_progress_query_tools,
    register_dining_approval_tools,
    register_dining_qrcode_tools,
)
from src.tools.local_tools.document_content_extra_tools import register_content_extra_tools
from src.tools.local_tools.long_content_extra_tools import register_long_content_extra_tools
from src.tools.local_tools.document_transfer_tools import register_document_tools
from src.tools.local_tools.file_extraction_tools import register_extraction_tools
from src.tools.local_tools.format_summary_to_image_card import register_format_summary_to_image_card_tools
from src.tools.local_tools.knowledge_base_tools import register_knowledge_base_tools
from src.tools.local_tools.meetingroom_tools import (
    register_meetingroom_booking_tools,
    register_meetingroom_search_tools,
    register_meetingroom_modify_tools,
    register_meetingroom_cancel_tools
)

from src.tools.local_tools.qa_generation_tools import register_qa_generation_tools
from src.tools.local_tools.schedule_tools import (
    register_schedule_booking_tools,
    register_schedule_modify_tools,
    register_schedule_cancel_tools

)
from src.tools.local_tools.text_to_image_tools import register_texttoimage_base_tools
from src.tools.local_tools.image_to_image_tools import register_imagetoimage_base_tools
from src.tools.local_tools.translation_text_tools import register_translation_base_tools
from src.tools.local_tools.ipmp_demand_tools import register_ipmp_demand_tools
from src.tools.local_tools.analyze_image_tools import register_analyze_image_tools
from src.tools.local_tools.ocr_image_tools import register_ocr_image_tools
from src.tools.local_tools.leave_tools import (register_leave_application_tools,register_leave_approval_tools,register_leave_history_tools)
from src.tools.local_tools.format_navigate_ppt_card import register_format_navigate_ppt_card_tools
from src.tools.local_tools.org_info_tools import register_org_info_tools
from src.tools.local_tools.conf_image_generation_tools import register_conf_image_generation_base_tools
from src.tools.local_tools.conf_agenda_inquiry import register_conf_agenda_inquiry_base_tools
#注册时间转换工具
from src.tools.local_tools.time_conversion_tools import register_time_conversion_tools
from src.tools.local_tools import register_good_news_generate_tools
from src.tools.local_tools.meeting_minutes_tools import register_meeting_minutes_tools
#注册PANDA_AGENT工具
from src.tools.local_tools.panda_agent_tools import (
    register_panda_agent_health_check_tool,
    register_panda_agent_submit_task_tool,
    register_panda_agent_query_task_tool,
    register_panda_agent_upload_file_tool,
    register_panda_agent_batch_upload_file_tool,
    register_panda_agent_download_file_tool,
    register_panda_agent_cancel_task_tool,
    register_panda_agent_query_approval_tool,
    register_panda_agent_approve_decision_tool
)
#注册小龙虾的fetch_upload_run工具
from src.tools.local_tools.panda_agent_app_tools import register_fetch_push_run_tool
#注册服务号工具
from src.tools.local_tools.public_account_service_tools import (
    register_get_pub_id_tool,
    register_get_pub_content_tool,
    register_submit_pub_account_summary_tool
)
from src.tools.local_tools.document_download_tools import register_document_download_tools

from src.tools.local_tools.group_msg_tools import register_group_msg_tools
from src.tools.local_tools.todo_tools import register_todo_create_tools,register_todo_query_tools,register_todo_update_tools
from src.tools.local_tools.todo_tools import register_todo_query_for_summary_tools
from src.tools.local_tools.todo_summary_tools import register_timestamp_pair_tool
from src.tools.local_tools.time_extract_tools import register_tools
from src.tools.local_tools.travel_tools import register_travel_tools
from src.tools.local_tools.profile_update_tool import register_profile_update_tool
from src.tools.local_tools.profile_view_tool import register_profile_view_tool
from src.tools.local_tools.rpa_tools import register_rpa_tools
from src.tools.local_tools.user_id_encryption_tools import register_user_id_encryption_tools
from src.tools.local_tools.financial_report_tools import register_financial_report_tools
from src.tools.local_tools.storage_industry_report_tools import (
    register_storage_industry_report_tools,
)

RegisterFunc = Callable[[Toolkit, Dict[str, Any]], None]


_REGISTRY: Dict[str, RegisterFunc] = {
    "app_navigation": lambda tk, ctx: register_app_navigation_tools(tk),
    "format_card": lambda tk, ctx: register_format_card_tools(tk),
    "document_format_conversion": lambda tk, ctx: register_format_conversion_tools(tk),
    "employee_info": lambda tk, ctx: register_employee_info_tools(tk, employee_no=ctx["employee_no"]),
    "knowledge_base": lambda tk, ctx: register_knowledge_base_tools(tk),
    "document_transfer": lambda tk, ctx: register_document_tools(tk, employee_no=ctx["employee_no"]),
    "translation_text": lambda tk, ctx: register_translation_base_tools(tk),
    "text_to_image": lambda tk, ctx: register_texttoimage_base_tools(tk,employee_no=ctx["employee_no"]),
    "image_to_image": lambda tk, ctx: register_imagetoimage_base_tools(tk,employee_no=ctx["employee_no"]),
    "meetingroom_booking": lambda tk, ctx: register_meetingroom_booking_tools(tk, employee_no=ctx["employee_no"]),
    "meetingroom_search": lambda tk, ctx: register_meetingroom_search_tools(tk, employee_no=ctx["employee_no"]),
    "meetingroom_modify": lambda tk, ctx: register_meetingroom_modify_tools(tk, employee_no=ctx["employee_no"]),
    "meetingroom_cancel": lambda tk, ctx: register_meetingroom_cancel_tools(tk, employee_no=ctx["employee_no"]),
    "schedule_booking": lambda tk, ctx: register_schedule_booking_tools(tk, employee_no=ctx["employee_no"]),
    "schedule_modify": lambda tk, ctx: register_schedule_modify_tools(tk, employee_no=ctx["employee_no"]),
    "schedule_cancel": lambda tk, ctx: register_schedule_cancel_tools(tk, employee_no=ctx["employee_no"]),
    "dining_application": lambda tk, ctx: register_dining_application_tools(
        tk,
        employee_no=ctx["employee_no"],
        user_id=ctx["user_id"],
        session_id=ctx["session_id"],
    ),
    "dining_progress_query": lambda tk, ctx: register_dining_progress_query_tools(
        tk, employee_no=ctx["employee_no"],
    ),
    "dining_approval": lambda tk, ctx: register_dining_approval_tools(
        tk, employee_no=ctx["employee_no"],
    ),
    "dining_qrcode": lambda tk, ctx: register_dining_qrcode_tools(tk),
    "document_content_extra": lambda tk, ctx: register_content_extra_tools(tk, ctx["employee_no"]),
    "long_content_extra": lambda tk, ctx: register_long_content_extra_tools(tk, ctx["employee_no"]),
    "qa_generation": lambda tk, ctx: register_qa_generation_tools(tk),
    "file_extraction": lambda tk, ctx: register_extraction_tools(tk, employee_no=ctx["employee_no"]),
    "ipmp_demand": lambda tk, ctx: register_ipmp_demand_tools(tk, employee_no=ctx["employee_no"]),
    "travel": lambda tk, ctx: register_travel_tools(tk, employee_no=ctx["employee_no"]),
    "ocr_image": lambda tk, ctx: register_ocr_image_tools(tk),
    "leave_application": lambda tk, ctx: register_leave_application_tools(tk, employee_no=ctx["employee_no"]),
    "leave_approval": lambda tk, ctx: register_leave_approval_tools(tk, employee_no=ctx["employee_no"]),
    "leave_history": lambda tk, ctx: register_leave_history_tools(tk, employee_no=ctx["employee_no"]),
    "time_conversion": lambda tk, ctx: register_time_conversion_tools(tk),
    "group_msg": lambda tk, ctx: register_group_msg_tools(tk, employee_no=ctx["employee_no"]),
    "generate_good_news": lambda tk, ctx: register_good_news_generate_tools(tk),
    "analyze_image": lambda tk, ctx: register_analyze_image_tools(tk),
    "meeting_minutes": lambda tk, ctx: register_meeting_minutes_tools(tk),
    "todo_create": lambda tk, ctx: register_todo_create_tools(tk, employee_no=ctx["employee_no"]),
    "todo_query": lambda tk, ctx: register_todo_query_tools(tk, employee_no=ctx["employee_no"]),
    "todo_query_for_summary": lambda tk, ctx: register_todo_query_for_summary_tools(tk, employee_no=ctx["employee_no"]),
    "generate_timestamp_pair_tool": lambda tk, ctx: register_timestamp_pair_tool(tk),
    "rpa_management": lambda tk, ctx: register_rpa_tools(tk, employee_no=ctx["employee_no"]),
    "todo_update": lambda tk, ctx: register_todo_update_tools(tk, employee_no=ctx["employee_no"]),
    "time_extract_tools": lambda tk, ctx: register_tools(tk),
    "format_navigate_ppt_card": lambda tk, ctx: register_format_navigate_ppt_card_tools(tk, employee_no=ctx["employee_no"]),
    "user_id_encryption": lambda tk, ctx: register_user_id_encryption_tools(tk),
    "org_info": lambda tk, ctx: register_org_info_tools(
        tk, employee_no=ctx["employee_no"]
    ),
    "update_user_profile": lambda tk, ctx: register_profile_update_tool(
        tk,
        user_id=ctx["user_id"],
        session_id=ctx["session_id"],
    ),
    "view_user_profile": lambda tk, ctx: register_profile_view_tool(
        tk,
        user_id=ctx["user_id"],
        session_id=ctx["session_id"],
    ),
    "panda_agent_health_check": lambda tk, ctx: register_panda_agent_health_check_tool(
        tk
    ),
    "panda_agent_submit_task": lambda tk, ctx: register_panda_agent_submit_task_tool(
        tk,
        default_user_id=ctx["employee_no"]
    ),
    "panda_agent_query_task": lambda tk, ctx: register_panda_agent_query_task_tool(
        tk,
        default_user_id=ctx["employee_no"]
    ),
    "panda_agent_upload_file": lambda tk, ctx: register_panda_agent_upload_file_tool(
        tk,
         default_user_id=ctx["employee_no"]
    ),
    "panda_agent_batch_upload_file": lambda tk, ctx: register_panda_agent_batch_upload_file_tool(
        tk,
        default_user_id=ctx["employee_no"]
    ),
    "panda_agent_download_file": lambda tk, ctx: register_panda_agent_download_file_tool(
        tk,
         default_user_id=ctx["employee_no"]
    ),
    "panda_agent_cancel_task": lambda tk, ctx: register_panda_agent_cancel_task_tool(
        tk,
         default_user_id=ctx["employee_no"]
    ),
    "panda_agent_query_approval": lambda tk, ctx: register_panda_agent_query_approval_tool(
        tk,
        default_user_id=ctx["employee_no"]
    ),
    "panda_agent_approve_decision": lambda tk, ctx: register_panda_agent_approve_decision_tool(
        tk,
        default_user_id=ctx["employee_no"]
    ),
    "fetch_push_run": lambda tk, ctx: register_fetch_push_run_tool(
        tk,
        default_user_id=ctx["employee_no"]
    ),
    "get_pub_id": lambda tk, ctx: register_get_pub_id_tool(
        tk,
        default_user_id=ctx["employee_no"]
        
    ),
    "submit_pub_account_summary": lambda tk, ctx: register_submit_pub_account_summary_tool(
        tk,
        default_user_id=ctx["employee_no"]
    ),
    "document_download": lambda tk, ctx: register_document_download_tools(tk),
    "format_navigate_ppt_card": lambda tk, ctx: register_format_navigate_ppt_card_tools(tk, employee_no=ctx["employee_no"]),
    "format_summary_to_image_card": lambda tk, ctx: register_format_summary_to_image_card_tools(tk),
    "conf_image_generation": lambda tk, ctx: register_conf_image_generation_base_tools(tk,default_user_id=ctx["employee_no"]),
    "conf_agenda_inquiry": lambda tk, ctx: register_conf_agenda_inquiry_base_tools(tk),
    "financial_report_recognition": lambda tk, ctx: register_financial_report_tools(
        tk,
        user_id=ctx["user_id"],
        session_id=ctx["session_id"],
    ),
    "storage_industry_report": lambda tk, ctx: register_storage_industry_report_tools(tk),
}


class LocalToolRegistry:
    """按 KEY 注册本地工具到 Toolkit。未知 KEY 直接抛 KeyError，让配置错误尽早暴露。"""

    @staticmethod
    def known_keys() -> Iterable[str]:
        return _REGISTRY.keys()

    @staticmethod
    def register(name: str, toolkit: Toolkit, ctx: Dict[str, Any]) -> None:
        if name not in _REGISTRY:
            raise KeyError(
                f"Unknown local tool key: {name!r}. "
                f"Known keys: {sorted(_REGISTRY.keys())}"
            )
        _REGISTRY[name](toolkit, ctx)

    @staticmethod
    def register_many(names: Iterable[str], toolkit: Toolkit, ctx: Dict[str, Any]) -> None:
        for name in names:
            LocalToolRegistry.register(name, toolkit, ctx)
