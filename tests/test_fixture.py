from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from agentic_doc_correction.contracts import DocumentSnapshot
from tools import generate_fixture, validate_fixture


def test_fixture_integrity() -> None:
    assert validate_fixture.validate_fixture() == {
        "blocks_raw": 17,
        "blocks_corrected": 12,
        "sections": 4,
        "operations": 6,
        "findings": 4,
    }


def test_fixture_generation_is_reproducible(tmp_path: Path) -> None:
    generate_fixture.generate_fixture(tmp_path)
    committed = generate_fixture.FIXTURE_DIR
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert path.read_bytes() == (committed / path.relative_to(tmp_path)).read_bytes()


def test_fixture_integrity_detects_artifact_damage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    generate_fixture.generate_fixture(tmp_path)
    (tmp_path / "expected.md").write_text("damaged\n", encoding="utf-8")
    monkeypatch.setattr(validate_fixture, "FIXTURE_DIR", tmp_path)
    with pytest.raises(ValueError, match="manifest"):
        validate_fixture.validate_fixture()


def test_source_boxes_are_checked_against_pdf_text(raw_payload: dict[str, Any]) -> None:
    fragment = raw_payload["revision"]["blocks"][4]["source_fragments"][0]
    fragment["bbox"] = {"x0": 0, "y0": 0, "x1": 10, "y1": 10}
    with pytest.raises(ValueError, match="source box"):
        validate_fixture.assert_sources_match_pdf(DocumentSnapshot.model_validate(raw_payload))


def test_table_and_asset_are_preserved(corrected_payload: dict[str, Any]) -> None:
    snapshot = DocumentSnapshot.model_validate(corrected_payload)
    table = next(block for block in snapshot.revision.blocks if block.block_type.value == "table")
    assert "99.90%" in table.markdown and "99.50%" in table.markdown
    image = next(block for block in snapshot.revision.blocks if block.block_type.value == "image")
    assert image.image is not None
    assert image.image == snapshot.revision.assets[0]
    assert image.source_fragments[0].bbox is not None


def test_expected_operations_are_manual_fixture_data() -> None:
    root = generate_fixture.FIXTURE_DIR
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["expectation_origin"] == "manually_specified_fixture_data"
    snapshot = DocumentSnapshot.model_validate_json(
        (root / "expected.mapping.json").read_text(encoding="utf-8")
    )
    assert snapshot.revision.processing.parameters["model_called"] is False
