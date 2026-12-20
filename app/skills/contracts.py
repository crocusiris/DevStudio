from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any

from app.skills.permissions import validate_permissions

SKILL_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
EXECUTION_TYPES = ("prompt", "code", "builtin")
_JSON_TYPES = {
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
    "array": list,
    "object": dict,
}


def validate_skill_contract(spec: dict) -> tuple[bool, list[str]]:
    errors: list[str] = []
    if not isinstance(spec, dict):
        return False, ["Skill contract must be an object"]

    skill_code = spec.get("skill_code")
    if not isinstance(skill_code, str) or not SKILL_CODE_RE.fullmatch(skill_code):
        errors.append("skill_code must match ^[a-z0-9][a-z0-9_-]{1,63}$")
    if not isinstance(spec.get("name"), str) or not spec.get("name", "").strip():
        errors.append("name is required")
    if not isinstance(spec.get("version"), str) or not spec.get("version", "").strip():
        errors.append("version is required")

    execution_type = spec.get("execution_type")
    if execution_type not in EXECUTION_TYPES:
        errors.append(f"execution_type must be one of {', '.join(EXECUTION_TYPES)}")

    permissions = spec.get("permissions")
    if not isinstance(permissions, list) or not permissions:
        errors.append("permissions must be a non-empty list")
    else:
        _, permission_errors = validate_permissions(permissions)
        errors.extend(permission_errors)

    for field in ("input_schema", "output_schema"):
        schema = spec.get(field)
        if not isinstance(schema, dict):
            errors.append(f"{field} must be an object schema")
        elif schema.get("type") != "object":
            errors.append(f"{field} must have type: object")

    if execution_type == "prompt":
        if not isinstance(spec.get("prompt_instructions"), str) or not spec.get("prompt_instructions", "").strip():
            errors.append("prompt_instructions is required for prompt skills")
        if spec.get("entrypoint"):
            errors.append("Prompt skills cannot define an executable entrypoint")
    elif execution_type == "code":
        entrypoint = spec.get("entrypoint")
        if not isinstance(entrypoint, str) or not entrypoint.strip():
            errors.append("entrypoint is required for code skills")
        else:
            path = PurePosixPath(entrypoint)
            if path.is_absolute() or ".." in path.parts or entrypoint.endswith("/"):
                errors.append("entrypoint must be a safe relative file path")

    return not errors, errors


def validate_payload_against_schema(payload: dict, schema: dict) -> tuple[bool, list[str]]:
    errors: list[str] = []
    if not isinstance(schema, dict) or schema.get("type") != "object":
        return False, ["Schema must be an object with type: object"]
    if not isinstance(payload, dict):
        return False, ["Payload must be an object"]
    _validate_object(payload, schema, "input", errors)
    return not errors, errors


def _validate_object(value: dict[str, Any], schema: dict[str, Any], path: str, errors: list[str]) -> None:
    required = schema.get("required", [])
    if isinstance(required, list):
        for key in required:
            if not isinstance(key, str) or key not in value:
                errors.append(f"{path} is missing required key '{key}'")

    properties = schema.get("properties", {})
    if not isinstance(properties, dict):
        errors.append(f"{path} schema properties must be an object")
        return
    for key, property_schema in properties.items():
        if key not in value:
            continue
        if not isinstance(property_schema, dict):
            errors.append(f"Schema for '{path}.{key}' must be an object")
            continue
        _validate_value(value[key], property_schema, f"{path}.{key}", errors)


def _validate_value(value: Any, schema: dict[str, Any], path: str, errors: list[str]) -> None:
    expected_type = schema.get("type")
    if expected_type is None:
        return
    python_type = _JSON_TYPES.get(expected_type)
    if python_type is None:
        errors.append(f"{path} uses unsupported schema type '{expected_type}'")
        return
    if expected_type in ("number", "integer") and isinstance(value, bool):
        errors.append(f"{path} must be {expected_type}")
        return
    if not isinstance(value, python_type):
        errors.append(f"{path} must be {expected_type}")
        return
    if expected_type == "object":
        _validate_object(value, schema, path, errors)
    elif expected_type == "array" and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            _validate_value(item, schema["items"], f"{path}[{index}]", errors)
