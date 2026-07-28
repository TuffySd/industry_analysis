"""
用户画像模块

配置驱动的动态Schema用户画像管理。
画像字段定义从 profile_schema.json 加载，数据存储在 profile_data (JSONB) 中。
"""

from typing import Dict, Any, Optional, List
from datetime import datetime, timezone
from enum import Enum
import json
import os
import logging
import copy

logger = logging.getLogger(__name__)

# ===== Schema 缓存与加载 =====
_schema_cache = None
PROFILE_INJECTION_MAX_LENGTH = 500

# simple_meta / complex_array_meta 字段的"显式/候选"双层存储约定
# - simple_meta:  {"explicit": {value, set_at, evidence} | None, "candidates": [{value, count, last_seen}]}
# - complex_array_meta: [{"value": {...item}, "count", "last_used", "is_explicit": bool, ...}]
SIMPLE_LAYERED_KEY_EXPLICIT = "explicit"
SIMPLE_LAYERED_KEY_CANDIDATES = "candidates"
COMPLEX_ENTRY_FLAG_EXPLICIT = "is_explicit"


def _load_profile_schema() -> dict:
    """加载 profile_schema.json，带缓存"""
    global _schema_cache
    if _schema_cache is None:
        schema_path = os.path.join(
            os.path.dirname(__file__), "..", "config", "profile_schema.json"
        )
        with open(schema_path, "r", encoding="utf-8") as f:
            _schema_cache = json.load(f)
        logger.info("Loaded profile schema version: %s", _schema_cache.get("schema_version"))
    return _schema_cache


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def to_layered_simple(value: Any) -> Dict[str, Any]:
    """把任意 simple_meta 形态归一为新双层结构 {explicit, candidates}。

    支持的输入形态:
    - 新形态: {"explicit": {...}|None, "candidates": [...]}
    - 旧 single dict: {value, count, last_used, source, confidence, evidence}
        · source=explicit & confidence>=1.0 → 升级为 explicit
        · 其它(implicit/legacy) → 进 candidates
    - 旧 counted-array: [{value, count, last_used}, ...] → 全部进 candidates
    - 旧 list-of-str: → 全部进 candidates (count=1)
    - 旧 str: → 进 candidates (count=1)
    - None / 空: 返回空双层结构
    """
    empty = {SIMPLE_LAYERED_KEY_EXPLICIT: None, SIMPLE_LAYERED_KEY_CANDIDATES: []}
    if value is None:
        return empty

    # 已是新双层形态(认 explicit 或 candidates 任一 key 即视为新形态,容忍另一缺失)
    if isinstance(value, dict) and (
        SIMPLE_LAYERED_KEY_EXPLICIT in value or SIMPLE_LAYERED_KEY_CANDIDATES in value
    ):
        explicit = value.get(SIMPLE_LAYERED_KEY_EXPLICIT)
        candidates = value.get(SIMPLE_LAYERED_KEY_CANDIDATES) or []
        return {
            SIMPLE_LAYERED_KEY_EXPLICIT: explicit if isinstance(explicit, dict) else None,
            SIMPLE_LAYERED_KEY_CANDIDATES: list(candidates) if isinstance(candidates, list) else [],
        }

    # 旧 single dict (带 value 字段的元信息形态)
    if isinstance(value, dict) and "value" in value:
        v = value.get("value")
        if v is None or (isinstance(v, str) and not v.strip()):
            return empty
        if isinstance(v, str):
            v = v.strip()
        source = value.get("source", "implicit")
        confidence = value.get("confidence", 0.5)
        last_used = value.get("last_used") or _now_iso()
        if source == "explicit" and confidence >= 1.0:
            return {
                SIMPLE_LAYERED_KEY_EXPLICIT: {
                    "value": v,
                    "set_at": last_used,
                    "evidence": value.get("evidence", ""),
                },
                SIMPLE_LAYERED_KEY_CANDIDATES: [],
            }
        return {
            SIMPLE_LAYERED_KEY_EXPLICIT: None,
            SIMPLE_LAYERED_KEY_CANDIDATES: [
                {"value": v, "count": value.get("count", 1), "last_seen": last_used}
            ],
        }

    # 旧 counted-array [{value, count, last_used}, ...]
    if isinstance(value, list) and value and isinstance(value[0], dict) and "value" in value[0]:
        cands = []
        for item in value:
            if not isinstance(item, dict):
                continue
            v = item.get("value")
            if v is None or (isinstance(v, str) and not v.strip()):
                continue
            cands.append({
                "value": v.strip() if isinstance(v, str) else v,
                "count": item.get("count", 1),
                "last_seen": item.get("last_used") or _now_iso(),
            })
        cands.sort(key=lambda x: x.get("count", 0), reverse=True)
        return {SIMPLE_LAYERED_KEY_EXPLICIT: None, SIMPLE_LAYERED_KEY_CANDIDATES: cands}

    # 旧 list-of-str
    if isinstance(value, list) and value and isinstance(value[0], str):
        now = _now_iso()
        cands = [
            {"value": s.strip(), "count": 1, "last_seen": now}
            for s in value
            if isinstance(s, str) and s.strip()
        ]
        return {SIMPLE_LAYERED_KEY_EXPLICIT: None, SIMPLE_LAYERED_KEY_CANDIDATES: cands}

    # 旧 str / int / 其它标量
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return empty
        return {
            SIMPLE_LAYERED_KEY_EXPLICIT: None,
            SIMPLE_LAYERED_KEY_CANDIDATES: [{"value": s, "count": 1, "last_seen": _now_iso()}],
        }
    if isinstance(value, (int, float)):
        return {
            SIMPLE_LAYERED_KEY_EXPLICIT: None,
            SIMPLE_LAYERED_KEY_CANDIDATES: [{"value": value, "count": 1, "last_seen": _now_iso()}],
        }

    return empty


def to_layered_complex(value: Any) -> List[Dict[str, Any]]:
    """把 complex_array_meta 字段值归一为新结构: 每 entry 顶层带 is_explicit 标记。

    - 新形态: list of {value:{...}, count, last_used, is_explicit, ...}
    - 旧形态: list of {value:{...}, count, last_used, source, confidence, ...}
        · source=explicit & confidence>=1.0 → is_explicit=True
        · 其它 → is_explicit=False
    - 旧裸 list of items: list of {name:..., ...}(无 value/meta) → 全部 wrap, is_explicit=False
    """
    if not isinstance(value, list):
        return []
    out: List[Dict[str, Any]] = []
    now = _now_iso()
    for entry in value:
        if not isinstance(entry, dict):
            continue
        if "value" in entry and isinstance(entry.get("value"), dict):
            # 已 wrap 的元信息形态
            is_explicit = entry.get(COMPLEX_ENTRY_FLAG_EXPLICIT)
            if is_explicit is None:
                # 由 source/confidence 推断
                src = entry.get("source", "implicit")
                conf = entry.get("confidence", 0.5)
                is_explicit = (src == "explicit" and conf >= 1.0)
            new_entry = dict(entry)
            new_entry[COMPLEX_ENTRY_FLAG_EXPLICIT] = bool(is_explicit)
            out.append(new_entry)
        else:
            # 旧裸 item
            out.append({
                "value": dict(entry),
                "count": 1,
                "last_used": now,
                COMPLEX_ENTRY_FLAG_EXPLICIT: False,
            })
    return out


class RiskLevel(str, Enum):
    """风险等级 (legacy - 保留向后兼容)"""
    C1 = "C1"
    C2 = "C2"
    C3 = "C3"
    C4 = "C4"
    C5 = "C5"


class UserProfile:
    """用户画像管理器（配置驱动），数据统一存储在 profile_data dict 中，对齐 PG JSONB。"""

    # Legacy 字段路径映射常量
    _STATIC_MAPPING = {
        "age": "basic_info.age",
        "occupation": "basic_info.occupation",
        "income_level": "basic_info.income_level",
        "risk_tolerance": "risk_style.risk_level",
        "investment_experience": "basic_info.investment_experience",
        "registration_date": "basic_info.registration_date",
    }
    _DYNAMIC_MAPPING = {
        "recent_interests": "investment_preference.watch_sectors",
        "holding_status": "asset_holding.holdings",
        "trading_frequency": "risk_style.trading_activity",
        "profit_loss_ratio": "asset_holding.profit_loss_ratio",
        "last_active_time": "behavior_trace.last_active_time",
        "active_days_7d": "behavior_trace.active_days_7d",
        "active_days_30d": "behavior_trace.active_days_30d",
    }

    def __init__(self, user_id: str, storage=None):
        self.user_id = user_id
        self.storage = storage
        self.profile_data: Dict[str, Any] = {
            "basic_info": {},
            "risk_style": {},
            "investment_preference": {},
            "asset_holding": {},
            "behavior_trace": {},
            "consult_preference": {}
        }
        self.metadata: Dict[str, Any] = {
            "updated_at": None,
            "data_source": None,
            "version": 0
        }
        self.tags: List[str] = []
        self._schema = _load_profile_schema()

    # ===== Legacy 兼容属性 =====

    @property
    def static_attrs(self) -> "_LegacyAttrProxy":
        """Legacy 静态属性代理"""
        return _LegacyAttrProxy(self, self._STATIC_MAPPING)

    @static_attrs.setter
    def static_attrs(self, value: Dict[str, Any]) -> None:
        """Legacy 静态属性赋值：将旧格式数据写入 profile_data"""
        if isinstance(value, dict) and not isinstance(value, _LegacyAttrProxy):
            for key, val in value.items():
                path = self._STATIC_MAPPING.get(key)
                if path:
                    if isinstance(val, Enum):
                        val = val.value
                    self.set_field_value(path, val)

    @property
    def dynamic_attrs(self) -> "_LegacyAttrProxy":
        """Legacy 动态属性代理"""
        return _LegacyAttrProxy(self, self._DYNAMIC_MAPPING)

    @dynamic_attrs.setter
    def dynamic_attrs(self, value: Dict[str, Any]) -> None:
        """Legacy 动态属性赋值：将旧格式数据写入 profile_data"""
        if isinstance(value, dict) and not isinstance(value, _LegacyAttrProxy):
            for key, val in value.items():
                path = self._DYNAMIC_MAPPING.get(key)
                if path:
                    self.set_field_value(path, val)

    @property
    def behavior_prefs(self) -> "_LegacyAttrProxy":
        """Legacy 行为偏好代理 (映射到 consult_preference)"""
        return _LegacyAttrProxy(self, {
            "prefer_chart": "consult_preference.prefer_chart",
            "prefer_detail_level": "consult_preference.prefer_detail_level",
            "prefer_push_time": "consult_preference.prefer_push_time",
        })

    @behavior_prefs.setter
    def behavior_prefs(self, value: Dict[str, Any]) -> None:
        """Legacy 行为偏好赋值"""
        if isinstance(value, dict) and not isinstance(value, _LegacyAttrProxy):
            mapping = {
                "prefer_chart": "consult_preference.prefer_chart",
                "prefer_detail_level": "consult_preference.prefer_detail_level",
                "prefer_push_time": "consult_preference.prefer_push_time",
            }
            for key, val in value.items():
                path = mapping.get(key)
                if path:
                    self.set_field_value(path, val)

    # ===== 字段路径读写 =====

    def get_field_value(self, field_path: str) -> Any:
        """
        通过点分路径读取字段值

        Args:
            field_path: 点分路径，如 "risk_style.risk_level"

        Returns:
            字段值，不存在返回 None
        """
        parts = field_path.split(".")
        current = self.profile_data
        for part in parts:
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                return None
        return current

    def set_field_value(self, field_path: str, value: Any) -> None:
        """
        通过点分路径设置字段值

        Args:
            field_path: 点分路径，如 "risk_style.risk_level"
            value: 要设置的值
        """
        parts = field_path.split(".")
        current = self.profile_data
        for part in parts[:-1]:
            if part not in current or not isinstance(current[part], dict):
                current[part] = {}
            current = current[part]
        current[parts[-1]] = value

    def update_counted_field(self, field_path: str, values: List[str]) -> None:
        """
        更新带计数结构的数组字段

        结构: [{value: str, count: int, last_used: str}]
        - 已有值: count += 1, last_used 更新
        - 新值: 追加 {value, count: 1, last_used: now}

        Args:
            field_path: 点分路径，如 "dining_preference.preferred_location"
            values: 本次识别到的值列表
        """
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()

        current = self.get_field_value(field_path)
        if not isinstance(current, list):
            current = []

        # 兼容旧格式：如果当前是简单字符串数组，转换为计数结构
        if current and isinstance(current[0], str):
            current = [{"value": v, "count": 1, "last_used": now} for v in current]

        # 建立 value -> item 的索引
        index = {item["value"]: item for item in current if isinstance(item, dict) and "value" in item}

        for val in values:
            if not val:
                continue
            if val in index:
                index[val]["count"] = index[val].get("count", 1) + 1
                index[val]["last_used"] = now
            else:
                new_item = {"value": val, "count": 1, "last_used": now}
                current.append(new_item)
                index[val] = new_item

        self.set_field_value(field_path, current)

    def get_frequent_values(self, field_path: str, min_count: int = 3) -> List[str]:
        """
        获取 count >= min_count 的值（按 count 降序排列）

        Args:
            field_path: 点分路径
            min_count: 最小计数阈值，默认3

        Returns:
            满足阈值的值列表
        """
        current = self.get_field_value(field_path)
        if not isinstance(current, list):
            return []
        items = [
            item for item in current
            if isinstance(item, dict) and item.get("count", 0) >= min_count
        ]
        items.sort(key=lambda x: x.get("count", 0), reverse=True)
        return [item["value"] for item in items]

    def apply_time_decay(self, decay_days: int = 30, decay_factor: float = 0.5, max_inactive_days: int = 90) -> None:
        """
        对画像中"候选池"内超过 decay_days 天未活跃的条目应用衰减。

        - simple_meta: 衰减 layered.candidates;explicit 永不衰减
        - complex_array_meta: 衰减/淘汰 is_explicit=False 的 entries;explicit 永不衰减

        - 超过 decay_days 但不超过 max_inactive_days: count = max(1, int(count * decay_factor))
        - 超过 max_inactive_days: 直接移除

        Args:
            decay_days: 开始衰减的天数阈值
            decay_factor: 衰减系数
            max_inactive_days: 超过此天数直接移除
        """
        now = datetime.now(timezone.utc)
        profile_fields = self._schema.get("profile_fields", {})

        def _days_inactive(ts: Any) -> Optional[int]:
            if not isinstance(ts, str) or not ts:
                return None
            try:
                t = datetime.fromisoformat(ts)
            except (ValueError, TypeError):
                return None
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)
            return (now - t).days

        for group_key, group_def in profile_fields.items():
            for field_key, field_def in group_def.get("fields", {}).items():
                storage = field_def.get("storage", "simple_meta")
                field_path = f"{group_key}.{field_key}"
                raw = self.get_field_value(field_path)
                if raw is None:
                    continue

                if storage == "complex_array_meta":
                    layered = to_layered_complex(raw)
                    if not layered:
                        continue
                    updated_complex: List[Dict[str, Any]] = []
                    changed = False
                    for entry in layered:
                        if entry.get(COMPLEX_ENTRY_FLAG_EXPLICIT):
                            updated_complex.append(entry)
                            continue
                        days = _days_inactive(entry.get("last_used"))
                        if days is None:
                            updated_complex.append(entry)
                            continue
                        if days > max_inactive_days:
                            changed = True
                            continue
                        if days > decay_days:
                            old = entry.get("count", 1)
                            new = max(1, int(old * decay_factor))
                            if new != old:
                                entry["count"] = new
                                changed = True
                        updated_complex.append(entry)
                    if changed or updated_complex != raw:
                        self.set_field_value(field_path, updated_complex)
                else:
                    # simple_meta (含已迁移与未迁移)
                    layered = to_layered_simple(raw)
                    cands = layered.get(SIMPLE_LAYERED_KEY_CANDIDATES) or []
                    updated_simple: List[Dict[str, Any]] = []
                    changed = False
                    for cand in cands:
                        if not isinstance(cand, dict):
                            continue
                        days = _days_inactive(cand.get("last_seen"))
                        if days is None:
                            updated_simple.append(cand)
                            continue
                        if days > max_inactive_days:
                            changed = True
                            continue
                        if days > decay_days:
                            old = cand.get("count", 1)
                            new = max(1, int(old * decay_factor))
                            if new != old:
                                cand["count"] = new
                                changed = True
                        updated_simple.append(cand)
                    layered[SIMPLE_LAYERED_KEY_CANDIDATES] = updated_simple
                    if changed or layered != raw:
                        self.set_field_value(field_path, layered)

    # ===== 显式/候选读取 helper(消费侧统一入口) =====

    def get_explicit_value(self, field_path: str) -> Any:
        """读 simple_meta 字段的 explicit 主值;未设置返回 None。"""
        layered = to_layered_simple(self.get_field_value(field_path))
        explicit = layered.get(SIMPLE_LAYERED_KEY_EXPLICIT)
        if isinstance(explicit, dict):
            return explicit.get("value")
        return None

    def get_top_candidate(self, field_path: str) -> Optional[Dict[str, Any]]:
        """读 simple_meta 字段候选池 top1(按 count 倒序)。返回 {value, count, last_seen} 或 None。"""
        layered = to_layered_simple(self.get_field_value(field_path))
        cands = layered.get(SIMPLE_LAYERED_KEY_CANDIDATES) or []
        if not cands:
            return None
        return max(cands, key=lambda x: x.get("count", 0) if isinstance(x, dict) else 0)

    def list_candidates_above_explicit(
        self, field_path: str, min_count: int = 3
    ) -> List[Dict[str, Any]]:
        """返回 simple_meta 字段中:与 explicit 不同 且 count >= min_count 的候选(按 count 倒序)。

        用于 view tool 在画像查看时,主动提示用户"是否要把高频候选提升为已确认偏好"。
        explicit 缺失时,等价于返回 count >= min_count 的候选。
        """
        layered = to_layered_simple(self.get_field_value(field_path))
        explicit = layered.get(SIMPLE_LAYERED_KEY_EXPLICIT)
        explicit_value = explicit.get("value") if isinstance(explicit, dict) else None
        cands = layered.get(SIMPLE_LAYERED_KEY_CANDIDATES) or []
        filtered = [
            c for c in cands
            if isinstance(c, dict)
            and c.get("value") not in (None, "")
            and c.get("value") != explicit_value
            and c.get("count", 0) >= min_count
        ]
        filtered.sort(key=lambda x: x.get("count", 0), reverse=True)
        return filtered

    # ===== 系统提示词画像上下文 =====

    def _resolve_intent_groups(self, intent_type: Optional[str]) -> Optional[List[str]]:
        """按 intent_type 解析允许注入的分组。

        匹配规则：完全匹配优先；否则按 `.` 段最长前缀匹配；命中返回分组列表，
        未命中返回 None（表示不过滤，注入全部分组——保留旧行为）。
        """
        if not intent_type:
            return None
        mapping = self._schema.get("intent_field_groups", {})
        if not isinstance(mapping, dict):
            return None
        if intent_type in mapping and isinstance(mapping[intent_type], list):
            return mapping[intent_type]
        best_prefix = ""
        best_groups: Optional[List[str]] = None
        for prefix, groups in mapping.items():
            if not isinstance(prefix, str) or not isinstance(groups, list):
                continue
            if intent_type == prefix or intent_type.startswith(prefix + "."):
                if len(prefix) > len(best_prefix):
                    best_prefix = prefix
                    best_groups = groups
        return best_groups

    def get_system_prompt_context(self, intent_type: Optional[str] = None) -> str:
        """
        使用 injection_template 生成画像上下文，注入 System Prompt

        Args:
            intent_type: 本轮命中的意图类型；命中 intent_field_groups 映射时
                仅注入对应分组，未命中（或为空）则注入全部分组。

        Returns:
            格式化的画像文本，不超过 PROFILE_INJECTION_MAX_LENGTH
        """
        schema = self._schema
        profile_fields = schema.get("profile_fields", {})
        template = schema.get("injection_template", "【用户画像】\n{formatted_fields}")
        allowed_groups = self._resolve_intent_groups(intent_type)

        lines = []
        for group_key, group_def in profile_fields.items():
            if allowed_groups is not None and group_key not in allowed_groups:
                continue
            group_label = group_def.get("label", group_key)
            fields = group_def.get("fields", {})
            group_lines = []
            for field_key, field_def in fields.items():
                path = f"{group_key}.{field_key}"
                value = self.get_field_value(path)
                if not self._is_valid_value(value):
                    continue
                display = self._format_display_value(value, field_def)
                if display in ("无", ""):
                    continue
                label = field_def.get("label", field_key)
                group_lines.append(f"  - {label}: {display}")
            if group_lines:
                lines.append(f"[{group_label}]")
                lines.extend(group_lines)

        formatted_fields = "\n".join(lines) if lines else "暂无画像数据"

        context = template.replace("{formatted_fields}", formatted_fields)

        if len(context) > PROFILE_INJECTION_MAX_LENGTH:
            context = context[:PROFILE_INJECTION_MAX_LENGTH - 3] + "..."

        return context

    # ===== 字段计数与资格判断 =====

    def count_filled_fields(self) -> int:
        """
        计算已填充的可计数字段数

        Returns:
            已填充字段数量
        """
        config = self._schema.get("field_count_config", {})
        countable = config.get("countable_fields", [])
        count = 0
        for path in countable:
            value = self.get_field_value(path)
            if self._is_valid_value(value):
                count += 1
        return count

    def is_eligible(self) -> bool:
        """
        判断画像是否满足个性化注入条件

        Returns:
            是否满足最低字段要求
        """
        config = self._schema.get("field_count_config", {})
        min_required = config.get("min_required", 5)
        return self.count_filled_fields() >= min_required

    # ===== 合并更新 =====

    def merge_update(self, updates: Dict[str, Any], source: str = "unknown") -> None:
        """
        深度合并更新画像数据

        Args:
            updates: 要合并的数据，结构与 profile_data 一致
            source: 数据来源标识
        """
        self.profile_data = self._deep_merge(self.profile_data, updates)
        self.metadata["updated_at"] = datetime.now(timezone.utc).isoformat()
        self.metadata["data_source"] = source
        self.metadata["version"] = self.metadata.get("version", 0) + 1
        logger.debug("Profile merged for user %s from source=%s", self.user_id, source)

    # ===== 行为推断 =====

    def infer_from_behavior(self, action: str, context: Dict[str, Any]) -> bool:
        """
        基于 extraction_keywords 配置从用户行为推断画像属性

        Args:
            action: 行为类型，如 "query"、"trade"
            context: 行为上下文，需包含 "query" 等字段

        Returns:
            是否有规则命中并写入字段
        """
        extraction_keywords = self._schema.get("extraction_keywords", {})
        query_text = context.get("query", "")

        if not query_text:
            return False

        matched = False

        # 遍历 extraction_keywords 中的字段进行关键词匹配
        for field_path, keywords_config in extraction_keywords.items():
            if isinstance(keywords_config, dict):
                # 枚举型：{值: [关键词列表]}
                for target_value, kw_list in keywords_config.items():
                    if any(kw in query_text for kw in kw_list):
                        self.set_field_value(field_path, target_value)
                        matched = True
                        logger.debug(
                            "Inferred %s=%s from query (action=%s)",
                            field_path, target_value, action
                        )
                        break  # 每个字段只匹配第一个命中
            elif isinstance(keywords_config, list):
                # 列表型：直接匹配并添加到数组字段
                matched_kws = [kw for kw in keywords_config if kw in query_text]
                if matched_kws:
                    current = self.get_field_value(field_path)
                    if not isinstance(current, list):
                        current = []
                    for m in matched_kws:
                        if m not in current:
                            current.append(m)
                    self.set_field_value(field_path, current)
                    matched = True
                    logger.debug(
                        "Inferred %s added %s from query (action=%s)",
                        field_path, matched_kws, action
                    )

        # 交易行为：更新交易频率
        if action == "trade":
            current_freq = self.get_field_value("risk_style.trading_activity")
            if current_freq is None:
                self.set_field_value("risk_style.trading_activity", "中频")
                matched = True

        return matched

    # ===== Legacy 方法 =====

    def set_static_attr(self, key: str, value: Any) -> None:
        """设置静态属性（Legacy 兼容）"""
        path = self._STATIC_MAPPING.get(key)
        if path:
            if isinstance(value, Enum):
                value = value.value
            self.set_field_value(path, value)

    def get_static_attr(self, key: str) -> Any:
        """获取静态属性（Legacy 兼容）"""
        path = self._STATIC_MAPPING.get(key)
        if path:
            return self.get_field_value(path)
        return None

    def set_dynamic_attr(self, key: str, value: Any) -> None:
        """设置动态属性（Legacy 兼容）"""
        path = self._DYNAMIC_MAPPING.get(key)
        if path:
            self.set_field_value(path, value)

    def get_dynamic_attr(self, key: str) -> Any:
        """获取动态属性（Legacy 兼容）"""
        path = self._DYNAMIC_MAPPING.get(key)
        if path:
            return self.get_field_value(path)
        return None

    def update_risk_tolerance(self, new_level, reason: str = "") -> None:
        """更新风险承受能力（Legacy 兼容）"""
        value = new_level.value if isinstance(new_level, Enum) else new_level
        self.set_field_value("risk_style.risk_level", value)

    def add_interest(self, interest: str, weight: float = 1.0) -> None:
        """添加关注主题（Legacy 兼容，写入 watch_sectors）"""
        sectors = self.get_field_value("investment_preference.watch_sectors")
        if not isinstance(sectors, list):
            sectors = []
        if interest not in sectors:
            sectors.append(interest)
        # 保持最近20个
        sectors = sectors[-20:]
        self.set_field_value("investment_preference.watch_sectors", sectors)

    def update_holding_status(
        self,
        symbol: str,
        quantity: float,
        cost: float,
        current_price: float
    ) -> None:
        """更新持仓状态（Legacy 兼容，写入 asset_holding.holdings）"""
        holdings = self.get_field_value("asset_holding.holdings")
        if not isinstance(holdings, list):
            holdings = []

        profit_loss = (current_price - cost) * quantity
        profit_loss_pct = (current_price / cost - 1) * 100 if cost else 0

        # 查找并更新已有持仓
        found = False
        for h in holdings:
            if h.get("stock_code") == symbol:
                h.update({
                    "quantity": quantity,
                    "cost_price": cost,
                    "current_value": current_price * quantity,
                    "profit_loss_ratio": round(profit_loss_pct, 2),
                })
                found = True
                break

        if not found:
            holdings.append({
                "stock_code": symbol,
                "stock_name": symbol,
                "quantity": quantity,
                "cost_price": cost,
                "current_value": current_price * quantity,
                "profit_loss_ratio": round(profit_loss_pct, 2),
            })

        self.set_field_value("asset_holding.holdings", holdings)

    def update_activity(self) -> None:
        """更新活跃度（Legacy 兼容）"""
        self.set_field_value("behavior_trace.last_active_time", datetime.now(timezone.utc).isoformat())
        days_7 = self.get_field_value("behavior_trace.active_days_7d") or 0
        days_30 = self.get_field_value("behavior_trace.active_days_30d") or 0
        self.set_field_value("behavior_trace.active_days_7d", min(days_7 + 1, 7))
        self.set_field_value("behavior_trace.active_days_30d", min(days_30 + 1, 30))

    def set_behavior_pref(self, key: str, value: Any) -> None:
        """设置行为偏好（Legacy 兼容）"""
        self.set_field_value(f"consult_preference.{key}", value)

    def get_behavior_pref(self, key: str) -> Any:
        """获取行为偏好（Legacy 兼容）"""
        return self.get_field_value(f"consult_preference.{key}")

    # ===== 标签管理 =====

    def add_tag(self, tag: str) -> None:
        """添加标签"""
        if tag not in self.tags:
            self.tags.append(tag)

    def remove_tag(self, tag: str) -> None:
        """移除标签"""
        if tag in self.tags:
            self.tags.remove(tag)

    def has_tag(self, tag: str) -> bool:
        """检查是否有某个标签"""
        return tag in self.tags

    # ===== 画像校准 =====

    def calibrate(self, history_data: Dict[str, Any]) -> None:
        """
        定期画像校准

        Args:
            history_data: 历史行为数据
        """
        # 基于历史交易数据校准风险等级
        if "trades" in history_data:
            high_risk_count = sum(
                1 for trade in history_data["trades"]
                if trade.get("risk_level") in ["high", "very_high"]
            )
            total_trades = len(history_data["trades"])

            if total_trades > 0:
                high_risk_ratio = high_risk_count / total_trades
                if high_risk_ratio > 0.7:
                    self.update_risk_tolerance(RiskLevel.C5, "历史交易数据校准")
                elif high_risk_ratio < 0.2:
                    self.update_risk_tolerance(RiskLevel.C2, "历史交易数据校准")

        # 基于查询历史调整关注主题权重
        if "queries" in history_data:
            topic_counts: Dict[str, int] = {}
            for query in history_data["queries"]:
                topics = query.get("topics", [])
                for topic in topics:
                    topic_counts[topic] = topic_counts.get(topic, 0) + 1

            for topic, count in topic_counts.items():
                weight = min(count / 10.0, 5.0)
                self.add_interest(topic, weight)

    # ===== 序列化 =====

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典"""
        return {
            "user_id": self.user_id,
            "profile_data": copy.deepcopy(self.profile_data),
            "metadata": copy.deepcopy(self.metadata),
            "tags": list(self.tags),
            # Legacy 兼容输出
            "static_attrs": {k: self.get_field_value(p) for k, p in self._STATIC_MAPPING.items()},
            "dynamic_attrs": {k: self.get_field_value(p) for k, p in self._DYNAMIC_MAPPING.items()},
            "behavior_prefs": {
                "prefer_chart": self.get_field_value("consult_preference.prefer_chart"),
                "prefer_detail_level": self.get_field_value("consult_preference.prefer_detail_level"),
                "prefer_push_time": self.get_field_value("consult_preference.prefer_push_time"),
            },
        }

    def to_json(self) -> str:
        """导出为JSON"""
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2, default=str)

    @classmethod
    def from_dict(cls, data: Dict[str, Any], storage=None) -> "UserProfile":
        """从字典恢复"""
        profile = cls(data["user_id"], storage)

        # 优先从 profile_data 恢复（新格式）
        if "profile_data" in data:
            profile.profile_data = data["profile_data"]
        else:
            # Legacy 兼容：从旧格式字段恢复
            if "static_attrs" in data:
                for key, val in data["static_attrs"].items():
                    path = cls._STATIC_MAPPING.get(key)
                    if path and val is not None:
                        profile.set_field_value(path, val)
            if "dynamic_attrs" in data:
                for key, val in data["dynamic_attrs"].items():
                    path = cls._DYNAMIC_MAPPING.get(key)
                    if path and val is not None:
                        profile.set_field_value(path, val)

        profile.metadata = data.get("metadata", profile.metadata)
        profile.tags = data.get("tags", [])
        return profile

    @classmethod
    def from_json(cls, json_str: str, storage=None) -> "UserProfile":
        """从JSON恢复"""
        data = json.loads(json_str)
        return cls.from_dict(data, storage)

    # ===== 持久化 =====

    async def save(self) -> None:
        """保存到存储"""
        if self.storage:
            await self.storage.save_profile(self.to_dict())

    @classmethod
    async def load(cls, user_id: str, storage) -> "UserProfile":
        """从存储加载"""
        if not storage:
            return cls(user_id)

        data = await storage.load_profile(user_id)
        if data:
            return cls.from_dict(data, storage)
        else:
            return cls(user_id, storage)

    # ===== 主动更新 =====

    async def apply_explicit_updates(self, updates: List[Dict], source: str = "user_explicit") -> Dict:
        """
        应用用户主动修改的画像字段

        Args:
            updates: 更新列表，每项格式为 {"field_path": "group.field", "new_value": any}
            source: 数据来源标记，默认 "user_explicit"

        Returns:
            {
                "success": [{"field_path": "...", "old_value": "...", "new_value": "..."}],
                "failed": [{"field_path": "...", "error": "..."}]
            }
        """
        success = []
        failed = []
        profile_fields = self._schema.get("profile_fields", {})
        now = _now_iso()

        for item in updates:
            field_path = item.get("field_path", "")
            new_value = item.get("new_value")
            try:
                parts = field_path.split(".")
                if len(parts) < 2:
                    raise ValueError(f"field_path 格式无效，应为 'group.field'，实际: {field_path!r}")
                group_key, field_key = parts[0], ".".join(parts[1:])

                group_def = profile_fields.get(group_key, {})
                field_def = group_def.get("fields", {}).get(field_key, {})
                storage = field_def.get("storage", "simple_meta")

                old_value = self.get_field_value(field_path)

                # 显式覆盖语义:写入 explicit 子层(simple)/标 is_explicit(complex)。
                # candidates 池保留,后续 view 仍可展示"历史候选/最近高频"作为决策辅助。
                if storage == "complex_array_meta":
                    items = new_value if isinstance(new_value, list) else (
                        [new_value] if isinstance(new_value, dict) else []
                    )
                    pk = field_def.get("primary_key", "name")
                    layered = to_layered_complex(old_value)
                    by_pk = {
                        e["value"].get(pk): e
                        for e in layered
                        if isinstance(e, dict) and isinstance(e.get("value"), dict) and e["value"].get(pk)
                    }
                    for it in items:
                        if not isinstance(it, dict):
                            continue
                        item_pk = it.get(pk)
                        if not item_pk:
                            continue
                        if item_pk in by_pk:
                            entry = by_pk[item_pk]
                            entry["value"].update(it)
                            entry["last_used"] = now
                            entry[COMPLEX_ENTRY_FLAG_EXPLICIT] = True
                        else:
                            new_entry = {
                                "value": dict(it),
                                "count": 1,
                                "last_used": now,
                                COMPLEX_ENTRY_FLAG_EXPLICIT: True,
                            }
                            layered.append(new_entry)
                            by_pk[item_pk] = new_entry
                    # 排序:explicit 优先,其次按 count 倒序
                    layered.sort(
                        key=lambda e: (
                            0 if e.get(COMPLEX_ENTRY_FLAG_EXPLICIT) else 1,
                            -int(e.get("count", 0) or 0),
                        )
                    )
                    self.set_field_value(field_path, layered)
                else:
                    # simple_meta:LLM 可能给 list/dict,先提取标量
                    if isinstance(new_value, list):
                        scalar = next(
                            (v for v in new_value if v not in (None, "", [], {})),
                            None,
                        )
                    elif isinstance(new_value, dict) and "value" in new_value:
                        scalar = new_value["value"]
                    else:
                        scalar = new_value

                    if scalar is None or (isinstance(scalar, str) and not scalar.strip()):
                        raise ValueError(f"new_value 不能为空: {new_value!r}")
                    if isinstance(scalar, str):
                        scalar = scalar.strip()

                    layered = to_layered_simple(old_value)
                    layered[SIMPLE_LAYERED_KEY_EXPLICIT] = {
                        "value": scalar,
                        "set_at": now,
                        "evidence": item.get("reason") or "用户主动设置",
                    }
                    self.set_field_value(field_path, layered)

                success.append({
                    "field_path": field_path,
                    "old_value": old_value,
                    "new_value": new_value,
                })
            except Exception as e:
                failed.append({
                    "field_path": field_path,
                    "error": str(e),
                })
                logger.warning(
                    "用户画像主动更新失败: user_id=%s, field_path=%s, error=%s",
                    self.user_id, field_path, e
                )

        # 持久化
        await self.save()

        logger.info(
            "用户画像主动更新: user_id=%s, source=%s, success=%d, failed=%d",
            self.user_id, source, len(success), len(failed)
        )
        return {"success": success, "failed": failed}

    # ===== 内部工具方法 =====

    @staticmethod
    def _is_valid_value(value: Any) -> bool:
        """判断字段值是否有效（非空、非空列表）"""
        if value is None:
            return False
        if isinstance(value, (list, dict)) and len(value) == 0:
            return False
        if isinstance(value, str) and value.strip() == "":
            return False
        return True

    @staticmethod
    def _format_display_value(value: Any, field_def: dict) -> str:
        """格式化字段值用于 sys_prompt 展示。

        新形态以 explicit 主值为准;若 explicit 缺失且存在 candidates 才回退候选 top1
        (会带 [候选] 标记,提醒模型这不是用户钦点)。
        """
        storage = field_def.get("storage", "simple_meta")
        if storage == "complex_array_meta":
            return UserProfile._format_complex_array(value, field_def)
        return UserProfile._format_simple_layered(value)

    @staticmethod
    def _format_simple_layered(value: Any) -> str:
        """格式化 simple_meta 新双层结构:explicit 优先,fallback 到候选 top1。

        - explicit 存在 → "<value> [已确认]"
        - explicit 缺失 + 候选 top1 存在 → "<value> [候选, N次]"
        - 都没有 → "无"
        """
        layered = to_layered_simple(value)
        explicit = layered.get(SIMPLE_LAYERED_KEY_EXPLICIT)
        if isinstance(explicit, dict) and explicit.get("value") not in (None, ""):
            # return f"{explicit['value']} [已确认]"
            return f"{explicit['value']}"
        cands = layered.get(SIMPLE_LAYERED_KEY_CANDIDATES) or []
        if not cands:
            return "无"
        top = max(cands, key=lambda x: x.get("count", 0) if isinstance(x, dict) else 0)
        v = top.get("value") if isinstance(top, dict) else None
        if v in (None, ""):
            return "无"
        count = top.get("count", 1)
        return f"{v} [候选, {count}次]"

    @staticmethod
    def _format_complex_array(value: Any, field_def: dict) -> str:
        """格式化 complex_array_meta:explicit entries 优先,候选 entries 在后,皆带标记。"""
        layered = to_layered_complex(value)
        if not layered:
            return "无"
        pk = field_def.get("primary_key", "name")
        item_schema = field_def.get("item_schema", {})
        secondary_keys = [k for k in (item_schema.keys() if isinstance(item_schema, dict) else []) if k != pk]
        # explicit 在前,候选在后(各自按 count 倒序)
        layered.sort(
            key=lambda e: (
                0 if e.get(COMPLEX_ENTRY_FLAG_EXPLICIT) else 1,
                -int(e.get("count", 0) or 0),
            )
        )
        items = []
        for entry in layered[:5]:
            inner = entry.get("value", {})
            if not isinstance(inner, dict):
                continue
            name = inner.get(pk, "")
            if not name:
                continue
            secondary = inner.get(secondary_keys[0]) if secondary_keys else None
            count = entry.get("count", 1)
            tag = "[已确认]" if entry.get(COMPLEX_ENTRY_FLAG_EXPLICIT) else f"[候选, {count}次]"
            piece = f"{name}({secondary}) {tag}" if secondary else f"{name} {tag}"
            items.append(piece)
        suffix = f"...等{len(layered)}人" if len(layered) > 5 else ""
        return ("、".join(items) + suffix) if items else "无"

    @staticmethod
    def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
        """深度合并两个字典，override 覆盖 base"""
        result = copy.deepcopy(base)
        for key, value in override.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = UserProfile._deep_merge(result[key], value)
            else:
                result[key] = copy.deepcopy(value)
        return result


class _LegacyAttrProxy(dict):
    """Legacy 属性代理：旧 dict 式访问映射到 profile_data 字段路径"""

    def __init__(self, profile: "UserProfile", mapping: Dict[str, str]):
        super().__init__()
        self._profile = profile
        self._mapping = mapping

    def __getitem__(self, key: str) -> Any:
        path = self._mapping.get(key)
        if path:
            return self._profile.get_field_value(path)
        raise KeyError(key)

    def __setitem__(self, key: str, value: Any) -> None:
        path = self._mapping.get(key)
        if path:
            if isinstance(value, Enum):
                value = value.value
            self._profile.set_field_value(path, value)

    def __contains__(self, key: object) -> bool:
        return key in self._mapping

    def get(self, key: str, default=None) -> Any:
        path = self._mapping.get(key)
        if path:
            val = self._profile.get_field_value(path)
            return val if val is not None else default
        return default

    def keys(self):
        return self._mapping.keys()

    def values(self):
        return [self._profile.get_field_value(p) for p in self._mapping.values()]

    def items(self):
        return [(k, self._profile.get_field_value(p)) for k, p in self._mapping.items()]

    def __iter__(self):
        return iter(self._mapping)

    def __len__(self):
        return len(self._mapping)
