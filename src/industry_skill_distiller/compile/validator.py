import re
from pathlib import Path
from typing import Dict, List

from ..errors import SkillValidationError
from ..util import scan_secrets


BANNED_PORTABILITY_TERMS = [
    "agents/openai.yaml",
    "CODEX_HOME",
    "~/.codex",
    "Use $",
]


def _parse_frontmatter(text: str) -> Dict[str, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise SkillValidationError("SKILL.md must start with YAML frontmatter")
    try:
        end = lines.index("---", 1)
    except ValueError as exc:
        raise SkillValidationError("SKILL.md frontmatter is not closed") from exc
    values: Dict[str, str] = {}
    for line in lines[1:end]:
        if not line.strip():
            continue
        if ":" not in line:
            raise SkillValidationError(f"Invalid frontmatter line: {line}")
        key, value = line.split(":", 1)
        values[key.strip()] = value.strip()
    if set(values) != {"name", "description"}:
        raise SkillValidationError(
            "Portable frontmatter must contain only name and description"
        )
    if not re.fullmatch(r"[a-z0-9-]{1,64}", values["name"]):
        raise SkillValidationError("Invalid portable skill name")
    return values


def validate_portable_skill(skill_root: Path) -> Dict[str, object]:
    skill_path = skill_root / "SKILL.md"
    if not skill_path.is_file():
        raise SkillValidationError("SKILL.md is missing")
    text = skill_path.read_text(encoding="utf-8")
    frontmatter = _parse_frontmatter(text)
    if len(text.splitlines()) > 500:
        raise SkillValidationError("SKILL.md exceeds the 500-line portability limit")
    for term in BANNED_PORTABILITY_TERMS:
        if term.lower() in text.lower():
            raise SkillValidationError(f"SKILL.md contains banned term: {term}")
    required_sections = [
        ("## 任务契约", "## Task contract"),
        ("## 工作流程", "## Workflow"),
        ("## MCP 语义能力", "## MCP capabilities"),
        ("## 证据规则", "## Evidence rules"),
        ("## 停止与降级", "## Stop and degrade"),
        ("## 输出契约", "## Output contract"),
        ("## 质量门禁", "## Quality gates"),
    ]
    missing = [
        alternatives[0]
        for alternatives in required_sections
        if not any(section in text for section in alternatives)
    ]
    if missing:
        raise SkillValidationError(f"SKILL.md missing sections: {missing}")

    linked_files: List[Path] = []
    for relative in re.findall(r"\]\(([^)]+\.md)\)", text):
        if "://" in relative:
            continue
        linked = (skill_root / relative).resolve()
        try:
            linked.relative_to(skill_root.resolve())
        except ValueError as exc:
            raise SkillValidationError(
                f"Reference escapes skill root: {relative}"
            ) from exc
        if not linked.is_file():
            raise SkillValidationError(f"Linked reference is missing: {relative}")
        linked_files.append(linked)

    files = [path for path in skill_root.rglob("*") if path.is_file()]
    secret_findings = scan_secrets(files)
    if secret_findings:
        raise SkillValidationError(
            "Potential secret found in skill package: "
            + ", ".join(secret_findings)
        )
    return {
        "status": "passed",
        "frontmatter": frontmatter,
        "line_count": len(text.splitlines()),
        "linked_reference_count": len(linked_files),
        "secret_scan": "passed",
    }
