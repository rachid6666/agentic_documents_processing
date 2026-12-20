"""Document import, revision persistence, background dispatch, and review queries."""

from __future__ import annotations

import hashlib
import io
import json
import mimetypes
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from agentic_doc_correction.config import load_model_catalog
from agentic_doc_correction.contracts import (
    AssetReference,
    DocumentRevision,
    DocumentSnapshot,
    ProcessingSnapshot,
)
from agentic_doc_correction.correction import render_markdown
from agentic_doc_correction.ingestion import derive_sections, digest, import_revision, page_frames
from agentic_doc_correction.persistence import (
    AuditRow,
    CallRow,
    Database,
    DocumentRow,
    JobRow,
    identifier,
    now,
)
from agentic_doc_correction.settings import ROOT, Settings
from agentic_doc_correction.storage import LocalArtifactStore, safe_asset_name


def run_job(job_id: str, configuration: dict[str, Any]) -> None:
    from agentic_doc_correction.pipeline import CorrectionWorkflow

    settings = Settings.model_validate(configuration)
    database = Database(settings.database_url)
    try:
        with database.run_lock(job_id) as acquired:
            if not acquired:
                return
            if database.job(job_id).mode == "extraction":
                perform_extraction(database, settings, job_id)
            else:
                CorrectionWorkflow(database, settings).execute(job_id)
    except Exception as error:
        database.update_job(
            job_id,
            status="failed",
            error=str(error)[:2000],
            error_kind="configuration" if isinstance(error, ValueError) else "infrastructure",
        )
        raise
    finally:
        database.engine.dispose()


def job_payload(job: JobRow) -> dict[str, Any]:
    return {
        "elapsed_seconds": max(
            0,
            (
                datetime.fromisoformat(job.updated_at) - datetime.fromisoformat(job.created_at)
            ).total_seconds(),
        ),
        "elapsed_includes_queue": True,
        **{
            key: getattr(job, key)
            for key in (
                "id",
                "document_id",
                "base_revision_id",
                "result_revision_id",
                "profile_id",
                "mode",
                "status",
                "stage",
                "progress",
                "cancel_requested",
                "error",
                "error_kind",
                "created_at",
                "updated_at",
                "budget_amount",
                "reserved_amount",
                "spent_amount",
                "currency",
                "call_count",
                "events",
            )
        },
    }


def _image_asset(
    uri: str, content: bytes, previous: AssetReference | None = None
) -> AssetReference:
    sha = hashlib.sha256(content).hexdigest()
    if previous is not None and previous.uri == uri and previous.sha256 == sha:
        return previous
    return AssetReference(
        asset_id=f"asset_{digest(f'{uri}:{sha}')[:24]}",
        uri=uri,
        media_type=mimetypes.guess_type(uri)[0],
        sha256=sha,
    )


class DocumentService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.database = Database(settings.database_url)
        self.store = LocalArtifactStore(settings.artifact_root)
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="correction")

    def initialize(self) -> None:
        self.database.initialize()
        if self.settings.seed_fixture:
            self.seed_fixture()

    def document(self, document_id: str) -> DocumentRow:
        with self.database.sessions() as session:
            row = session.get(DocumentRow, document_id)
            if row is None:
                raise KeyError(document_id)
            return row

    def import_document(
        self,
        pdf: bytes,
        markdown: str,
        *,
        title: str,
        classification: str,
        metadata: dict[str, Any] | None = None,
        asset_files: dict[str, bytes] | None = None,
        markdown_bytes: bytes | None = None,
        metadata_bytes: bytes | None = None,
        assets_archive: bytes | None = None,
    ) -> DocumentRow:
        frames = page_frames(pdf)
        if not frames or len(frames) > self.settings.max_pages:
            raise ValueError("PDF page count exceeds the configured import limit")
        assets = asset_files or {}
        fingerprint = digest(
            json.dumps(
                {
                    "pdf": hashlib.sha256(pdf).hexdigest(),
                    "markdown": hashlib.sha256(
                        markdown_bytes if markdown_bytes is not None else markdown.encode("utf-8")
                    ).hexdigest(),
                    "metadata": metadata,
                    "metadata_bytes": hashlib.sha256(metadata_bytes).hexdigest()
                    if metadata_bytes is not None
                    else None,
                    "classification": classification,
                    "assets": {
                        name: hashlib.sha256(content).hexdigest()
                        for name, content in sorted(assets.items())
                    },
                },
                sort_keys=True,
            )
        )
        with self.database.sessions() as session:
            existing = session.scalar(
                select(DocumentRow).where(DocumentRow.fingerprint == fingerprint)
            )
            if existing is not None:
                return existing
        source = None
        if metadata and "document" in metadata and "revision" in metadata:
            source = DocumentSnapshot.model_validate(metadata)
        source_assets = {asset.uri: asset for asset in source.revision.assets} if source else {}
        document_id, revision_id = identifier("doc"), identifier("rev")
        registered: dict[str, AssetReference] = {}
        stored_assets: dict[str, Any] = {}
        for name, content in assets.items():
            name = safe_asset_name(name)
            reference = _image_asset(name, content, source_assets.get(name))
            registered[name] = reference
            stored_assets[name] = {
                "storage_key": self.store.put(content),
                "reference": reference.model_dump(mode="json"),
            }
        processing = ProcessingSnapshot(
            pipeline_version="application-1",
            config_version="manual-import-v1",
            provider="other",
            model_id="manual-markdown-import",
            model_profile_id="manual_import",
            data_classification=classification,
            data_residency="local",
            parameters={"model_called": False},
            source_mapping_version="1.0.0",
            created_with="document-import",
        )
        warnings: list[str] = []
        if source is not None:
            if source.document.original_pdf_sha256 != hashlib.sha256(pdf).hexdigest():
                raise ValueError("mapping metadata belongs to a different original PDF")
            if source.revision.content_sha256 != digest(markdown):
                raise ValueError("mapping metadata does not match the supplied raw Markdown")
            payload = source.revision.model_dump(mode="json")
            payload.update(
                document_id=document_id,
                revision_id=revision_id,
                revision_number=1,
                parent_revision_id=None,
                status="extracted",
                applied_operation_ids=[],
                model_call_ids=[],
                processing=processing.model_dump(mode="json"),
                validation_findings=[],
            )
            for block in payload["blocks"]:
                block.update(
                    document_id=document_id,
                    revision_id=revision_id,
                    original_markdown=block.get("original_markdown") or block["markdown"],
                )
                for fragment in block["source_fragments"]:
                    fragment["document_id"] = document_id
                    if fragment["page_index"] >= len(frames):
                        raise ValueError("source fragment references a missing PDF page")
                    if fragment["page_frame"] != frames[fragment["page_index"]].model_dump(
                        mode="json"
                    ):
                        raise ValueError("imported source page frame differs from the original PDF")
            for section in payload["sections"]:
                section.update(document_id=document_id, revision_id=revision_id)
            payload["assets"] = [asset.model_dump(mode="json") for asset in registered.values()]
            revision = DocumentRevision.model_validate(payload)
        else:
            if metadata and "pages" not in metadata:
                warnings.append(
                    "Unrecognized extraction metadata was retained unchanged. "
                    "PDF text alignment was used."
                )
            revision = import_revision(
                document_id,
                revision_id,
                markdown,
                pdf,
                registered,
                processing,
                metadata if metadata and "pages" in metadata else None,
            )
        row = DocumentRow(
            id=document_id,
            title=title[:300] or "Imported contract",
            fingerprint=fingerprint,
            original_pdf_key=self.store.put(pdf),
            raw_markdown_key=self.store.put(
                markdown_bytes if markdown_bytes is not None else markdown.encode("utf-8")
            ),
            metadata_key=self.store.put(
                metadata_bytes if metadata_bytes is not None else json.dumps(metadata).encode()
            )
            if metadata is not None
            else None,
            page_count=len(frames),
            classification=classification,
            raw_revision_id=revision_id,
            current_revision_id=revision_id,
            assets=stored_assets,
            warnings=warnings,
        )
        revision.metadata["input_artifacts"] = {
            "pdf": row.original_pdf_key,
            "markdown": row.raw_markdown_key,
            "metadata": row.metadata_key,
            "assets_zip": self.store.put(assets_archive) if assets_archive is not None else None,
        }
        try:
            with self.database.transaction() as session:
                session.add(row)
                session.flush()
                self.database.save_revision(session, revision)
        except IntegrityError:
            with self.database.sessions() as session:
                existing = session.scalar(
                    select(DocumentRow).where(DocumentRow.fingerprint == fingerprint)
                )
                if existing is None:
                    raise
                return existing
        return row

    def seed_fixture(self) -> None:
        root = ROOT / "fixtures/dev/synthetic-contract-v1"
        with self.database.sessions() as session:
            if session.get(DocumentRow, "doc_synthetic_msa_v1"):
                self.seed_fixture_audit()
                return
        raw = DocumentSnapshot.model_validate_json(
            (root / "raw.mapping.json").read_text(encoding="utf-8")
        )
        expected = DocumentSnapshot.model_validate_json(
            (root / "expected.mapping.json").read_text(encoding="utf-8")
        )
        raw_blocks = {block.block_id: block for block in raw.revision.blocks}
        for block in expected.revision.blocks:
            contributors = [
                raw_blocks[fragment.source_block_id].markdown
                for fragment in block.source_fragments
                if fragment.source_block_id in raw_blocks
            ]
            block.original_markdown = "\n\n".join(dict.fromkeys(contributors)) or block.markdown
        for block in raw.revision.blocks:
            block.original_markdown = block.markdown
        expected.revision.sections = derive_sections(
            expected.revision.blocks, expected.revision.revision_id, expected.revision.sections
        )
        image = expected.revision.assets[0]
        raw.revision.assets = [image]
        image_key = self.store.put((root / image.uri).read_bytes())
        row = DocumentRow(
            id=raw.document.document_id,
            title="Infrastructure Services Agreement",
            fingerprint=digest("reviewed-synthetic-contract-v1"),
            original_pdf_key=self.store.put((root / "source.pdf").read_bytes()),
            raw_markdown_key=self.store.put((root / "raw.md").read_bytes()),
            page_count=2,
            raw_revision_id=raw.revision.revision_id,
            current_revision_id=expected.revision.revision_id,
            classification="public",
            fixture=True,
            assets={
                image.uri: {"storage_key": image_key, "reference": image.model_dump(mode="json")}
            },
            warnings=[],
        )
        with self.database.transaction() as session:
            session.add(row)
            session.flush()
            self.database.save_revision(session, raw.revision)
            self.database.save_revision(session, expected.revision)
        self.seed_fixture_audit()

    def seed_fixture_audit(self) -> None:
        root = ROOT / "fixtures/dev/synthetic-contract-v1"
        proposal = json.loads((root / "expected.operations.json").read_text(encoding="utf-8"))
        with self.database.transaction() as session:
            run_id = "run_reviewed_synthetic_fixture_v1"
            if session.get(JobRow, run_id) is not None:
                return
            document = session.get(DocumentRow, "doc_synthetic_msa_v1")
            if document is None:
                return
            session.add(
                JobRow(
                    id=run_id,
                    document_id=document.id,
                    submission_key=digest(run_id),
                    base_revision_id=proposal["base_revision_id"],
                    result_revision_id=document.current_revision_id,
                    profile_id="qwen_local",
                    mode="manual_fixture",
                    status="completed",
                    stage="Manually specified fixture",
                    progress=100,
                    budget_amount="0",
                    currency=self.settings.currency,
                    events=[{"kind": "manual_fixture", "model_called": False}],
                    checkpoint={},
                )
            )
            session.flush()
            session.add_all(
                AuditRow(
                    id="audit_" + digest(run_id + operation["operation_id"])[:32],
                    job_id=run_id,
                    document_id=document.id,
                    payload=operation,
                )
                for operation in proposal["operations"]
            )

    def start_run(
        self,
        document_id: str,
        profile_id: str,
        mode: str,
        idempotency_key: str,
        *,
        dispatch: bool = True,
    ) -> JobRow:
        document = self.document(document_id)
        catalog = load_model_catalog(self.settings.model_catalog_path)
        if mode == "extraction" and self.settings.extraction_backend == "docling":
            profile_id = "docling_local"
        else:
            catalog.get(profile_id)
        if mode != "extraction" and not self.database.revision(document.raw_revision_id).blocks:
            raise ValueError("Import raw Markdown or run PDF extraction before correction.")
        key = digest(f"{document_id}:{idempotency_key}")
        try:
            with self.database.transaction() as session:
                existing = session.scalar(select(JobRow).where(JobRow.submission_key == key))
                if existing is not None:
                    return existing
                row = JobRow(
                    id=identifier("run"),
                    document_id=document_id,
                    submission_key=key,
                    base_revision_id=document.raw_revision_id,
                    profile_id=profile_id,
                    mode=mode,
                    budget_amount=self.settings.document_budget,
                    currency=self.settings.currency,
                    checkpoint={},
                    events=[],
                )
                session.add(row)
                session.flush()
        except IntegrityError:
            with self.database.sessions() as session:
                existing = session.scalar(select(JobRow).where(JobRow.submission_key == key))
                if existing is None:
                    raise
                return existing
        if dispatch:
            self.dispatch(row.id)
        return self.database.job(row.id)

    def dispatch(self, job_id: str) -> None:
        try:
            configuration = self.settings.model_dump(mode="json", exclude={"access_token"})
            if self.settings.job_backend == "rq":
                from redis import Redis
                from rq import Queue, Retry

                Queue(
                    "document-correction", connection=Redis.from_url(self.settings.redis_url)
                ).enqueue(
                    run_job,
                    job_id,
                    configuration,
                    job_id=job_id,
                    job_timeout=self.settings.max_run_seconds + 60,
                    retry=Retry(max=2, interval=[10, 30]),
                )
            else:
                self.executor.submit(run_job, job_id, configuration)
        except Exception:
            self.database.update_job(
                job_id,
                status="failed",
                error_kind="infrastructure",
                error=(
                    "The background queue is unavailable. Start Redis/worker and resume this run."
                ),
            )

    def usage(self, document_id: str) -> dict[str, Any]:
        with self.database.sessions() as session:
            records = [
                row.payload
                for row in session.scalars(
                    select(CallRow).where(CallRow.document_id == document_id)
                )
            ]
            jobs = [
                job_payload(row)
                for row in session.scalars(
                    select(JobRow)
                    .where(JobRow.document_id == document_id)
                    .order_by(JobRow.created_at.desc())
                )
            ]
        totals: dict[str, Decimal] = {}
        stages: dict[str, dict[str, Decimal]] = {}
        models: dict[str, dict[str, Decimal]] = {}
        unknown = 0
        repair_cost: dict[str, Decimal] = {}
        for record in records:
            cost = record["cost"]
            if not cost["known"]:
                unknown += 1
                continue
            currency, amount = cost["currency"], Decimal(cost["total_cost"])
            totals[currency] = totals.get(currency, Decimal(0)) + amount
            bucket = stages.setdefault(record["stage"], {})
            bucket[currency] = bucket.get(currency, Decimal(0)) + amount
            model_bucket = models.setdefault(f"{record['provider']}/{record['model_id']}", {})
            model_bucket[currency] = model_bucket.get(currency, Decimal(0)) + amount
            if record.get("repair_attempt_index", 0):
                repair_cost[currency] = repair_cost.get(currency, Decimal(0)) + amount
        pages = self.document(document_id).page_count
        return {
            "calls": records,
            "runs": jobs,
            "totals": {key: str(value) for key, value in totals.items()},
            "by_stage": {
                stage: {key: str(value) for key, value in values.items()}
                for stage, values in stages.items()
            },
            "repair_cost": {key: str(value) for key, value in repair_cost.items()},
            "by_model": {
                model: {key: str(value) for key, value in values.items()}
                for model, values in models.items()
            },
            "unknown_cost_calls": unknown,
            "cost_per_page": {key: str(value / max(1, pages)) for key, value in totals.items()},
            "latency_ms": sum(record.get("latency_ms") or 0 for record in records),
        }

    def export(self, document_id: str) -> bytes:
        document = self.document(document_id)
        revision = self.database.revision(document.current_revision_id)
        usage = self.usage(document_id)
        with self.database.sessions() as session:
            edits = [
                row.payload
                for row in session.scalars(
                    select(AuditRow).where(AuditRow.document_id == document_id)
                )
            ]
        buffer = io.BytesIO()
        with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
            archive.writestr("document.md", render_markdown(revision.blocks, anchors=True))
            archive.writestr("source-mapping.json", revision.model_dump_json(indent=2))
            archive.writestr(
                "correction-report.json",
                json.dumps(
                    {
                        "revision_id": revision.revision_id,
                        "edits": edits,
                        "validation_findings": [
                            finding.model_dump(mode="json")
                            for finding in revision.validation_findings
                        ],
                    },
                    indent=2,
                ),
            )
            archive.writestr("cost-report.json", json.dumps(usage, indent=2))
            for uri, asset in document.assets.items():
                archive.writestr(safe_asset_name(uri), self.store.read(asset["storage_key"]))
        return buffer.getvalue()


def perform_extraction(database: Database, settings: Settings, job_id: str) -> None:
    import base64

    from agentic_doc_correction.config import DataClassification, extraction_profile
    from agentic_doc_correction.gateway import ExtractionConfigurationError, ModelGateway
    from agentic_doc_correction.providers import MessageRole, ModelRequest, ProviderMessage

    job = database.job(job_id)
    if job.status in {"completed", "review_required", "cancelled"}:
        return
    store = LocalArtifactStore(settings.artifact_root)
    try:
        with database.sessions() as session:
            document = session.get(DocumentRow, job.document_id)
            if document is None:
                raise ValueError("document is unavailable")
        if job.cancel_requested:
            database.update_job(job_id, status="cancelled", stage="Cancelled before extraction")
            return
        if settings.extraction_backend == "docling":
            from agentic_doc_correction.local_extraction import extract_pdf

            processing = ProcessingSnapshot(
                pipeline_version="application-1",
                config_version="docling-import-v1",
                provider="other",
                model_id="docling",
                model_profile_id="docling_local",
                data_classification=document.classification,
                data_residency="local",
                parameters={"api_spend": "0", "mapping": "pdf_text_alignment"},
                source_mapping_version="1.0.0",
                created_with="docling-local-adapter",
            )
            database.update_job(
                job_id, status="running", stage="Extracting with Docling", progress=10
            )
            response_key = job.checkpoint.get("docling_response_key")
            if response_key:
                result = json.loads(store.read(response_key))
            else:
                result = extract_pdf(store.read(document.original_pdf_key))
                response_key = store.put(json.dumps(result).encode("utf-8"))
                database.update_job(
                    job_id, checkpoint={"docling_response_key": response_key}, progress=65
                )
        else:
            profile = extraction_profile(
                load_model_catalog(settings.model_catalog_path),
                DataClassification(document.classification),
            )
            processing = ProcessingSnapshot(
                pipeline_version="application-1",
                config_version="ocr-import-v1",
                provider="mistral",
                model_id=profile.model_id,
                model_profile_id=profile.profile_id,
                data_classification=document.classification,
                data_residency="eu",
                parameters={"include_blocks": True},
                source_mapping_version="1.0.0",
                created_with="mistral-ocr-adapter",
            )
            database.update_job(
                job_id, status="running", stage="Extracting with Mistral", progress=10
            )
            request = ModelRequest(
                call_id=identifier("request"),
                workflow_run_id=job_id,
                node_id="extract_pdf",
                document_id=document.id,
                input_revision_id=job.base_revision_id,
                model_profile_id=profile.profile_id,
                messages=[
                    ProviderMessage(role=MessageRole.USER, content="Extract the supplied PDF.")
                ],
                max_input_tokens=profile.input_token_budget,
                max_output_tokens=profile.output_token_budget,
            )
            if job.checkpoint.get("extraction_response_key"):
                response_key = job.checkpoint["extraction_response_key"]
                result = json.loads(store.read(response_key))
            else:
                result = ModelGateway(database, settings).extract(
                    request,
                    profile,
                    processing,
                    store.read(document.original_pdf_key),
                    document.page_count,
                )
                response_key = store.put(json.dumps(result).encode("utf-8"))
                database.update_job(
                    job_id, checkpoint={"extraction_response_key": response_key}, progress=65
                )
        if database.job(job_id).cancel_requested:
            raise InterruptedError("Cancelled after saving the extraction response.")
        markdown = "\n\n".join(page["markdown"] for page in result.get("pages", [])) + "\n"
        if not markdown.strip():
            raise ValueError("Extraction returned no Markdown pages.")
        parent = database.revision(document.raw_revision_id)
        previous_assets = {asset.uri: asset for asset in parent.assets}
        registered: dict[str, AssetReference] = {}
        stored_assets = dict(document.assets)
        total_assets = 0
        for page in result["pages"]:
            for image in page.get("images", []):
                encoded = image.get("image_base64")
                if not encoded:
                    continue
                name = safe_asset_name(image["id"])
                data = base64.b64decode(encoded.split(",", 1)[-1], validate=True)
                total_assets += len(data)
                if (
                    total_assets > settings.upload_limit_bytes
                    or len(registered) >= settings.max_asset_count
                ):
                    raise ValueError("extracted images exceed configured asset limits")
                asset = _image_asset(name, data, registered.get(name) or previous_assets.get(name))
                if name in registered and registered[name] != asset:
                    raise ValueError(f"Extracted image {name} has conflicting content.")
                registered[name] = asset
                stored_assets[name] = {
                    "storage_key": store.put(data),
                    "reference": asset.model_dump(mode="json"),
                }
        revision = import_revision(
            document.id,
            "rev_" + digest(job_id + ":extracted")[:32],
            markdown,
            store.read(document.original_pdf_key),
            registered,
            processing,
            {} if settings.extraction_backend == "docling" else result,
        )
        values = revision.model_dump(mode="json")
        values.update(
            revision_number=parent.revision_number + 1,
            parent_revision_id=parent.revision_id,
            artifact_uri=store.put(markdown.encode("utf-8")),
            metadata={"extraction_response_key": response_key},
        )
        with database.sessions() as session:
            values["model_call_ids"] = list(
                session.scalars(select(CallRow.id).where(CallRow.job_id == job_id))
            )
        revision = DocumentRevision.model_validate(values)
        with database.transaction() as session:
            database.save_revision(session, revision)
            row = session.get(DocumentRow, document.id)
            if row is None:
                raise ValueError("document is unavailable")
            row.raw_revision_id = revision.revision_id
            row.current_revision_id = revision.revision_id
            row.assets = stored_assets
            stored_job = session.get(JobRow, job_id)
            if stored_job is None:
                raise ValueError("run is unavailable")
            stored_job.status = "completed"
            stored_job.stage = "Extraction ready for correction"
            stored_job.progress = 100
            stored_job.result_revision_id = revision.revision_id
            stored_job.updated_at = now()
    except ExtractionConfigurationError as error:
        database.update_job(
            job_id,
            status="failed",
            stage="Mistral setup required",
            error=str(error)[:2000],
            error_kind="configuration",
        )
    except InterruptedError as error:
        database.update_job(job_id, status="cancelled", error=str(error), error_kind="cancelled")
    except Exception as error:
        database.update_job(
            job_id,
            status="failed",
            error=str(error)[:2000],
            error_kind="provider" if type(error).__name__ == "ProviderFailure" else "extraction",
        )
