from pathlib import Path
from typing import Any, Dict, List, Sequence, Union

from .errors import SchemaValidationError
from .util import load_json


JsonType = Union[Dict[str, Any], List[Any], str, int, float, bool, None]


TYPE_MAP = {
    "object": dict,
    "array": list,
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "null": type(None),
}


def _matches_type(value: Any, expected: str) -> bool:
    target = TYPE_MAP.get(expected)
    if target is None:
        raise SchemaValidationError(f"Unsupported schema type: {expected}")
    if expected in {"integer", "number"} and isinstance(value, bool):
        return False
    return isinstance(value, target)


def validate(value: Any, schema: Dict[str, Any], path: str = "$") -> None:
    expected_type = schema.get("type")
    if isinstance(expected_type, list):
        if not any(_matches_type(value, item) for item in expected_type):
            raise SchemaValidationError(
                f"{path}: expected one of {expected_type}, got {type(value).__name__}"
            )
    elif isinstance(expected_type, str) and not _matches_type(value, expected_type):
        raise SchemaValidationError(
            f"{path}: expected {expected_type}, got {type(value).__name__}"
        )

    if "enum" in schema and value not in schema["enum"]:
        raise SchemaValidationError(f"{path}: value {value!r} is not in enum")

    if isinstance(value, str):
        if "minLength" in schema and len(value) < int(schema["minLength"]):
            raise SchemaValidationError(f"{path}: string is too short")

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            raise SchemaValidationError(f"{path}: value is below minimum")
        if "maximum" in schema and value > schema["maximum"]:
            raise SchemaValidationError(f"{path}: value is above maximum")

    if isinstance(value, dict):
        required: Sequence[str] = schema.get("required", [])
        missing = [key for key in required if key not in value]
        if missing:
            raise SchemaValidationError(f"{path}: missing required keys {missing}")
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            unknown = [key for key in value if key not in properties]
            if unknown:
                raise SchemaValidationError(f"{path}: unknown keys {unknown}")
        for key, item in value.items():
            child_schema = properties.get(key)
            if child_schema is not None:
                validate(item, child_schema, f"{path}.{key}")

    if isinstance(value, list):
        if "minItems" in schema and len(value) < int(schema["minItems"]):
            raise SchemaValidationError(f"{path}: array has too few items")
        if "maxItems" in schema and len(value) > int(schema["maxItems"]):
            raise SchemaValidationError(f"{path}: array has too many items")
        if "items" in schema:
            for index, item in enumerate(value):
                validate(item, schema["items"], f"{path}[{index}]")


def validate_file(data: Any, schema_path: Path) -> None:
    schema = load_json(schema_path)
    validate(data, schema)
