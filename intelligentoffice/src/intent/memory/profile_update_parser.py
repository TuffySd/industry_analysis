"""
用户画像更新解析器

将用户的自然语言输入（主动修改请求）解析为结构化的画像更新指令，
并校验字段合法性（路径存在性、类型匹配、enum 可选值范围等）。
"""

import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# behavior_trace 分组禁止修改
_PROTECTED_GROUPS = {"behavior_trace"}


@dataclass
class ProfileUpdateResult:
    """解析结果数据类"""

    updates: List[Dict] = field(default_factory=list)
    # [{"field_path": "...", "new_value": "...", "reason": "..."}]
    errors: List[str] = field(default_factory=list)
    # 校验失败的错误信息
    raw_response: str = ""
    # LLM 原始响应


class ProfileUpdateParser:
    """
    将用户的自然语言输入解析为结构化的画像更新指令

    流程：
    1. 构建 prompt（包含 schema 字段列表和当前画像状态）
    2. 调用 LLM 获取 JSON 响应
    3. 解析 JSON（带容错）
    4. 校验更新指令的合法性
    5. 返回 ProfileUpdateResult
    """

    def __init__(self, llm_client, schema_path: Optional[str] = None, model: Optional[str] = None):
        """
        初始化解析器

        Args:
            llm_client: AsyncOpenAI 客户端实例（与 profile_llm_extractor 相同的接口）
            schema_path: profile_schema.json 路径，默认使用相邻 config 目录
            model: 模型名；未传时读取 settings.DASHSCOPE_MODEL
        """
        from src.app.config import settings
        self._client = llm_client
        self._model = model or settings.DASHSCOPE_MODEL
        self._schema = self._load_schema(schema_path)

    # ===== Schema 加载 =====

    def _load_schema(self, schema_path: Optional[str] = None) -> dict:
        """加载 profile_schema.json"""
        if schema_path is None:
            schema_path = os.path.join(
                os.path.dirname(__file__), "..", "config", "profile_schema.json"
            )
        try:
            with open(schema_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Failed to load profile schema: {e}")
            return {}

    # ===== 核心接口 =====

    async def parse(
        self,
        user_input: str,
        current_profile: Optional[Dict] = None,
    ) -> ProfileUpdateResult:
        """
        解析用户自然语言为结构化更新指令

        Args:
            user_input: 用户自然语言输入
            current_profile: 当前画像数据

        Returns:
            ProfileUpdateResult 包含合法更新、错误信息和原始响应
        """
        result = ProfileUpdateResult()

        try:
            # 1. 构建 prompt
            prompt = self._build_parse_prompt(user_input, current_profile)

            # 2. 调用 LLM（与 ProfileLLMExtractor 对齐：大 max_tokens + 关闭思考模式）
            response = await self._client.chat.completions.create(
                model=self._model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0,
                max_tokens=2048,
                extra_body={"enable_thinking": False},
            )

            content = response.choices[0].message.content
            if not content:
                result.errors.append("LLM 返回为空")
                return result

            result.raw_response = content

            # 3. 解析 JSON
            parsed = self._parse_json_response(content)
            if parsed is None:
                result.errors.append(f"无法解析 LLM 响应为 JSON: {content[:200]}")
                return result

            # 4. 提取 updates 列表
            updates = parsed.get("updates", [])
            if not isinstance(updates, list):
                # 容错：如果 LLM 返回的是 {field_path: value} 形式，自动转换
                if isinstance(parsed, dict) and not updates:
                    updates = self._normalize_flat_dict(parsed)
                else:
                    result.errors.append("LLM 返回的 updates 不是列表")
                    return result

            # 5. 校验更新
            valid_updates, errors = self.validate_updates(updates)
            result.updates = valid_updates
            result.errors.extend(errors)

        except Exception as e:
            logger.error(f"ProfileUpdateParser.parse failed: {e}")
            result.errors.append(f"解析过程异常: {e}")

        return result

    # ===== 校验逻辑 =====

    def validate_updates(
        self, updates: List[Dict]
    ) -> Tuple[List[Dict], List[str]]:
        """
        校验更新列表的合法性

        规则：
        - field_path 必须存在于 schema 中
        - behavior_trace 分组禁止修改
        - enum 类型字段的值必须在可选值范围内
        - array 类型字段的值必须为列表
        - integer 类型字段的值必须为整数
        - string 类型直接通过

        Args:
            updates: 待校验的更新列表

        Returns:
            (合法更新列表, 错误信息列表)
        """
        valid_updates: List[Dict] = []
        errors: List[str] = []

        allowed_fields = self._get_allowed_fields()
        profile_fields = self._schema.get("profile_fields", {})

        for i, update in enumerate(updates):
            if not isinstance(update, dict):
                errors.append(f"更新项 #{i + 1} 不是字典对象")
                continue

            field_path = update.get("field_path", "")
            new_value = update.get("new_value")

            # 规则1：field_path 必须存在
            if not field_path:
                errors.append(f"更新项 #{i + 1} 缺少 field_path")
                continue

            if field_path not in allowed_fields:
                errors.append(
                    f"更新项 #{i + 1}: 字段 '{field_path}' 不在可修改字段列表中"
                )
                continue

            # 规则2：behavior_trace 分组禁止修改
            group_key = field_path.split(".")[0]
            if group_key in _PROTECTED_GROUPS:
                errors.append(
                    f"更新项 #{i + 1}: 字段 '{field_path}' 属于 {group_key} 分组，禁止修改"
                )
                continue

            # 获取字段 schema 定义
            field_def = allowed_fields[field_path]
            field_type = field_def.get("type", "string")
            field_label = field_def.get("label", field_path)

            # 规则3-6：按类型校验
            type_error = self._validate_by_type(
                field_path, field_label, field_type, field_def, new_value
            )
            if type_error:
                errors.append(f"更新项 #{i + 1}: {type_error}")
                continue

            # 校验通过
            valid_updates.append(update)

        return valid_updates, errors

    def _validate_by_type(
        self,
        field_path: str,
        field_label: str,
        field_type: str,
        field_def: Dict,
        new_value: Any,
    ) -> Optional[str]:
        """
        按字段类型校验 new_value 合法性

        Returns:
            错误信息字符串，校验通过返回 None
        """
        if new_value is None:
            return f"字段 '{field_path}'({field_label}) 的 new_value 不能为 null"

        if field_type == "string":
            # string 直接通过
            return None

        elif field_type == "enum":
            # enum: 值必须在 options 中
            options = field_def.get("options", [])
            if options and str(new_value) not in [str(o) for o in options]:
                return (
                    f"字段 '{field_path}'({field_label}) 的值 '{new_value}' "
                    f"不在可选值 {options} 中"
                )
            return None

        elif field_type == "array":
            # array: 值必须为列表或可转换为列表
            if isinstance(new_value, list):
                # 如果 item_schema 是 dict，检查对象结构
                item_schema = field_def.get("item_schema")
                if isinstance(item_schema, dict):
                    for idx, item in enumerate(new_value):
                        if not isinstance(item, dict):
                            return (
                                f"字段 '{field_path}'({field_label}) 的数组元素 #{idx + 1} "
                                f"不是对象，期望结构: {list(item_schema.keys())}"
                            )
                        # 检查必需 key 是否存在
                        missing_keys = [
                            k for k in item_schema.keys() if k not in item
                        ]
                        if missing_keys:
                            return (
                                f"字段 '{field_path}'({field_label}) 的数组元素 #{idx + 1} "
                                f"缺少必需字段: {missing_keys}"
                            )
                return None
            elif isinstance(new_value, str):
                # 尝试将逗号分隔的字符串转为列表
                if "," in new_value:
                    converted = [v.strip() for v in new_value.split(",") if v.strip()]
                    # 无法原地修改 new_value，但校验可以通过
                    return None
                # 单个字符串值，可以包装为列表
                return None
            else:
                return (
                    f"字段 '{field_path}'({field_label}) 的值 '{new_value}' "
                    f"不是数组类型"
                )

        elif field_type == "integer":
            # integer: 值必须为整数或可转换为整数
            try:
                int(new_value)
                return None
            except (ValueError, TypeError):
                return (
                    f"字段 '{field_path}'({field_label}) 的值 '{new_value}' "
                    f"不是有效的整数"
                )

        else:
            # 未知类型，允许通过
            logger.warning(
                f"Unknown field type '{field_type}' for '{field_path}', allowing update"
            )
            return None

    # ===== Prompt 构建 =====

    def _build_parse_prompt(
        self,
        user_input: str,
        current_profile: Optional[Dict] = None,
    ) -> str:
        """
        构建 LLM 解析 prompt

        包含所有可修改字段的路径、描述、类型和可选值，
        以及用户当前画像状态作为参考。
        """
        # 构建可修改字段列表
        allowed_fields = self._get_allowed_fields()
        field_lines = []
        for field_path, field_def in allowed_fields.items():
            label = field_def.get("label", "")
            ftype = field_def.get("type", "string")
            desc = field_def.get("description", "")
            line = f"  - {field_path} ({label}, 类型:{ftype}, 说明:{desc}"
            # 附加 enum 可选值
            options = field_def.get("options")
            if options:
                line += f", 可选值:{options}"
            # 附加 array 元素 schema
            item_schema = field_def.get("item_schema")
            if item_schema and isinstance(item_schema, dict):
                line += f", 元素结构:{list(item_schema.keys())}"
            line += ")"
            field_lines.append(line)

        fields_text = "\n".join(field_lines)

        # 构建当前画像摘要
        profile_summary = ""
        if current_profile:
            for group_key, group_data in current_profile.items():
                if isinstance(group_data, dict) and group_data:
                    for k, v in group_data.items():
                        if v:
                            # 对计数结构做简化展示
                            if (
                                isinstance(v, list)
                                and v
                                and isinstance(v[0], dict)
                                and "value" in v[0]
                            ):
                                vals = [item["value"] for item in v[:5]]
                                profile_summary += f"  {group_key}.{k}: {vals}\n"
                            else:
                                profile_summary += f"  {group_key}.{k}: {v}\n"
        if not profile_summary:
            profile_summary = "  （暂无画像数据）"

        prompt = f"""你是一个用户画像更新解析助手。用户希望主动修改自己的画像信息，请将用户的自然语言请求解析为结构化的更新指令。

## 可修改字段列表
{fields_text}

## 用户当前画像
{profile_summary}

## 用户输入
"{user_input}"

## 输出要求
1. 分析用户意图，识别出用户希望修改哪些画像字段
2. 每个修改生成一条更新指令，包含 field_path、new_value、reason
3. new_value 的类型必须与字段类型一致：
   - string: 字符串
   - enum: 必须从可选值中选择
   - integer: 整数
   - array: 列表
4. 如果用户请求修改的字段不在列表中，忽略该请求并在 reason 中说明
5. reason 简要说明用户为何要修改此字段

请直接返回JSON，格式如下（不要添加任何其他文字或解释）：
{{"updates": [{{"field_path": "分组.字段名", "new_value": "新值", "reason": "修改原因"}}]}}"""

        return prompt

    # ===== 辅助方法 =====

    def _get_allowed_fields(self) -> Dict[str, Dict]:
        """
        从 schema 获取所有允许修改的字段（排除 behavior_trace）

        Returns:
            字段路径到字段定义的映射
            {"basic_info.employee_id": {"type": "string", ...}, ...}
        """
        result: Dict[str, Dict] = {}
        profile_fields = self._schema.get("profile_fields", {})

        for group_key, group_def in profile_fields.items():
            if group_key in _PROTECTED_GROUPS:
                continue
            fields = group_def.get("fields", {})
            for field_key, field_def in fields.items():
                field_path = f"{group_key}.{field_key}"
                result[field_path] = field_def

        return result

    def _parse_json_response(self, content: str) -> Optional[Dict]:
        """
        解析 LLM 返回的 JSON（带容错）

        解析策略：
        1. 直接 json.loads
        2. 从 markdown code block 中提取
        3. 正则提取首个 JSON 对象
        """
        # 策略1：直接解析
        try:
            result = json.loads(content)
            if isinstance(result, dict):
                return result
        except json.JSONDecodeError:
            pass

        # 策略2：从 markdown code block 提取
        match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", content, re.DOTALL)
        if match:
            try:
                result = json.loads(match.group(1))
                if isinstance(result, dict):
                    return result
            except json.JSONDecodeError:
                pass

        # 策略3：提取最外层 JSON 对象（支持嵌套）
        match = re.search(r"\{[\s\S]*\}", content)
        if match:
            try:
                result = json.loads(match.group(0))
                if isinstance(result, dict):
                    return result
            except json.JSONDecodeError:
                pass

        logger.warning(f"Failed to parse LLM JSON response: {content[:200]}")
        return None

    def _normalize_flat_dict(self, parsed: Dict) -> List[Dict]:
        """
        将扁平的 {field_path: value} 形式转换为标准 updates 列表

        某些 LLM 可能返回 {"basic_info.department": "科技部"} 形式，
        而非标准的 {"updates": [...]} 格式，此方法做兼容转换。

        Args:
            parsed: LLM 返回的扁平字典

        Returns:
            标准更新列表
        """
        updates = []
        # 跳过非字段路径的 key（如 "updates", "current_scenario" 等）
        allowed_fields = self._get_allowed_fields()
        for key, value in parsed.items():
            if key in allowed_fields:
                updates.append({
                    "field_path": key,
                    "new_value": value,
                    "reason": "用户主动修改",
                })
        return updates
