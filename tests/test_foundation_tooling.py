from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from tools import generate_contracts, validate_examples, validate_skills


def test_generated_contracts_are_current() -> None:
    for path, expected in generate_contracts._outputs().items():
        assert path.read_text(encoding="utf-8") == expected
        if path.suffix == ".json" and path.name != "manifest.json":
            Draft202012Validator.check_schema(json.loads(expected))


def test_typescript_array_union_is_parenthesized() -> None:
    schema = {"type": "array", "items": {"anyOf": [{"type": "string"}, {"type": "null"}]}}
    assert generate_contracts._ts_type(schema) == "Array<string | null>"


def test_examples_and_costs() -> None:
    summary = validate_examples.validate_all()
    assert summary["json_examples"] >= 8
    assert summary["pricing_entries"] >= 3


def test_project_skills() -> None:
    summary = validate_skills.validate_skills()
    assert summary["skills"] >= 4
    assert summary["referenced_paths"] > 0


def test_skill_missing_frontmatter_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "SKILL.md"
    path.write_text("# Incomplete skill\n", encoding="utf-8")
    with pytest.raises(ValueError, match="frontmatter"):
        validate_skills.parse_frontmatter(path)


def test_skill_broken_path_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "SKILL.md"
    path.write_text("Read `docs/missing-source.md` before editing.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="does not exist"):
        validate_skills.validate_path_references(path)
