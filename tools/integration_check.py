"""Explicit, budgeted provider smoke test on the public synthetic fixture."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agentic_doc_correction.persistence import identifier  # noqa: E402
from agentic_doc_correction.pipeline import CorrectionWorkflow  # noqa: E402
from agentic_doc_correction.service import DocumentService, job_payload  # noqa: E402
from agentic_doc_correction.settings import Settings  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--profile", default="qwen_local", choices=["openai", "qwen_local", "deepseek_public"]
    )
    parser.add_argument("--max-calls", type=int, default=4)
    parser.add_argument("--budget", default="0")
    parser.add_argument("--allow-paid", action="store_true")
    args = parser.parse_args()
    if args.profile != "qwen_local" and not args.allow_paid:
        parser.error("hosted integrations require --allow-paid and a sourced pricing configuration")
    settings = Settings.from_environment()
    directory = settings.artifact_root / "integration-checks" / identifier("check")
    directory.mkdir(parents=True)
    settings = settings.model_copy(
        update={
            "database_url": "sqlite:///" + str((directory / "run.db").resolve()),
            "artifact_root": directory / "artifacts",
            "max_calls_per_run": args.max_calls,
            "document_budget": args.budget,
            "max_repair_attempts": 1,
            "max_run_seconds": 600,
        }
    )
    if args.profile == "qwen_local":
        os.environ.setdefault("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    service = DocumentService(settings)
    service.initialize()
    run = service.start_run(
        "doc_synthetic_msa_v1", args.profile, "model", identifier("integration"), dispatch=False
    )
    workflow = CorrectionWorkflow(service.database, settings)
    workflow.execute(run.id)
    result: dict[str, Any] = {
        "fixture": "synthetic-contract-v1",
        "prompt_id": workflow.prompt_id,
        "prompt_version": workflow.prompt_version,
        "prompt_sha256": hashlib.sha256(workflow.prompt.encode("utf-8")).hexdigest(),
        "fixture_manifest_sha256": hashlib.sha256(
            (ROOT / "fixtures/dev/synthetic-contract-v1/manifest.json").read_bytes()
        ).hexdigest(),
        "software_source_sha256": hashlib.sha256(
            b"".join(
                path.relative_to(ROOT).as_posix().encode("utf-8")
                + b"\0"
                + path.read_bytes().replace(b"\r\n", b"\n")
                for path in sorted((ROOT / "src").rglob("*.py"))
            )
        ).hexdigest(),
        "job": job_payload(service.database.job(run.id)),
        "usage": service.usage("doc_synthetic_msa_v1"),
    }
    path = directory / "result.json"
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "report": str(path),
                "status": result["job"]["status"],
                "calls": len(result["usage"]["calls"]),
                "error": result["job"]["error"],
            },
            indent=2,
        )
    )
    service.executor.shutdown(wait=True)
    return 1 if result["job"]["status"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
