"""Validate repository skill frontmatter and local path references."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
SKILLS_ROOT = ROOT / ".agents" / "skills"
EXPECTED_SKILLS = {
    "build-document-review-ui",
    "develop-correction-pipeline",
    "evaluate-correction",
    "preserve-source-mapping",
}
FRONTMATTER = re.compile(r"^---\r?\n(.*?)\r?\n---\r?\n", re.DOTALL)
PATH_TOKEN = re.compile(
    r"`((?:AGENTS\.md|\.env\.example|(?:docs|src|tools|tests|fixtures|prompts|schemas|config|apps|\.agents)/[^`\s]+))`"
)


def parse_frontmatter(skill_path: Path) -> dict[str, Any]:
    match = FRONTMATTER.match(skill_path.read_text(encoding="utf-8"))
    if match is None:
        raise ValueError(f"{skill_path}: missing YAML frontmatter")
    payload = yaml.safe_load(match.group(1))
    if not isinstance(payload, dict):
        raise ValueError(f"{skill_path}: frontmatter must be a mapping")
    return payload


def validate_path_references(skill_path: Path) -> int:
    content = skill_path.read_text(encoding="utf-8")
    checked = 0
    for raw_path in PATH_TOKEN.findall(content):
        path = raw_path.rstrip(".,;:)")
        if any(token in path for token in ("<", ">", "*", "?")):
            continue
        candidate = ROOT / path
        if not candidate.exists():
            raise ValueError(f"{skill_path}: referenced path does not exist: {path}")
        checked += 1
    return checked


def validate_skills() -> dict[str, int]:
    skill_paths = sorted(SKILLS_ROOT.glob("*/SKILL.md"))
    names = {path.parent.name for path in skill_paths}
    if not names >= EXPECTED_SKILLS:
        missing = sorted(EXPECTED_SKILLS - names)
        raise ValueError(f"required skills are missing: {missing}")

    path_count = 0
    seen_names: set[str] = set()
    for skill_path in skill_paths:
        frontmatter = parse_frontmatter(skill_path)
        name = frontmatter.get("name")
        description = frontmatter.get("description")
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
            raise ValueError(f"{skill_path}: invalid skill name")
        if name != skill_path.parent.name:
            raise ValueError(f"{skill_path}: frontmatter name must match the folder")
        if name in seen_names:
            raise ValueError(f"{skill_path}: duplicate skill name {name}")
        seen_names.add(name)
        if not isinstance(description, str) or not 1 <= len(description) <= 1024:
            raise ValueError(f"{skill_path}: description must be 1-1024 characters")
        content = skill_path.read_text(encoding="utf-8")
        if "TODO" in content or "[TODO" in content:
            raise ValueError(f"{skill_path}: unfinished scaffold placeholder remains")
        path_count += validate_path_references(skill_path)

    return {"skills": len(skill_paths), "referenced_paths": path_count}


def main() -> int:
    summary = validate_skills()
    print("Skill validation passed:", ", ".join(f"{key}={value}" for key, value in summary.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
