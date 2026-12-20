from __future__ import annotations

import json
import re


def convert_skill_md_to_manifest(
    md_content: str,
    source_name: str = "external-skill",
    source_url: str = "",
) -> dict:
    if not isinstance(md_content, str) or not md_content.strip():
        raise ValueError("SKILL.md content must be non-empty text")
    metadata, body = _split_frontmatter(md_content)
    if not body.strip():
        raise ValueError("SKILL.md must contain prompt instructions in its Markdown body")

    package_code = _slugify(source_name)
    skill_code = _slugify(f"{package_code}-prompt")
    heading = re.search(r"^#\s+(.+?)\s*$", body, flags=re.MULTILINE)
    display_name = str(metadata.get("name") or (heading.group(1) if heading else source_name)).strip()
    version = str(metadata.get("version") or "1.0.0")
    return {
        "package_code": package_code,
        "name": display_name,
        "pack_type": "skill_pack",
        "version": version,
        "description": str(metadata.get("description") or f"Prompt skill imported from {source_name}"),
        "author": str(metadata.get("author") or "External author"),
        "source_url": source_url,
        "tags": metadata.get("tags") or [],
        "skills": [
            {
                "skill_code": skill_code,
                "name": display_name,
                "description": str(metadata.get("description") or f"Prompt skill imported from {source_name}"),
                "version": version,
                "execution_type": "prompt",
                "permissions": ["safe", "llm"],
                "input_schema": {
                    "type": "object",
                    "properties": {"input": {"type": "string"}},
                },
                "output_schema": {
                    "type": "object",
                    "required": ["result", "mode"],
                    "properties": {
                        "result": {"type": "string"},
                        "mode": {"type": "string"},
                        "trace_id": {"type": "string"},
                    },
                },
                "prompt_instructions": body.strip(),
                "entrypoint": "",
            }
        ],
    }


def _split_frontmatter(content: str) -> tuple[dict, str]:
    normalized = content.lstrip("\ufeff")
    if not normalized.startswith("---"):
        return {}, content
    lines = normalized.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return {}, content
    frontmatter_lines: list[str] = []
    body_start = None
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() in ("---", "..."):
            body_start = index + 1
            break
        frontmatter_lines.append(line)
    if body_start is None:
        return {}, content
    return _parse_frontmatter(frontmatter_lines), "".join(lines[body_start:])


def _parse_frontmatter(lines: list[str]) -> dict:
    metadata: dict[str, object] = {}
    current_list_key: str | None = None
    for raw_line in lines:
        line = raw_line.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("-") and current_list_key:
            value = stripped[1:].strip()
            existing = metadata.setdefault(current_list_key, [])
            if isinstance(existing, list):
                existing.append(_parse_scalar(value))
            continue
        if ":" not in stripped or line[:1].isspace():
            continue
        key, raw_value = stripped.split(":", 1)
        key = key.strip()
        raw_value = raw_value.strip()
        if key not in ("name", "description", "author", "version", "tags"):
            current_list_key = None
            continue
        if raw_value:
            metadata[key] = _parse_scalar(raw_value)
            current_list_key = None
        else:
            metadata[key] = []
            current_list_key = key
    return metadata


def _parse_scalar(value: str):
    if value.startswith("[") and value.endswith("]"):
        try:
            parsed = json.loads(value.replace("'", '"'))
            if isinstance(parsed, list):
                return parsed
        except json.JSONDecodeError:
            return [item.strip().strip("'\"") for item in value[1:-1].split(",") if item.strip()]
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", value.lower()).strip("-_")
    slug = re.sub(r"-+", "-", slug)
    if not slug or not slug[0].isalnum():
        slug = f"skill-{slug}"
    if len(slug) < 2:
        slug = f"{slug}-skill"
    return slug[:64].rstrip("-_")
