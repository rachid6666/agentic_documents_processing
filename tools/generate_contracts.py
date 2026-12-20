"""Generate JSON Schema and TypeScript contracts from canonical Pydantic models."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from jsonschema import Draft202012Validator  # noqa: E402

from agentic_doc_correction.contracts import (  # noqa: E402
    SCHEMA_VERSION,
    CorrectionProposal,
    Document,
    DocumentBlock,
    DocumentRevision,
    DocumentSnapshot,
    EditOperation,
    ModelCallRecord,
    Section,
    SourceFragment,
    ValidationFinding,
)
from agentic_doc_correction.pricing import PricingCatalog  # noqa: E402

SCHEMA_OUTPUT = ROOT / "schemas" / "generated"
TS_OUTPUT = SCHEMA_OUTPUT / "frontend-contracts.ts"
MANIFEST_OUTPUT = SCHEMA_OUTPUT / "manifest.json"

SCHEMA_MODELS: tuple[tuple[str, type[Any]], ...] = (
    ("document", Document),
    ("document-revision", DocumentRevision),
    ("document-block", DocumentBlock),
    ("source-fragment", SourceFragment),
    ("section", Section),
    ("edit-operation", EditOperation),
    ("validation-finding", ValidationFinding),
    ("model-call-record", ModelCallRecord),
    ("document-snapshot", DocumentSnapshot),
    ("correction-proposal", CorrectionProposal),
    ("pricing-catalog", PricingCatalog),
)

IDENTIFIER_RE = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")


def _schema_for(model: type[Any], slug: str, *, serialization: bool = False) -> dict[str, Any]:
    schema = model.model_json_schema(
        mode="serialization" if serialization else "validation",
        ref_template="#/$defs/{model}",
    )
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = f"https://example.invalid/agentic-doc-correction/{slug}.schema.json"
    schema["title"] = model.__name__
    Draft202012Validator.check_schema(schema)
    return schema


def _collect_definitions(schemas: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    definitions: dict[str, dict[str, Any]] = {}
    for schema in schemas:
        for name, definition in schema.get("$defs", {}).items():
            previous = definitions.get(name)
            if previous is not None and previous != definition:
                raise ValueError(f"conflicting JSON Schema definition for {name}")
            definitions[name] = definition
    return definitions


def _ts_name(schema_name: str) -> str:
    return schema_name


def _quote_property(name: str) -> str:
    return name if IDENTIFIER_RE.match(name) else json.dumps(name)


def _ts_type(schema: Any) -> str:
    if schema is True or schema == {}:
        return "unknown"
    if schema is False:
        return "never"
    if not isinstance(schema, dict):
        return "unknown"

    if "$ref" in schema:
        return _ts_name(str(schema["$ref"]).rsplit("/", 1)[-1])
    if "const" in schema:
        return json.dumps(schema["const"])
    if "enum" in schema:
        return " | ".join(json.dumps(value) for value in schema["enum"])
    if "oneOf" in schema:
        return " | ".join(_ts_type(item) for item in schema["oneOf"])
    if "anyOf" in schema:
        return " | ".join(_ts_type(item) for item in schema["anyOf"])
    if "allOf" in schema:
        return " & ".join(_ts_type(item) for item in schema["allOf"])

    schema_type = schema.get("type")
    if isinstance(schema_type, list):
        return " | ".join(_ts_type({**schema, "type": item}) for item in schema_type)
    if schema_type == "null":
        return "null"
    if schema_type == "boolean":
        return "boolean"
    if schema_type in {"integer", "number"}:
        return "number"
    if schema_type == "string":
        return "string"
    if schema_type == "array":
        return f"Array<{_ts_type(schema.get('items', {}))}>"
    if schema_type == "object" or "properties" in schema:
        properties = schema.get("properties", {})
        if not properties:
            if schema.get("additionalProperties", True) is not False:
                return "Record<string, unknown>"
            return "Record<string, never>"
        required = set(schema.get("required", []))
        lines: list[str] = ["{"]
        for name, property_schema in properties.items():
            optional = "" if name in required else "?"
            lines.append(f"  {_quote_property(name)}{optional}: {_ts_type(property_schema)};")
        lines.append("}")
        return "\n".join(lines)
    return "unknown"


def _declaration(name: str, schema: dict[str, Any]) -> str:
    body = _ts_type(schema)
    return f"export type {_ts_name(name)} = {body};\n"


def _render_typescript(
    models: list[tuple[str, dict[str, Any]]],
    definitions: dict[str, dict[str, Any]],
) -> str:
    lines = [
        "// Generated from src/agentic_doc_correction/contracts. Do not edit.",
        f"// Contract schema version: {SCHEMA_VERSION}",
        "",
    ]
    all_declarations: dict[str, dict[str, Any]] = {}
    for name, schema in definitions.items():
        all_declarations[name] = schema
    for name, schema in models:
        all_declarations[name] = schema

    for name in sorted(all_declarations):
        lines.append(_declaration(name, all_declarations[name]).rstrip())
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _json_text(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _outputs() -> dict[Path, str]:
    outputs: dict[Path, str] = {}
    schemas: list[tuple[str, dict[str, Any]]] = []
    for slug, model in SCHEMA_MODELS:
        schema = _schema_for(model, slug)
        schemas.append((model.__name__, schema))
        outputs[SCHEMA_OUTPUT / f"{slug}.schema.json"] = _json_text(schema)

    frontend_schemas = [
        (model.__name__, _schema_for(model, slug, serialization=True))
        for slug, model in SCHEMA_MODELS
    ]
    definitions = _collect_definitions([schema for _, schema in frontend_schemas])
    outputs[TS_OUTPUT] = _render_typescript(frontend_schemas, definitions)

    manifest_files = {
        str(path.relative_to(SCHEMA_OUTPUT)).replace("\\", "/"): hashlib.sha256(
            content.encode("utf-8")
        ).hexdigest()
        for path, content in sorted(outputs.items(), key=lambda item: str(item[0]))
    }
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "generator": "tools/generate_contracts.py",
        "source_models": [name for name, _ in schemas],
        "files": manifest_files,
    }
    outputs[MANIFEST_OUTPUT] = _json_text(manifest)
    return outputs


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="fail if generated files are stale")
    args = parser.parse_args()

    outputs = _outputs()
    if args.check:
        stale: list[str] = []
        for path, expected in outputs.items():
            if not path.exists() or path.read_text(encoding="utf-8") != expected:
                stale.append(str(path.relative_to(ROOT)))
        if stale:
            print("Generated contracts are stale:")
            for stale_path in stale:
                print(f"  - {stale_path}")
            print("Run: python tools/generate_contracts.py")
            return 1
        print(f"Generated contracts are current ({len(outputs)} files).")
        return 0

    for path, content in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
    print(f"Generated {len(outputs)} contract files under {SCHEMA_OUTPUT.relative_to(ROOT)}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
