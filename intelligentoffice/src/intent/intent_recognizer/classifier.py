from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from .models import IntentNode, IntentRelation, SwitchSignal, SwitchType, UserContext
from .taxonomy import DEFAULT_TAXONOMY, IntentTaxonomy
from ...app.config import settings

logger = logging.getLogger(__name__)


@dataclass
class ClassifiedIntentResult:
    """意图分类结果，供上游构建 IntentTree 使用。"""

    nodes: List[IntentNode]
    switch_signal: Optional[SwitchSignal]
    #: 主意图类型（active_path 最后节点的 type）
    primary_intent_type: str = "GENERAL_ADVICE"
    #: 是否使用了兜底意图
    is_fallback: bool = False


# ═══════════════════════════════════════════════════════════════════════════════
# LLM 意图识别 Prompt
# ═══════════════════════════════════════════════════════════════════════════════


_INTENT_CLASSIFICATION_PROMPT = """你是智能办公领域意图识别专家。请分析用户的输入，判断其意图类型。

## 可用的意图类型列表：
{intent_list}

## 意图选择指南：

### 1. 关键词匹配优先
- 同时包含"申请进度/审核进度/审核状态/申请状态/申请记录/我的申请/查申请/看申请/进度查询/就餐进度"和"晚餐/晚饭/就餐"→ ADMIN_OFFICE.SMART_DINING.PROGRESS_QUERY (就餐申请进度查询)
- 同时包含"二维码/刷码/扫码/就餐码"和"晚餐/晚饭/午餐/午饭/就餐"→ ADMIN_OFFICE.SMART_DINING.QRCODE (就餐二维码展示)
- 同时包含"审批/待审批/待批"和"晚餐/晚饭/就餐"→ ADMIN_OFFICE.SMART_DINING.APPROVAL (就餐审批)
- 包含"基于这份文档(这段内容)扩写/续写/改写成/润色/生成QA/背题/背题模式/根据文档/生成摘要/总结"→ BASIC_OFFICE.DOCUMENT_ASSISTANT (文档智能助手)
- 包含"晚餐/晚饭/申请晚餐/订晚餐/订晚饭/就餐申请/餐补/订饭/吃饭/申请就餐"→ ADMIN_OFFICE.SMART_DINING.DINNER (晚餐申请)
- 包含"请假/年休假/年假/休假/请假申请/我要请假"→ ADMIN_OFFICE.LEAVE_APPLICATION (请假申请)
- 包含"请假审批/批假/请假审批列表/审批请假"→ ADMIN_OFFICE.LEAVE_APPROVAL (请假审批)
- 包含"请假进度/请假历史/请假查询/请假审批了吗"→ ADMIN_OFFICE.LEAVE_HISTORY (请假历史查询)
- 包含"校对/内容校对/文档校对"→ BASIC_OFFICE.DOCUMENT_CHECKING(智能文档内容校对)
- 包含"预定会议室/订会议室/预定线下会议/预定会议/开会"→ BASIC_OFFICE.SMART_MEETING (会议室预定)
- 包含"预约日程/预约Call浦日程/线上会议/创建会议"→ BASIC_OFFICE.SCHEDULE_BOOKING (日程预约)
- 包含"查询日程/修改日程"→ BASIC_OFFICE.SCHEDULE_MODIFY (日程查询与修改)
- 包含"查询日程/取消日程"→ BASIC_OFFICE.SCHEDULE_CANCEL (日程取消)
- 包含"查历史会议/查看会议记录/查询会议记录/查询历史会议/查一下我开的会议/查询我的会议记录/查看我的历史会议/查询已开智能记录的会议/查询开启会议记录的会/查询开启录制的会议/选择会议生成纪要"→ BASIC_OFFICE.MEETING_MINUTES (会议纪要生成)
- 包含"格式转化/转化/转换/目标格式"→ BASIC_OFFICE.FORMAT_CONVERSION (文档格式转化)
- 用户明确表达要生成、整理、撰写会议纪要：动作词：生成、整理、撰写、输出、制作、创建会议纪要/会议记录/会议记录。目标词：会议纪要、会议记录、开会、会议内容→ BASIC_OFFICE.MEETING_MINUTES (会议纪要生成)
- 用户明确表达要打开、启动、进入某个应用：动作词：打开、启动、运行、进入、登入、登录、进、上、起、跳转到、切换到、转去、切到、去往、前往、进到、点开。目标词：具体应用名称（一卡通、HR门户、邮件、驾驶舱、i-CRM、OA、差旅系统、运营一网通、办公低码平台、财务报销系统、安全生产、见证、零售E战、对公业务延伸服务、企业信贷系统、智慧运维、内部电子商城、郑call浦、浦银定价、头寸预报、法规数字一体化、客诉工单处理、财务集约化、罗盘、浦银理财、智慧办公、线上签、卡中心经营一览、天机、一体化平台等）→ BASIC_OFFICE.SMART_NAVIGATION (系统功能导航)
- 用户明确表达要制作PPT、创建PPT、做演示文稿：动作词：制作、做、创建、生成、打开。目标词：PPT、演示文稿、演示、幻灯片。→ BASIC_OFFICE.NAVIGATE_PPT (导航PPT)
- 包含"生成喜报/销售喜报/喜报"→ BASIC_OFFICE.GOOD_NEWS_GENERATE (喜报生成)
- 包含"新建待办/待办创建/提醒待办/用户表达什么时间点要干什么事情或者提醒他干什么事情"→ TODO_ASSISTANT.TODO_CREATE(待办秘书-待办任务创建)
- 包含"查询待办/查询今日待办/完成待办/用户表达查询他需要干的事情或者查询什么事情/用户表达他什么事项完成了/修改什么事项状态为已完成"→ TODO_ASSISTANT.TODO_MANAGE(待办秘书-待办任务管理)
- 包含"今天的日报/本周的周报/昨天的日报"→ TODO_ASSISTANT.TODO_SUMMARY(待办秘书-工作报告生成)
- "查询 RPA / 我有哪些 RPA / 列出 RPA /凡是含rpa(任意大小写)且语义是列出/查看/有哪些"→ BASIC_OFFICE.RPA.QUERY (查询 RPA 应用)
- "帮我执行 X RPA / 运行 X / 跑 X / 启动 X / 帮我执行 X rpa / 跑 X RPA / 运行 X 应用 / 启动 X/ 短回复的上下文识别1、 2 、 3 、 第1个 、 序号 2 、 第 N 个/确认词/否定词"（X 是处理过程名称）→ BASIC_OFFICE.RPA.EXECUTE (执行 RPA 应用)
- "查 RPA 状态 / RPA 跑得怎么样 / 近三天的 RPA / 查rpa状态 / 看下rpa跑得如何 / 查询rpa运行情况"→ BASIC_OFFICE.RPA.STATUS (查询 RPA 运行状态)
- 包含"申请出差/新建出差申请/要出差/出差日期修改"等同义词→ ADMIN_OFFICE.TRAVELA_APPLY (出差申请)
- 包含"我申请了哪些出差/查询我的出差申请单/查询下我的差旅申请进度"等同义词→ ADMIN_OFFICE.TRAVELA_APPLY_QUERY (出差申请查询)
- 包含"查询待审批出差/我需要审批哪些出差"等同义词→ ADMIN_OFFICE.TRAVEL_PENDING_APPROVAL_QUERY (待审批出差查询)
- 包含"修改会议室/修改线下会议"→BASIC_OFFICE.MEETINGROOM_MODIFY(会议室修改)
- 包含"取消会议室/取消线下会议"→BASIC_OFFICE.MEETINGROOM_CANCEL(会议室取消)
- 包含"查询会议室/查询可用会议室/空闲会议室"→BASIC_OFFICE.MEETINGROOM_SEARCH(会议室查询)
- 包含"翻译/翻译文档/翻译图片内容"→ BASE.TRANSLATION_TEXT(智能翻译)
- 包含"给我生成一张图片/生成图片"→ BASE.TEXT_TO_IMAGE(文生图)
- 包含"练习打分/学思练/打分/背题/背题模式"→BASIC_OFFICE.ASSIGN_AND_SCORE (出题与评分)
- 包含"OCR识别/文字提取/图片文字识别"→ BASIC_OFFICE.OCR_IMAGE (OCR图片文字识别)
- 包含"图生图/编辑图片/更换背景"→ BASE.IMAGE_TO_IMAGE (图生图)
- 同时包含「我的/给我」与「画像/偏好/常用/默认/写作风格」并伴有「是什么/有哪些/查一下/看一下/看看/告诉我」→ ADMIN_OFFICE.PROFILE_MANAGEMENT (用户画像查看)
- 包含「修改画像/更新画像/改我的偏好/更新我的偏好/设置我的偏好/把我的xx改为/以后默认/以后我请假默认/常用代理人改为/常用代理人是/记住我」→ ADMIN_OFFICE.PROFILE_MANAGEMENT (用户画像修改)
- 包含"帮我按照HR照片生成个人专属的【XX】风格Q版头像与数智化转型培训的议程卡片"→ BASE.CONF_IMAGE_GENERATION(头像生成)
- 包含"帮我查看今日数智化转型培训的议程卡片"→ BASE.CONF_AGENDA_INQUIRY(议程卡片查询)

### 2. 闲聊 (CHAT)
- 问候语："你好"、"早上好"、"晚上好"
- 感谢语："谢谢"、"感谢"
- 结束语："再见"、"拜拜"
- 无明确金融业务诉求的对话

**重要：在多轮对话中，如果用户是对上一轮业务确认问题的简短回复（如"需要"、"不需要"、"好的"、"是的"等），这属于上一轮业务意图的延续。例如：上一轮问"是否需要生成图文"，用户回答"需要"，应判定为 BASIC_OFFICE.MEETING_MINUTES_IMAGE。**

**【前缀过滤规则】当用户输入包含以下前缀时，必须先去掉前缀再分析实际意图：**
- "给我生成会议纪要"
- "给我按模板生成会议纪要"
- "给我按行办会模板生成会议纪要"
- "生成会议纪要"
- "按模板生成会议纪要"
- "按行办会模板生成会议纪要"
**过滤方法：去掉前缀后，如果剩余内容是简短肯定回复（"需要"、"要"、"好的"、"可以"、"是的"），且上下文有会议纪要，则判定为 MEETING_MINUTES_IMAGE。**

**【会议纪要图片生成意图判断】当用户输入仅为简短肯定回复（"需要"、"要"、"好的"、"可以"、"是的"）且当前对话上下文中已存在会议纪要内容时，应判定为 BASIC_OFFICE.MEETING_MINUTES_IMAGE（会议纪要生图），而非 BASIC_OFFICE.MEETING_MINUTES（会议纪要生成）。例如：用户说"需要"，上下文有会议纪要 → 匹配 MEETING_MINUTES_IMAGE。**

### 3. 知识问答 (BASE.KNOWLEDGE_QA)
- 概念解释："什么是浦闪贷"、"普惠金融"、"浦发XX是什么"
- 术语查询："XX是什么意思"、"解释一下XX"
- 银行业务知识问题
- 注意：如果问题是关于"负责人/接口人"的身份查询，即使包含"是...谁"，也应归类为"以事找人"

### 4. 以事找人 (BASE.EMPLOYEE_FIND)
- 包含"负责人"、"接口人"、"系统负责人"、"XX负责人是谁"、"谁负责"、"谁是XX负责人"等关键词，且在询问某个人员身份
- 注意：与知识问答的区别在于——是否在找一个具体的负责人/接口人

### 5. IPMP需求进度查询 (ADMIN_OFFICE.IPMP_DEMAND_QUERY)
- 包含"需求进度"、"需求统计"、"需求书"、"需求提交记录"、"查询需求"、"查需求"、"需求查询"、"查询我本周提交的需求"、"查询我上周提交的需求"、"查询我上月提交的需求"、"查询我上季度提交的需求"、"查询刘晔晖的需求"、"查询**的需求进度"、"查询**需求进度"、"需求概况/统计"等关键词
- 注意：与就餐审批的区别在于——是否在查询IPMP系统中的需求信息

### 6. 智能翻译 (BASE.TRANSLATION_TEXT)
- 翻译类型："翻译文档链接"、"翻译图片链接"、"翻译纯文本内容"

### 7. 会议室预定 (BASIC_OFFICE.SMART_MEETING)
- 包含"预定会议室"、"创建会议室"、"预定XXX楼XX会议室"、“修改时间”、“修改地点/时间延长XX”等关键词，明确表达出预定会议室的意愿
- 包含"开会/创建会议/预定会议"且有会议地点或者会议室等具体地点参数。
- 注意：如果问题是关于“查询会议室/空闲会议室”，应归类为“会议室查询”。
- 注意：如果上轮输出有权限的会议地点，接续为序号/会议地点 时仍触发此意图。
- 注意：如果上轮输出为会议室预定卡片，接续为修改.../时间延长.../换个会议室/XX换成XXX/修改地点为XX会议室/标题改为XX 时为上一轮对话的延续，仍触发此意图。

### 8. 会议室查询 (BASIC_OFFICE.MEETINGROOM_SEARCH)
- 包含"查询会议室"、"查询空闲会议室"、"看下XXX楼XX会议室是否空闲"等关键词，明确表达出预定会议室的意愿
- 注意：如果问题是关于“预定会议室”，应归类为“智能办会”。

### 9. 日程预约 (BASIC_OFFICE.SCHEDULE_BOOKING)
- 包含"预约日程/预约Call浦日程/线上会议/修改时间为XX到XX/修改标题/修改地点/时间延长XX"等关键词，明确表达出预约日程的意愿。
- 包含"开会/创建会议/预定会议"且不含会议地点/会议室等具体地点参数。
- 注意：如果上轮输出为日程卡片，接续为修改.../时间延长.../XX换成XXX/标题改为XX 时仍触发此意图。
- 注意：如果问题是关于"XXX时间要XXXX"且表述里没有"日程/会议"关键词，应归类为"待办创建"。

**日程和会议室预定规则划分**：
| 规则 | 用户输入示例 | 触发意图 |
|--------------|--------------|----------|
|明确说明"预定会议室/线下会议"|帮我预定一个会议室/帮我预定一个线下会议|会议室预定（7）|
|明确说明"预定日程/线上会议/Call浦日程"|帮我预约一个日程/帮我预约Call浦会议|日程预约（9）|
|表达"开会/预定会议"且含有会议地点或者会议室等具体地点参数|我要和张三在9楼1号会议室开会|会议室预定（7）|
|表达"开会/预定会议"且不含会议地点或者会议室等具体地点参数|我要和张三开会|日程预约（9）|

### 10. 待办创建 (TODO_ASSISTANT.TODO_CREATE)
- 包含"新建待办/待办创建/提醒待办/用户表达什么时间点要干什么事情或者提醒他干什么事情"等关键词，明确表达出创建待办的意愿，且不包含日程字样。
- 注意：如果上轮输出为其他意图，接续为修改为待办/转成待办时触发此意图。

### 11. 完成创建 (TODO_ASSISTANT.TODO_MANAGE)
- 包含"完成待办/用户表达查询他需要干的事情或者已完成的事情表示查询/用户表达他什么事项完成了/修改什么状态为已完成"等关键词，明确表达出完成了某个待办事项。
- 注意：即使用户输出中没有待办字样，只要意图为完成某个事项，触发此意图，用于修改某项待办为已完成。

### 12. 部门信息查询（BASE.ORG_INFO_QUERY (组织信息查询)）
- 询问总行科技部或其下属处室/中心的系统数量、团队数量
- 询问行内某部门的人员数量

### 13. 日程查询与修改 (BASIC_OFFICE.SCHEDULE_MODIFY)
- 包含"查询日程/查询Call浦日程/查询线上会议/把刚才的日程延长....，标题修改/修改日程/延长日程"等关键词，明确表达出查询或修改日程的意愿。

### 14. 会议室修改(BASIC_OFFICE.MEETINGROOM_MODIFY)
- 包含"修改会议室/把刚才的预定的会议室时间延长....，标题修改/地点改为.../时间改为...."等关键词，明确表达出修改会议室的意愿。

**上下文接续规则（仅针对修改类）**：

| 上一轮上下文 | 用户输入示例 | 触发意图 |
|--------------|--------------|----------|
| 会议室预定卡片`<card>...</card> `| "修改时间"/"标题改为XX"/"时间延长"/"参会人添加XX"/"换个地点/楼层/会议室" | 会议室预定 (7) |
| 会议室预定结果（成功/失败） | 把刚才的会议室 "修改时间"/"标题改为XX"/"会议时间延长"/"参会人添加XX"/"换个地点/楼层/会议室" | 会议室修改 (14) |
| 日程预约卡片`<card>...</card> ` |  "修改时间"/"标题改为XX"/"时间延长"/"参会人添加XX" | 日程预约 (9) |
| 日程预约结果 |  把刚才的日程"修改时间"/"标题改为XX"/"时间延长"/"参会人添加XX" | 日程查询与修改 (13) |


### 15. 兜底
- 无法匹配任何意图→ GENERAL_ADVICE

## 输出格式（JSON）：
{{
    "intent_type": "意图类型，如 CHAT | BASE.KNOWLEDGE_QA | ADMIN_OFFICE.SMART_DINING.DINNER 等",
    "confidence": 0.95,
    "reason": "简要说明选择该意图的原因"
}}

## 对话历史（最近若干轮，按时间顺序，可能为空）：
{history}

## 用户输入：
{user_input}

请直接输出 JSON，不要包含其他内容。JSON中各字段的value中请务必不要使用单引号或双引号，避免后续JSON解析报错。
"""


# ═══════════════════════════════════════════════════════════════════════════════
# 意图定义加载
# ═══════════════════════════════════════════════════════════════════════════════

def load_intent_definitions(file_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """加载意图定义 JSON 文件

    Args:
        file_path: JSON 文件路径，默认使用内置路径

    Returns:
        意图定义列表
    """
    if file_path is None:
        # 默认使用 intent.config 中的路径
        try:
            from src.intent.config import DEFAULT_INTENT_DEFINITIONS_PATH
            file_path = DEFAULT_INTENT_DEFINITIONS_PATH
        except ImportError:
            # 回退到相对路径
            import os
            current_dir = os.path.dirname(os.path.abspath(__file__))
            file_path = os.path.join(current_dir, "..", "config", "intent_definitions.json")

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data.get("intents", [])
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"Failed to load intent definitions: {e}")
        return []


class LLMIntentClassifier:
    """基于 LLM 的意图分类器。

    使用大模型根据意图列表进行智能分类，替代规则匹配。
    从 JSON 文件加载意图定义，与策略配置保持一致。
    """

    def __init__(
        self,
        taxonomy: IntentTaxonomy | None = None,
        llm_client: Optional[Any] = None,
        intent_definitions_path: Optional[str] = None,
    ) -> None:
        self.taxonomy = taxonomy or DEFAULT_TAXONOMY
        self._client = llm_client
        self._enabled = False
        self._api_key: Optional[str] = None
        self._base_url: Optional[str] = None
        self._model: Optional[str] = None

        # 加载意图定义
        self._intent_definitions = load_intent_definitions(intent_definitions_path)

        # 初始化 LLM 客户端
        self._init_llm_client()

    def _init_llm_client(self) -> None:
        """初始化 LLM 客户端配置"""
        if self._client is not None:
            self._enabled = True
            return

        try:
            from src.app.config import settings
            if settings.LLM_PROVIDER == "dashscope" and settings.DASHSCOPE_API_KEY:
                self._api_key = settings.DASHSCOPE_API_KEY
                self._base_url = settings.DASHSCOPE_BASE_URL
                # 意图识别使用轻量级模型，避免使用推理模型（如 qwen3.5-plus）导致超时
                # qwen-turbo 更快且便宜，适合简单分类任务
                if "qwen3.5-plus" in settings.DASHSCOPE_MODEL:
                    self._model = "qwen-turbo"
                else:
                    self._model = settings.DASHSCOPE_MODEL
                self._enabled = True
            elif settings.LLM_PROVIDER == "openai" and settings.OPENAI_API_KEY:
                self._api_key = settings.OPENAI_API_KEY
                self._base_url = settings.OPENAI_BASE_URL
                self._model = settings.OPENAI_MODEL
                self._enabled = True
            else:
                raise NotImplementedError('LLM PROVIDER or API KEY not found')

        except Exception as exc:
            logger.warning("LLM intent classifier disabled: %s", exc)

    def _build_intent_list(self) -> str:
        """构建意图列表字符串，用于注入到 prompt 中

        优先使用从 JSON 文件加载的意图定义，如果加载失败则使用 taxonomy
        只输出核心意图，减少 prompt 长度，提高响应速度
        """
        lines = []

        # 优先使用 JSON 文件中的意图定义
        if self._intent_definitions:
            current_category = None
            for intent in self._intent_definitions:
                category = intent.get("category", "其他")
                intent_type = intent.get("intent_type", "")
                intent_name = intent.get("intent_name", "")

                # 只保留核心意图，跳过兜底和闲聊等低优先级意图
                if intent_type in ("GENERAL_ADVICE", "CHAT"):
                    continue

                if category != current_category:
                    lines.append(f"\n【{category}】")
                    current_category = category

                # 简化输出，只保留意图类型和名称
                lines.append(f"- {intent_type} ({intent_name})")
        else:
            # 回退到使用 taxonomy，只输出二级意图
            for intent_type, intent_def in self.taxonomy._intents_by_type.items():
                if intent_def.level == 2:
                    lines.append(f"- {intent_type}: {intent_def.name}")

        return "\n".join(lines)

    def _call_llm(self, prompt: str) -> str:
        """同步调用 LLM，返回文本"""
        import httpx

        # 这里直接将意图识别模型换成小参数量模型
        headers = {
            "Authorization": f"{settings.CLASSIFER_MODEL_API_KEY}",
            "Content-Type": "application/json",
        }
        payload = {
            # "model": self._model,
            "model": settings.CLASSIFER_MODEL_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "max_tokens": 512,
            "enable_thinking": False,
        }
        resp = httpx.post(
            f"{settings.CLASSIFER_MODEL_BASE_URL}/chat/completions",
            json=payload,
            headers=headers,
            # timeout=10.0,
            timeout=60.0
        )

        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        # 提取 JSON（防止模型输出 markdown code block）
        match = re.search(r'\{.*\}', content, re.DOTALL)
        return match.group(0) if match else content

    def classify(
        self,
        text: str,
        user_ctx: UserContext,
        entities: Optional[Dict[str, List]] = None,
        short_term_memory: Optional[List] = None,
    ) -> ClassifiedIntentResult:
        """
        使用 LLM 进行意图分类

        Args:
            text: 用户输入文本（改写后）
            user_ctx: 用户上下文
            entities: NER 识别结果
            short_term_memory: 最近若干轮历史消息（用于多轮续对话识别）
        """
        # 从 entities 提取 stock slots
        stock_slots = self._extract_stock_slots(entities)
        has_stock_entity = bool(stock_slots)

        # 首先检测用户输入，按新逻辑处理
        # 检测是否包含@Panda Agent标签
        panda_agent_pattern = r'@Panda\s?Agent|@PandaAgent|@panda\s?agent|@pandaagent|@PANDA\s?AGENT|@PANDAAGENT'
        if re.search(panda_agent_pattern, text, re.IGNORECASE):
                        # 使用大模型进一步判断Panda Agent的具体意图类型
            try:
                # 构建专门用于Panda Agent意图判断的prompt
                panda_intent_prompt = f"""你是智能办公领域意图识别专家。请分析用户的输入，判断其针对Panda Agent的具体意图类型。

## 可用的Panda Agent意图类型列表：
- PANDA_AGENT.PUBLIC_ACCOUNT_SUMMARY (服务号内容总结)
- PANDA_AGENT.NORMAL_TASK (PandaAgent通用任务)

## 判断指南：

### 1. 服务号总结意图
- 包含"总结xxx服务号"、"归纳xxx服务号"、"xxxx服务号内容摘要"、"xxxx服务号内容提要"等关键词
- 包含"公众号总结"、"服务号总结"等表述
- 明确要求对某个服务号内容进行总结或归纳

### 2. 通用任务意图
- 仅包含"@Panda Agent"标记，没有明确的服务号总结要求
- 一般性的问题或任务请求，比如"帮我查一下信息"、"帮我处理一下"等

## 对话历史（最近若干轮，按时间顺序，可能为空）：
{self._format_history(short_term_memory)}

## 用户输入：
{text}

请直接输出 JSON，不要包含其他内容。JSON中各字段的value中请务必不要使用单引号或双引号，避免后续JSON解析报错。
{{"intent_type": "意图类型，如 PANDA_AGENT.PUBLIC_ACCOUNT_SUMMARY | PANDA_AGENT.NORMAL_TASK", "reason": "简要说明选择该意图的原因"}}
"""

                # 调用大模型进行判断
                raw_response = self._call_llm(panda_intent_prompt)
                result = json.loads(raw_response)

                intent_type = result.get("intent_type", "PANDA_AGENT.NORMAL_TASK")
                reason = result.get("reason", "")

                # 构建 IntentNode
                node = IntentNode(
                    id=f"intent_{intent_type.lower().replace('.', '_')}",
                    type=intent_type,
                    slots={**stock_slots, "raw_text": text},
                    confidence=0.95,
                    relation=IntentRelation.SEQUENTIAL,
                )

                # 记录分类结果日志
                import logging
                logger = logging.getLogger(__name__)
                logger.info(
                    f"[PandaAgentIntentClassification] Result: intent_type={intent_type}, reason={reason}"
                )

                return ClassifiedIntentResult(
                    nodes=[node],
                    switch_signal=None,
                    primary_intent_type=intent_type,
                    is_fallback=False,
                )

            except Exception as e:
                # 如果大模型判断失败，使用默认的通用任务意图
                import logging
                logging.getLogger(__name__).warning(f"Panda Agent intent classification failed: {e}, using default NORMAL_TASK")
                node = IntentNode(
                    id="intent_panda_agent_normal_task",
                    type="PANDA_AGENT.NORMAL_TASK",
                    slots={**stock_slots, "raw_text": text},
                    confidence=0.8,
                    relation=IntentRelation.SEQUENTIAL,
                )
                return ClassifiedIntentResult(
                    nodes=[node],
                    switch_signal=None,
                    primary_intent_type="PANDA_AGENT.NORMAL_TASK",
                    is_fallback=False,
                )

        # 如果 LLM 不可用，回退到规则分类
        if not self._enabled:
            return self._fallback_classify(text, user_ctx, entities)

        try:
            # 前缀过滤：去掉会议纪要模块的前缀，只分析实际意图
            PREFIXES = [
                "给我生成会议纪要",
                "给我按模板生成会议纪要",
                "给我按行办会模板生成会议纪要",
                "生成会议纪要",
                "按模板生成会议纪要",
                "按行办会模板生成会议纪要",
            ]
            original_text = text
            for prefix in PREFIXES:
                if text.startswith(prefix):
                    text = text[len(prefix):].strip()
                    break

            # 构建 prompt
            intent_list = self._build_intent_list()
            prompt = _INTENT_CLASSIFICATION_PROMPT.format(
                intent_list=intent_list,
                history=self._format_history(short_term_memory),
                user_input=text,
            )
            print("意图提示词:" + prompt )

            # 记录 prompt 日志
            import logging
            logger = logging.getLogger(__name__)
            logger.info(f"[IntentClassification] Prompt:\n{'='*50}\n{prompt}\n{'='*50}")

            # 调用 LLM
            from datetime import datetime
            print("llm_intent_classify_start_time: >>>>>", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            raw_response = self._call_llm(prompt)
            print("llm_intent_classify_end_time: >>>>>", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

            # 记录 response 日志
            logger.info(f"[IntentClassification] LLM Response: {raw_response}")
            print("RAW >>>" + raw_response)

            result = json.loads(raw_response)

            intent_type = result.get("intent_type", "GENERAL_ADVICE")
            confidence = float(result.get("confidence", 0.8))

            # 构建 IntentNode
            node = IntentNode(
                id=f"intent_{intent_type.lower().replace('.', '_')}",
                type=intent_type,
                slots={**stock_slots, "raw_text": original_text},
                confidence=confidence,
                relation=IntentRelation.SEQUENTIAL,
            )

            # 记录分类结果日志
            reason = result.get("reason", "")
            logger.info(
                f"[IntentClassification] Result: intent_type={intent_type}, "
                f"confidence={confidence}, reason={reason}"
            )

            return ClassifiedIntentResult(
                nodes=[node],
                switch_signal=None,
                primary_intent_type=intent_type,
                is_fallback=(intent_type == "GENERAL_ADVICE"),
            )

        except Exception as e:
            # LLM 失败时回退到规则分类
            import logging
            logging.getLogger(__name__).warning(f"LLM intent classification failed: {str(e)}, falling back to rule-based")
            return self._fallback_classify(text, user_ctx, entities)

    # 办公场景关键词（与 _INTENT_CLASSIFICATION_PROMPT 中"关键词匹配优先"段落对齐）。
    # LLM 调用失败时，需要在本地按这两类关键词救济，避免无差别钉死到 DIAGNOSIS.COMPREHENSIVE。
    _OFFICE_FALLBACK_KW: List[tuple] = [
        (
            "ADMIN_OFFICE.SMART_DINING",
            (
                "晚餐", "晚饭", "申请晚餐", "订晚餐", "订晚饭",
                "就餐申请", "餐补", "订饭", "吃饭", "申请就餐",
            ),
        ),
        (
            "BASIC_OFFICE.SMART_MEETING",
            ("会议室", "预定会议室", "订会议室", "开会"),
        ),
        (
            "DOCUMENT_CONTENT_CREATION",
            ("基于这份文档写", "扩写", "续写", "改写成"),
        ),
        (
            "ADMIN_OFFICE.LEAVE_APPLICATION",
            ("请假","年休假","年假","休假","请假申请","我要请假"),
        ),(
            "ADMIN_OFFICE.LEAVE_APPROVAL",
            ("请假审批","批假","请假审批"),
        ),(
            "ADMIN_OFFICE.LEAVE_HISTORY",
            ("请假进度","请假历史","请假查询","查询请假")
        ),
        (
            "BASIC_OFFICE.DOCUMENT_ASSISTANT",
            ("润色", "扩写", "续写", "改写","生成QA","生成摘要","基于文档进行问答")
        ),
        (
            "BASIC_OFFICE.SCHEDULE_BOOKING",
         ("预约日程", "线上会议", "Call浦会议", "预约Call浦日程"),
        ),
        ("BASIC_OFFICE.SCHEDULE_MODIFY",
         ("查询日程", "修改日程"),
        ),
        ("BASIC_OFFICE.MEETING_MINUTES",
         ("查历史会议", "查看会议记录", "查询会议记录", "查询历史会议",
          "查一下我开的会议", "查询我的会议记录", "查看我的历史会议",
          "查询已开智能记录的会议", "查询开启会议记录的会", "查询开启录制的会议",
          "选择会议生成纪要", "查历史日程"),
        ),
        ("BASIC_OFFICE.MEETING_MINUTES_IMAGE",
         ("需要", "要", "好的", "生成图片", "生成", "可以", "是的"),
        ),
        ("BASIC_OFFICE.SCHEDULE_CANCEL",
         ("取消日程","取消线上会议"),
         ),
        (
            "ADMIN_OFFICE.IPMP_DEMAND_QUERY",
            (
                "需求进度", "需求统计", "需求书", "需求提交记录",
                "查询需求", "查需求", "需求查询",
                "查询我本周提交的需求", "查询我上周提交的需求",
                "查询我上月提交的需求", "查询我上季度提交的需求",
                "查询刘晔晖的需求", "需求概况", "需求统计",
            ),
        ),
        ("BASIC_OFFICE.OCR_IMAGE",
         ("帮我识别这张图片中的文字", "提取图片里的文字内容", "读取这张图片上的文字", "OCR识别一下这个截图"),
        ),
        ("TODO_ASSISTANT.TODO_CREATE",
         ("创建待办", "新增待办", "添加待办"),
         ),
        ("TODO_ASSISTANT.TODO_MANAGE",
         ("查询待办", "完成待办状态", "完成待办"),
        ),
        ("ADMIN_OFFICE.TRAVELA_APPLY",
         ("申请出差", "要出差", "新建出差申请", "去出差"),
         ),
        ("ADMIN_OFFICE.TRAVELA_APPLY_QUERY",
         ("查询我的出差", "我申请了哪些出差", "查询下我的差旅申请进度"),
         ),
        ("ADMIN_OFFICE.TRAVEL_PENDING_APPROVAL_QUERY",
         ("查询待审批出差", "我需要审批哪些出差", "我有哪些要审批的出差单"),
         ),
        ("BASIC_OFFICE.MEETINGROOM_MODIFY",
         ("修改会议室信息"),
         ),
        ("BASIC_OFFICE.MEETINGROOM_CANCEL",
         ("取消会议室"),
         ),
        ("BASIC_OFFICE.MEETINGROOM_SEARCH",
         ("查询会议室","查询空闲会议室"),
         ),
        ("BASE.TRANSLATION_TEXT",
         ("翻译", "翻译文档链接", "翻译图片内容"),
        ),
        ("BASE.TEXT_TO_IMAGE",
         ("生成图片", "生成一张图片"),
        ),
        ("BASE.IMAGE_TO_IMAGE",
        ("编辑图片", "更换图片背景", "修改图片"),
        ),
        (
            "BASE.ORG_INFO_QUERY",
            (
                "多少人", "几个人", "人数", "团队数量", "系统数量", "多少个团队", "多少个系统", "部门人数", "系统", "团队",
            ),
        ),
        ("ADMIN_OFFICE.PROFILE_MANAGEMENT",
         (
             # 修改类：只用「画像更新」语义强相关的 anchor 词，避免误劫持「修改会议室预定 / 改请假代理人填李四」等业务流程
             "修改画像", "更新画像",
             "改我的偏好", "更新我的偏好", "设置我的偏好",
             "默认代理人是", "常用代理人改为", "常用代理人是",
             "以后默认", "以后我请假默认", "以后我",
             "记住我",
             # 查看类：必须是「我的 + 画像/偏好/常用/具体偏好字段名」复合 anchor，避免误吃「查询请假/查询会议室」等业务查询
             "我的画像", "查一下我的画像", "看一下我的画像", "看看我的画像",
             "我的偏好", "查一下我的偏好", "查询我的偏好",
             "我的常用", "我设置过的", "我之前设过", "我以前设过",
             "我的偏好就餐地点", "我的偏好交通方式",
             "我的常用代理人", "我的常用请假类型",
             "我的常用会议室", "我的写作风格",
         ),
        ),
    ]

    def _fallback_classify(
        self,
        text: str,
        user_ctx: UserContext,
        entities: Optional[Dict[str, List]] = None,
    ) -> ClassifiedIntentResult:
        """LLM 失败时的回退规则分类。

        先按办公场景关键词救济（晚餐 / 会议室），命中即视为成功识别；
        否则保留原"默认综合分析"行为。
        """
        stock_slots = self._extract_stock_slots(entities)
        has_stock_entity = bool(stock_slots)
        tl = text.lower()

        # ① 办公场景关键词救济（LLM prompt 已定义这两类，LLM 不可用时本地兜底）
        for intent_type, keywords in self._OFFICE_FALLBACK_KW:
            if any(k in text for k in keywords):
                node = IntentNode(
                    id=f"intent_{intent_type.lower().replace('.', '_')}_fallback",
                    type=intent_type,
                    slots={**stock_slots, "raw_text": text},
                    confidence=0.85,
                    relation=IntentRelation.SEQUENTIAL,
                )
                return ClassifiedIntentResult(
                    nodes=[node],
                    switch_signal=None,
                    primary_intent_type=intent_type,
                    is_fallback=False,
                )
        # if self._match(tl, self._CHAT_KW):
        #     intent_type = "CHAT"
        #     confidence = 0.9
        # elif self._match(tl, self._KNOWLEDGE_QA_KW):
        #     intent_type = "BASE.KNOWLEDGE_QA"
        #     confidence = 0.85
        # else:
        #     intent_type = "GENERAL_ADVICE"
        #     confidence = 0.5

        node = IntentNode(
                    id=f"intent_{intent_type.lower().replace('.', '_')}_fallback",
            type=intent_type,
            slots={**stock_slots, "raw_text": text},
            confidence=confidence,
            relation=IntentRelation.SEQUENTIAL,
        )

        return ClassifiedIntentResult(
            nodes=[node],
            switch_signal=None,
            primary_intent_type=intent_type,
            is_fallback=True,
        )

    _CHAT_KW = [
        "你好", "您好", "早上好", "晚上好", "晚安", "谢谢", "感谢", "再见", "拜拜",
        "嗨", "嘿", "在吗", "在不在", "帮忙", "问一下"
    ]

    _KNOWLEDGE_QA_KW = [
        "什么是", "什么叫", "什么意思", "解释一下", "是什么意思", "是啥",
        "浦发","三超","术语", "概念", "解释", "定义","浦发副行长是谁？"
    ]

    _TRANSLATION_KW = [
        "翻译","翻译图片内容","翻译文档"
    ]

    _TEXTTOIMAGE_KW = [
        "生成图片","生成一张图片"
    ]

    _IMAGETOIMAGE_KW = [
        "编辑图片","更换背景图片"
    ]
    @staticmethod
    def _match(text_lower: str, keywords: List[str]) -> bool:
        return any(k in text_lower for k in keywords)

    @staticmethod
    def _extract_stock_slots(entities: Optional[Dict[str, List]]) -> Dict:
        """从 NER entities 提取 stock slots，注入意图节点。"""
        if not entities:
            return {}
        stocks = entities.get("stock", [])
        if not stocks:
            return {}
        first = stocks[0] if isinstance(stocks[0], dict) else {"name": str(stocks[0])}
        return {
            "stock_code": first.get("code", ""),
            "stock_name": first.get("name", ""),
            "stock_market": first.get("market", ""),
            "stocks": stocks,
        }

    @staticmethod
    def _format_history(short_term_memory: Optional[List]) -> str:
        """把最近若干轮历史消息格式化进 prompt。

        续对话识别（如孤立编号"1016"应延续上一轮就餐意图）依赖此处提供的上下文。
        """
        if not short_term_memory:
            return "(无历史)"
        recent_turns = settings.INTENT_HISTORY_RECENT_TURNS
        max_len = settings.INTENT_HISTORY_MAX_CONTENT_LENGTH
        recent = list(short_term_memory)[-recent_turns:]
        lines: List[str] = []
        for msg in recent:
            role = getattr(msg, "role", None) or "user"
            content = getattr(msg, "content", "")
            if isinstance(content, list):
                # 多模态消息直接 JSON 化，避免 str(list) 带来的引号杂质
                try:
                    content = json.dumps(content, ensure_ascii=False)
                except Exception:
                    content = str(content)
            content = str(content).strip()
            if not content:
                continue
            # 截断超长消息（如 markdown 表格 / 工具结果），保留语义即可
            if len(content) > max_len:
                content = content[:max_len] + "..."
            lines.append(f"[{role}] {content}")
        return "\n".join(lines) if lines else "(无历史)"


# ═══════════════════════════════════════════════════════════════════════════════
# 规则版意图分类器（作为回退使用）
# ═══════════════════════════════════════════════════════════════════════════════

class RuleIntentClassifier:
    """规则版意图分类器（作为 LLM 分类器的回退）。"""

    def __init__(self, taxonomy: IntentTaxonomy | None = None) -> None:
        self.taxonomy = taxonomy or DEFAULT_TAXONOMY

    # ── 关键词表 ─────────────────────────────────────────────────

    _CHAT_KW = [
        "你好", "您好", "早上好", "晚上好", "晚安", "谢谢", "感谢", "再见", "拜拜",
        "嗨", "嘿", "在吗", "在不在", "帮忙", "问一下"
    ]

    _KNOWLEDGE_QA_KW = [
        "什么是", "什么叫", "什么意思", "解释一下", "是什么", "是啥",
        "浦发","三超","术语", "概念", "解释", "定义"
    ]

    _TRANSLATION_KW = [
        "翻译","翻译图片内容","翻译文档"
    ]

    _TEXTTOIMAGE_KW = [
        "生成图片","生成一张图片"
    ]

    _IMAGETOIMAGE_KW = [
        "编辑图片","更换背景图片"
    ]
    def classify(
        self,
        text: str,
        user_ctx: UserContext,
        entities: Optional[Dict[str, List]] = None,
        short_term_memory: Optional[List] = None,
    ) -> ClassifiedIntentResult:
        """规则分类实现（短期记忆当前未参与规则匹配，仅保持签名一致）"""
        tl = text.lower()
        nodes: List[IntentNode] = []

        stock_slots = self._extract_stock_slots(entities)
        has_stock_entity = bool(stock_slots)


        # print("Confidence :::",confidence)
        # if self._match(tl, self._CHAT_KW) and not self._match(tl, self._INDEX_QA_KW):
        #     intent_type = "CHAT"
        #     confidence = 0.9
        # elif self._match(tl, self._KNOWLEDGE_QA_KW):
        #     intent_type = "BASE.KNOWLEDGE_QA"
        #     confidence = 0.9
        # else:
        #     intent_type = "GENERAL_ADVICE"
        #     confidence = 0.5

        node = IntentNode(
            id=f"intent_{intent_type.lower()}",
            type=intent_type,
            slots={**stock_slots, "raw_text": text},
            confidence=confidence,
            relation=IntentRelation.SEQUENTIAL,
        )

        return ClassifiedIntentResult(
            nodes=[node],
            switch_signal=None,
            primary_intent_type=intent_type,
            is_fallback=False,
        )

    @staticmethod
    def _match(text_lower: str, keywords: List[str]) -> bool:
        return any(k.lower() in text_lower for k in keywords)

    @staticmethod
    def _extract_stock_slots(entities: Optional[Dict[str, List]]) -> Dict:
        """从 NER entities 提取 stock slots"""
        if not entities:
            return {}
        stocks = entities.get("stock", [])
        if not stocks:
            return {}
        first = stocks[0] if isinstance(stocks[0], dict) else {"name": str(stocks[0])}
        return {
            "stock_code": first.get("code", ""),
            "stock_name": first.get("name", ""),
            "stock_market": first.get("market", ""),
            "stocks": stocks,
        }


# ═══════════════════════════════════════════════════════════════════════════════
# 主意图分类器（优先使用 LLM，失败时回退到规则）
# ═══════════════════════════════════════════════════════════════════════════════

class IntentClassifier:
    """意图分类器（自动选择 LLM 或规则模式）。

    优先使用 LLM 进行分类，如果 LLM 不可用则回退到规则匹配。
    支持从 JSON 文件加载意图定义，与策略配置保持一致。
    """

    def __init__(
        self,
        taxonomy: IntentTaxonomy | None = None,
        llm_client: Optional[Any] = None,
        intent_definitions_path: Optional[str] = None,
    ) -> None:
        self.taxonomy = taxonomy or DEFAULT_TAXONOMY
        self._llm_classifier = LLMIntentClassifier(
            taxonomy=taxonomy,
            llm_client=llm_client,
            intent_definitions_path=intent_definitions_path,
        )
        self._rule_classifier = RuleIntentClassifier(taxonomy=taxonomy)

    def classify(
        self,
        text: str,
        user_ctx: UserContext,
        entities: Optional[Dict[str, List]] = None,
        short_term_memory: Optional[List] = None,
    ) -> ClassifiedIntentResult:
        """
        执行意图分类，优先使用 LLM，失败时回退到规则匹配

        Args:
            text: 用户输入文本（改写后）
            user_ctx: 用户上下文
            entities: NER 识别结果
            short_term_memory: 最近若干轮历史消息，用于多轮续对话识别
        """
        # 优先使用 LLM 分类器
        result = self._llm_classifier.classify(
            text, user_ctx, entities, short_term_memory=short_term_memory
        )

        print("LLM 分类结果:", result)
        # 如果 LLM 返回了兜底意图，尝试使用规则分类器
        if result.is_fallback and result.primary_intent_type == "GENERAL_ADVICE":
            return self._rule_classifier.classify(
                text, user_ctx, entities, short_term_memory=short_term_memory
            )

        return result
