"""Validate canonical examples against JSON Schema and their Pydantic models."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agentic_doc_correction.contracts import (  # noqa: E402
    Document,
    DocumentRevision,
    EditOperation,
    ModelCallRecord,
    ProviderName,
    SourceFragment,
    ValidationFinding,
)
from agentic_doc_correction.pricing import (  # noqa: E402
    PricingCatalog,
    record_cost,
)

EXAMPLES = ROOT / "examples"
SCHEMAS = ROOT / "schemas" / "generated"

JSON_EXAMPLES: tuple[tuple[str, str, type[Any]], ...] = (
    ("document.json", "document.schema.json", Document),
    ("document-revision.json", "document-revision.schema.json", DocumentRevision),
    ("source-fragment.json", "source-fragment.schema.json", SourceFragment),
    ("edit-operation.json", "edit-operation.schema.json", EditOperation),
    ("validation-finding.json", "validation-finding.schema.json", ValidationFinding),
    ("model-call-record.json", "model-call-record.schema.json", ModelCallRecord),
    ("model-call-record.local.json", "model-call-record.schema.json", ModelCallRecord),
    ("model-call-record.failed.json", "model-call-record.schema.json", ModelCallRecord),
)


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_json_example(filename: str, schema_name: str) -> Any:
    payload = load_json(EXAMPLES / filename)
    schema = load_json(SCHEMAS / schema_name)
    Draft202012Validator(schema).validate(payload)
    return payload


def validate_all() -> dict[str, int]:
    validated: list[Any] = []
    for filename, schema_name, model in JSON_EXAMPLES:
        payload = validate_json_example(filename, schema_name)
        validated.append(model.model_validate(payload))

    pricing_payload = yaml.safe_load((ROOT / "config" / "pricing.yaml").read_text(encoding="utf-8"))
    pricing_schema = load_json(SCHEMAS / "pricing-catalog.schema.json")
    Draft202012Validator(pricing_schema).validate(pricing_payload)
    pricing_catalog = PricingCatalog.model_validate(pricing_payload)

    known_call = ModelCallRecord.model_validate(load_json(EXAMPLES / "model-call-record.json"))
    local_call = ModelCallRecord.model_validate(
        load_json(EXAMPLES / "model-call-record.local.json")
    )
    failed_call = ModelCallRecord.model_validate(
        load_json(EXAMPLES / "model-call-record.failed.json")
    )
    record_cost(known_call)
    record_cost(local_call)
    if local_call.cost.total_cost != 0:
        raise ValueError("local model example must have zero API spend")
    if failed_call.billing_status.value != "unknown" or failed_call.cost.known:
        raise ValueError("failed model example must preserve unknown billing")
    providers = {entry.provider for entry in pricing_catalog.entries}
    if not {ProviderName.OPENAI, ProviderName.DEEPSEEK, ProviderName.OLLAMA}.issubset(providers):
        raise ValueError("pricing example must expose all active providers")

    return {
        "json_examples": len(validated),
        "pricing_entries": len(pricing_catalog.entries),
        "model_calls": 3,
    }


def main() -> int:
    summary = validate_all()
    print(
        "Example validation passed:", ", ".join(f"{key}={value}" for key, value in summary.items())
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
