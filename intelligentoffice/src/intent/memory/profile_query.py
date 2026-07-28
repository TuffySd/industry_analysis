"""画像消费侧的统一读取 helper。

schema(profile_schema.json) 是字段的单一真相,所有字段访问以 schema 校验。
新形态(2026-05 起):simple_meta 字段为 {explicit, candidates} 双层结构 — explicit
是用户主动设置的"主画像值",candidates 是 LLM 异步抽取的"行为候选池"。
消费方默认只读 explicit;如需在 explicit 缺失时回退到候选,显式传 allow_candidate_fallback=True。
"""
from typing import Optional

from src.intent.memory.user_profile import (
    UserProfile,
    _load_profile_schema,
    SIMPLE_LAYERED_KEY_EXPLICIT,
    SIMPLE_LAYERED_KEY_CANDIDATES,
    to_layered_simple,
)


def _schema_has_field(field_path: str) -> bool:
    """按 schema 校验 field_path 是否合法,防止打错字段名导致静默读到 None。"""
    parts = field_path.split(".", 1)
    if len(parts) != 2:
        return False
    group_key, field_key = parts
    schema = _load_profile_schema()
    return field_key in schema.get("profile_fields", {}).get(group_key, {}).get("fields", {})


def get_top_preference(
    profile: Optional[UserProfile],
    field_path: str,
    min_confidence: Optional[float] = None,
    allow_candidate_fallback: bool = False,
) -> str:
    """读取 simple_meta 字段的当前最优单值。

    Args:
        profile: 当前用户的 UserProfile;None 直接返回 ""。
        field_path: 形如 "dining_preference.preferred_location";不在 schema 中直接返回 ""。
        min_confidence: 保留参数(双层结构下 explicit 默认置信,候选不会被返回)。
        allow_candidate_fallback: explicit 缺失时是否回退到候选 top1。默认 False(消费侧
            必须显式选择是否使用未确认值,避免误拿"信息园"这种纯频次值当作"用户偏好")。

    Returns:
        偏好值字符串;"" 表示未设置/字段非法/未确认且未允许回退。
    """
    if profile is None or not _schema_has_field(field_path):
        return ""

    val = profile.get_field_value(field_path)
    if val is None:
        return ""

    layered = to_layered_simple(val)
    explicit = layered.get(SIMPLE_LAYERED_KEY_EXPLICIT)
    if isinstance(explicit, dict) and explicit.get("value") not in (None, ""):
        return str(explicit["value"]).strip()

    if not allow_candidate_fallback:
        return ""

    cands = layered.get(SIMPLE_LAYERED_KEY_CANDIDATES) or []
    if not cands:
        return ""
    top = max(cands, key=lambda x: x.get("count", 0) if isinstance(x, dict) else 0)
    if not isinstance(top, dict):
        return ""
    v = top.get("value")
    if v in (None, ""):
        return ""
    return str(v).strip()

