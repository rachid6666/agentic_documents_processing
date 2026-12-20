"""FastAPI application for immutable imports, background correction, and saved review data."""

from __future__ import annotations

import base64
import json
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from agentic_doc_correction.config import effective_profile, extraction_profile, load_model_catalog
from agentic_doc_correction.contracts import ProviderName
from agentic_doc_correction.correction import render_markdown
from agentic_doc_correction.gateway import ModelGateway
from agentic_doc_correction.persistence import AuditRow, DocumentRow, identifier
from agentic_doc_correction.service import DocumentService, job_payload
from agentic_doc_correction.settings import Settings
from agentic_doc_correction.storage import unpack_assets


class StartRun(BaseModel):
    profile_id: str | None = Field(default=None, min_length=1)
    mode: Literal["model", "deterministic"] = "model"
    idempotency_key: str = Field(default_factory=lambda: identifier("submission"), max_length=200)


class StartExtraction(BaseModel):
    idempotency_key: str = Field(default_factory=lambda: identifier("extract"), max_length=200)


def create_app(settings: Settings | None = None) -> FastAPI:
    configuration = settings or Settings.from_environment()
    service = DocumentService(configuration)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        service.initialize()
        yield
        service.executor.shutdown(wait=False, cancel_futures=True)
        service.database.engine.dispose()

    app = FastAPI(title="Document Correction Review", version="0.2.0", lifespan=lifespan)
    app.state.service = service

    def authorize(authorization: str | None = Header(default=None)) -> None:
        import hmac

        if configuration.access_token and not hmac.compare_digest(
            authorization or "", "Bearer " + configuration.access_token
        ):
            raise HTTPException(401, "A backend access token is required.")

    @app.exception_handler(KeyError)
    async def missing(request: Any, error: KeyError) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content={"detail": "The requested document, revision, or job was not found."},
        )

    @app.exception_handler(ValueError)
    async def invalid(request: Any, error: ValueError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(error)[:2000]})

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/config", dependencies=[Depends(authorize)])
    def config() -> dict[str, Any]:
        catalog = load_model_catalog(configuration.model_catalog_path)
        profiles = [
            effective_profile(profile)
            for profile in catalog.profiles
            if profile.enabled and profile.provider is not ProviderName.MISTRAL
        ]
        if configuration.extraction_backend == "docling":
            from agentic_doc_correction.local_extraction import setup_issues

            setup_errors = setup_issues()
            extraction_model = "Docling (local)"
        else:
            ocr_profile = extraction_profile(catalog)
            setup_errors, _ = ModelGateway(service.database, configuration).extraction_setup(
                ocr_profile
            )
            extraction_model = ocr_profile.model_id
        return {
            "profiles": [
                {
                    "id": profile.profile_id,
                    "name": profile.display_name,
                    "provider": profile.provider.value,
                    "model": profile.model_id,
                    "residency": profile.data_residency.value,
                }
                for profile in profiles
            ],
            "default_profile": os.getenv("MODEL_PROFILE", catalog.default_profile),
            "extraction_model": extraction_model,
            "extraction_backend": configuration.extraction_backend,
            "extraction_setup": {"ready": not setup_errors, "issues": setup_errors},
            "job_backend": configuration.job_backend,
            "currency": configuration.currency,
            "document_budget": configuration.document_budget,
        }

    @app.get("/api/documents", dependencies=[Depends(authorize)])
    def documents() -> list[dict[str, Any]]:
        with service.database.sessions() as session:
            rows = list(
                session.scalars(select(DocumentRow).order_by(DocumentRow.created_at.desc()))
            )
        return [
            {
                "id": row.id,
                "title": row.title,
                "page_count": row.page_count,
                "fixture": row.fixture,
                "classification": row.classification,
                "revision_id": row.current_revision_id,
                "created_at": row.created_at,
            }
            for row in rows
        ]

    @app.post("/api/documents", dependencies=[Depends(authorize)], status_code=201)
    async def upload(
        pdf: Annotated[UploadFile, File()],
        markdown: Annotated[UploadFile | None, File()] = None,
        metadata: Annotated[UploadFile | None, File()] = None,
        assets: Annotated[UploadFile | None, File()] = None,
        title: str = Form("Imported contract"),
        classification: Literal["public", "internal", "confidential"] = Form("public"),
        extract_markdown: bool = Form(
            False, description="Queue PDF extraction for a PDF without Markdown."
        ),
    ) -> dict[str, Any]:
        async def read_limited(file: UploadFile) -> bytes:
            content = await file.read(configuration.upload_limit_bytes + 1)
            if len(content) > configuration.upload_limit_bytes:
                raise HTTPException(413, "Upload exceeds the configured file-size limit.")
            return content

        pdf_bytes = await read_limited(pdf)
        if not pdf_bytes.startswith(b"%PDF-"):
            raise HTTPException(415, "A valid PDF is required.")
        raw_markdown = await read_limited(markdown) if markdown else b""
        text = raw_markdown.decode("utf-8-sig")
        raw_metadata = await read_limited(metadata) if metadata else None
        metadata_payload = json.loads(raw_metadata) if raw_metadata is not None else None
        if metadata_payload is not None and not isinstance(metadata_payload, dict):
            raise ValueError("extraction metadata must be a JSON object")
        raw_assets = await read_limited(assets) if assets else None
        asset_files = (
            unpack_assets(
                raw_assets,
                max_bytes=configuration.upload_limit_bytes,
                max_count=configuration.max_asset_count,
            )
            if raw_assets is not None
            else None
        )
        row = service.import_document(
            pdf_bytes,
            text,
            title=title,
            classification=classification,
            metadata=metadata_payload,
            asset_files=asset_files,
            markdown_bytes=raw_markdown,
            metadata_bytes=raw_metadata,
            assets_archive=raw_assets,
        )
        extraction_run = None
        if (
            extract_markdown
            and not text.strip()
            and not service.database.revision(row.raw_revision_id).blocks
        ):
            extraction_run = job_payload(
                service.start_run(
                    row.id, "mistral_eu", "extraction", f"pdf-extraction:{row.raw_revision_id}"
                )
            )
        return {
            "id": row.id,
            "revision_id": row.current_revision_id,
            "warnings": row.warnings,
            "extraction_run": extraction_run,
        }

    @app.get("/api/documents/{document_id}/structure", dependencies=[Depends(authorize)])
    def structure(document_id: str, revision_id: str | None = None) -> dict[str, Any]:
        document = service.document(document_id)
        revision = service.database.revision(revision_id or document.current_revision_id)
        if revision.document_id != document_id:
            raise HTTPException(404, "Revision does not belong to this document.")
        return {
            "document_id": document.id,
            "title": document.title,
            "revision_id": revision.revision_id,
            "raw_revision_id": document.raw_revision_id,
            "fixture": document.fixture,
            "page_count": document.page_count,
            "sections": [section.model_dump(mode="json") for section in revision.sections],
            "block_count": len(revision.blocks),
            "findings": [
                finding.model_dump(mode="json") for finding in revision.validation_findings
            ],
            "warnings": document.warnings,
            "processing": revision.processing.model_dump(mode="json"),
        }

    @app.get(
        "/api/documents/{document_id}/sections/{section_id}", dependencies=[Depends(authorize)]
    )
    def section(
        document_id: str, section_id: str, revision_id: str, offset: int = 0, limit: int = 100
    ) -> dict[str, Any]:
        service.document(document_id)
        revision = service.database.revision(revision_id)
        if revision.document_id != document_id:
            raise HTTPException(404, "Revision does not belong to this document.")
        selected = next(
            (section for section in revision.sections if section.section_id == section_id), None
        )
        if selected is None and section_id != "document":
            raise HTTPException(409, "Section mapping is stale. Refresh the document revision.")
        start, count = max(0, offset), max(1, min(200, limit))
        allowed = (
            set(selected.block_ids)
            if selected is not None
            else {block.block_id for block in revision.blocks}
        )
        blocks = [block for block in revision.blocks if block.block_id in allowed]
        return {
            "revision_id": revision_id,
            "section": selected.model_dump(mode="json") if selected is not None else None,
            "blocks": [block.model_dump(mode="json") for block in blocks[start : start + count]],
            "total": len(blocks),
            "offset": start,
        }

    @app.get(
        "/api/documents/{document_id}/blocks/{block_id}/sources", dependencies=[Depends(authorize)]
    )
    def block_sources(document_id: str, block_id: str, revision_id: str) -> dict[str, Any]:
        service.document(document_id)
        revision = service.database.revision(revision_id)
        block = next((block for block in revision.blocks if block.block_id == block_id), None)
        if revision.document_id != document_id or block is None:
            raise HTTPException(409, "Block mapping is stale or unavailable.")
        return {
            "revision_id": revision_id,
            "block_id": block_id,
            "precision": block.mapping_precision.value,
            "unresolved_reason": block.unresolved_reason,
            "fragments": [fragment.model_dump(mode="json") for fragment in block.source_fragments],
        }

    @app.get("/api/documents/{document_id}/pdf", dependencies=[Depends(authorize)])
    def original_pdf(document_id: str) -> FileResponse:
        document = service.document(document_id)
        return FileResponse(
            service.store.path(document.original_pdf_key),
            media_type="application/pdf",
            headers={"Content-Disposition": "inline", "X-Content-Type-Options": "nosniff"},
        )

    @app.get("/api/documents/{document_id}/pdf-preview", dependencies=[Depends(authorize)])
    def pdf_preview(document_id: str) -> JSONResponse:
        document = service.document(document_id)
        # JSON keeps browser download handlers from taking over the embedded preview.
        data = base64.b64encode(service.store.read(document.original_pdf_key)).decode("ascii")
        return JSONResponse(
            {"data": data},
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    @app.get(
        "/api/documents/{document_id}/assets/{asset_path:path}", dependencies=[Depends(authorize)]
    )
    def image_asset(document_id: str, asset_path: str) -> Response:
        document = service.document(document_id)
        asset = document.assets.get(asset_path)
        if asset is None:
            raise HTTPException(404, "Image asset is unavailable.")
        return Response(
            service.store.read(asset["storage_key"]),
            media_type=asset["reference"].get("media_type") or "application/octet-stream",
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @app.post(
        "/api/documents/{document_id}/runs", dependencies=[Depends(authorize)], status_code=202
    )
    def start(document_id: str, body: StartRun) -> dict[str, Any]:
        profile_id = (
            body.profile_id
            or os.getenv("MODEL_PROFILE")
            or load_model_catalog(configuration.model_catalog_path).default_profile
        )
        return job_payload(
            service.start_run(document_id, profile_id, body.mode, body.idempotency_key)
        )

    @app.get("/api/runs/{job_id}", dependencies=[Depends(authorize)])
    def progress(job_id: str) -> dict[str, Any]:
        return job_payload(service.database.job(job_id))

    @app.post(
        "/api/documents/{document_id}/extract", dependencies=[Depends(authorize)], status_code=202
    )
    def extract(document_id: str, body: StartExtraction | None = None) -> dict[str, Any]:
        return job_payload(
            service.start_run(
                document_id, "mistral_eu", "extraction", (body or StartExtraction()).idempotency_key
            )
        )

    @app.post("/api/runs/{job_id}/cancel", dependencies=[Depends(authorize)])
    def cancel(job_id: str) -> dict[str, Any]:
        service.database.job(job_id)
        service.database.update_job(job_id, cancel_requested=True)
        return job_payload(service.database.job(job_id))

    @app.post("/api/runs/{job_id}/resume", dependencies=[Depends(authorize)], status_code=202)
    def resume(job_id: str) -> dict[str, Any]:
        job = service.database.job(job_id)
        if job.status not in {"failed", "cancelled"}:
            raise HTTPException(409, "Only interrupted or failed jobs can be resumed.")
        profile_id = (
            "docling_local"
            if job.mode == "extraction" and configuration.extraction_backend == "docling"
            else job.profile_id
        )
        service.database.update_job(
            job_id,
            cancel_requested=False,
            status="queued",
            stage="queued",
            error=None,
            error_kind=None,
            profile_id=profile_id,
        )
        service.dispatch(job_id)
        return job_payload(service.database.job(job_id))

    @app.get("/api/documents/{document_id}/edits", dependencies=[Depends(authorize)])
    def edits(document_id: str) -> list[dict[str, Any]]:
        service.document(document_id)
        with service.database.sessions() as session:
            return [
                row.payload
                for row in session.scalars(
                    select(AuditRow).where(AuditRow.document_id == document_id)
                )
            ]

    @app.get("/api/documents/{document_id}/usage", dependencies=[Depends(authorize)])
    def usage(document_id: str) -> dict[str, Any]:
        return service.usage(document_id)

    @app.get("/api/documents/{document_id}/export", dependencies=[Depends(authorize)])
    def export(document_id: str, format: Literal["zip", "markdown", "mapping"] = "zip") -> Response:
        document = service.document(document_id)
        revision = service.database.revision(document.current_revision_id)
        if not revision.blocks:
            raise HTTPException(409, "Markdown is pending. Complete extraction before exporting.")
        if format == "markdown":
            return Response(
                render_markdown(revision.blocks, anchors=True),
                media_type="text/markdown",
                headers={"Content-Disposition": 'attachment; filename="document.md"'},
            )
        if format == "mapping":
            return Response(revision.model_dump_json(indent=2), media_type="application/json")
        return Response(
            service.export(document_id),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="document-review.zip"'},
        )

    return app


app = create_app()
