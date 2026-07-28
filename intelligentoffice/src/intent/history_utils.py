"""Step 4 加载历史记忆相关的纯函数 helper。

抽离自 one_agent.stream_reply()，便于单测覆盖。所有函数接受 duck-typed 输入
（任何带有 .role / .content 属性的对象都可以），不依赖具体 ORM/Pydantic 类型。
"""

from typing import Any, Iterable, List, Optional
import json
import re


CLEAN_ROLES = {"user", "assistant"}
ATTACHMENT_TAG_RE = re.compile(
    r"<(?P<tag>(?:img_url|doc_url|doc_name)\d*)>.*?</(?P=tag)>",
    re.IGNORECASE | re.DOTALL,
)


def preserve_attachment_input(original_text: str, rewritten_text: str) -> str:
    """附件标签存在时保留用户原文，防止语义改写删减或合并 URL。"""
    if ATTACHMENT_TAG_RE.search(original_text):
        return original_text
    return rewritten_text or original_text


def content_to_text(raw: Any) -> str:
    """把 PG / STM 的 content (str | list | None) 统一为字符串。

    list 走 json.dumps(ensure_ascii=False)，兼容多模态格式。
    """
    if isinstance(raw, str):
        return raw
    if raw is None:
        return ""
    try:
        return json.dumps(raw, ensure_ascii=False)
    except Exception:
        return str(raw)


def truncate_content(text: str, max_len: int) -> str:
    """与 classifier._format_history 行为一致: 超长则截尾并追加 '...'。"""
    if max_len <= 0 or len(text) <= max_len:
        return text
    return text[:max_len] + "..."


def filter_clean(items: Iterable[Any]) -> List[Any]:
    """保留 role in CLEAN_ROLES 且 content 非空的消息。"""
    return [
        m for m in items
        if getattr(m, "role", None) in CLEAN_ROLES
        and content_to_text(getattr(m, "content", None))
    ]


def last_user_text(items: Iterable[Any]) -> Optional[str]:
    """从末尾向前找第一条 role=='user' 消息的 content 文本。"""
    seq = list(items)
    for item in reversed(seq):
        if getattr(item, "role", None) == "user":
            return content_to_text(getattr(item, "content", None))
    return None


def is_stm_fresh(pg_last_user: Optional[str], stm_clean: Iterable[Any]) -> bool:
    """STM 新鲜度判定。

    PG 为空 (首轮) 时无须校验，直接 True。否则 STM 中必须存在一条 user 消息，
    其 content 等于 pg_last_user (= 上一轮的用户原文)。等价于上一轮 add_interaction
    已经把 user 消息落到 Redis。
    """
    if pg_last_user is None:
        return True
    for m in stm_clean:
        if (
            getattr(m, "role", None) == "user"
            and content_to_text(getattr(m, "content", None)) == pg_last_user
        ):
            return True
    return False
