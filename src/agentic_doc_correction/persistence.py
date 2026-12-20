"""PostgreSQL persistence with a SQLite quick-start and test configuration."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    event,
    select,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool

from agentic_doc_correction.contracts import DocumentRevision


def identifier(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


def now() -> str:
    return datetime.now(UTC).isoformat()


class Base(DeclarativeBase):
    pass


class DocumentRow(Base):
    __tablename__ = "documents"
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)
    original_pdf_key: Mapped[str] = mapped_column(Text)
    raw_markdown_key: Mapped[str] = mapped_column(Text)
    metadata_key: Mapped[str | None] = mapped_column(Text)
    page_count: Mapped[int] = mapped_column(Integer)
    classification: Mapped[str] = mapped_column(String(30), default="public")
    raw_revision_id: Mapped[str] = mapped_column(String(128))
    current_revision_id: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[str] = mapped_column(String(64), default=now)
    fixture: Mapped[bool] = mapped_column(Boolean, default=False)
    assets: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    warnings: Mapped[list[str]] = mapped_column(JSON, default=list)


class RevisionRow(Base):
    __tablename__ = "document_revisions"
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)


class BlockRow(Base):
    __tablename__ = "document_blocks"
    revision_id: Mapped[str] = mapped_column(ForeignKey("document_revisions.id"), primary_key=True)
    block_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    order_index: Mapped[int] = mapped_column(Integer, index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)


class JobRow(Base):
    __tablename__ = "correction_jobs"
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True)
    submission_key: Mapped[str] = mapped_column(String(64), unique=True)
    base_revision_id: Mapped[str] = mapped_column(String(128))
    result_revision_id: Mapped[str | None] = mapped_column(String(128))
    profile_id: Mapped[str] = mapped_column(String(128))
    mode: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(30), default="queued")
    stage: Mapped[str] = mapped_column(String(80), default="queued")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(Text)
    error_kind: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(64), default=now)
    updated_at: Mapped[str] = mapped_column(String(64), default=now)
    budget_amount: Mapped[str] = mapped_column(String(64), default="5.00")
    reserved_amount: Mapped[str] = mapped_column(String(64), default="0")
    spent_amount: Mapped[str] = mapped_column(String(64), default="0")
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    call_count: Mapped[int] = mapped_column(Integer, default=0)
    checkpoint: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    events: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)


class CallRow(Base):
    __tablename__ = "model_calls"
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("correction_jobs.id"), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)


class AuditRow(Base):
    __tablename__ = "operation_audit"
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("correction_jobs.id"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)


class CacheRow(Base):
    __tablename__ = "model_cache"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    call_id: Mapped[str] = mapped_column(String(128))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)


class Database:
    _run_locks: ClassVar[dict[str, threading.Lock]] = {}
    _lock_guard = threading.Lock()

    def __init__(self, url: str) -> None:
        options: dict[str, Any] = {"pool_pre_ping": True}
        if url.startswith("sqlite"):
            if url != "sqlite://":
                Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
            options["connect_args"] = {"check_same_thread": False, "timeout": 30}
            if url == "sqlite://":
                options["poolclass"] = StaticPool
        self.engine = create_engine(url, **options)
        if url.startswith("sqlite"):

            @event.listens_for(self.engine, "connect")
            def sqlite_foreign_keys(connection: Any, record: Any) -> None:
                connection.execute("PRAGMA foreign_keys=ON")
                connection.execute("PRAGMA journal_mode=WAL")

        self.sessions = sessionmaker(self.engine, expire_on_commit=False)

    def initialize(self) -> None:
        Base.metadata.create_all(self.engine)

    @contextmanager
    def run_lock(self, job_id: str) -> Iterator[bool]:
        if self.engine.dialect.name == "postgresql":
            with self.engine.connect() as connection:
                locked = bool(
                    connection.execute(
                        text("SELECT pg_try_advisory_lock(hashtext(:job))"), {"job": job_id}
                    ).scalar()
                )
                try:
                    yield locked
                finally:
                    if locked:
                        connection.execute(
                            text("SELECT pg_advisory_unlock(hashtext(:job))"), {"job": job_id}
                        )
        else:
            with self._lock_guard:
                lock = self._run_locks.setdefault(job_id, threading.Lock())
            acquired = lock.acquire(blocking=False)
            try:
                yield acquired
            finally:
                if acquired:
                    lock.release()

    @contextmanager
    def transaction(self) -> Iterator[Session]:
        with self.sessions.begin() as session:
            yield session

    def revision(self, revision_id: str) -> DocumentRevision:
        with self.sessions() as session:
            row = session.get(RevisionRow, revision_id)
            if row is None:
                raise KeyError(revision_id)
            return DocumentRevision.model_validate(row.payload)

    def save_revision(self, session: Session, revision: DocumentRevision) -> None:
        if session.get(RevisionRow, revision.revision_id) is not None:
            return
        session.add(
            RevisionRow(
                id=revision.revision_id,
                document_id=revision.document_id,
                payload=revision.model_dump(mode="json"),
            )
        )
        session.flush()
        session.add_all(
            BlockRow(
                revision_id=revision.revision_id,
                block_id=block.block_id,
                order_index=block.order_index,
                payload=block.model_dump(mode="json"),
            )
            for block in revision.blocks
        )

    def job(self, job_id: str) -> JobRow:
        with self.sessions() as session:
            row = session.get(JobRow, job_id)
            if row is None:
                raise KeyError(job_id)
            return row

    def update_job(self, job_id: str, **values: Any) -> None:
        with self.transaction() as session:
            row = session.execute(
                select(JobRow).where(JobRow.id == job_id).with_for_update()
            ).scalar_one()
            for key, value in values.items():
                setattr(row, key, value)
            row.updated_at = now()
