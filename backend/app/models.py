from datetime import date, datetime
from typing import Any, Literal, TypedDict
from uuid import UUID

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Integer, String, Text, Uuid, func, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class UsageRow(Base):
    __tablename__ = "hosted_usage"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    action: Mapped[str] = mapped_column(String(32), primary_key=True)
    scope: Mapped[str] = mapped_column(String(36), primary_key=True)
    count: Mapped[int] = mapped_column(Integer)


class UserRow(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EmailVerificationRow(Base):
    __tablename__ = "email_verifications"

    email: Mapped[str] = mapped_column(String(254), primary_key=True)
    code_hash: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    window_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sends: Mapped[int] = mapped_column(Integer, default=0)


class SessionRow(Base):
    __tablename__ = "user_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DocumentBlock(TypedDict):
    page: int | None
    kind: Literal["text", "table_row"]
    start_offset: int
    end_offset: int


class DocumentRow(Base):
    __tablename__ = "documents"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    filename: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    owner_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    blocks: Mapped[list[DocumentBlock] | None] = mapped_column(JSON(none_as_null=True))


class DatasetRow(Base):
    __tablename__ = "datasets"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    owner_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), index=True)


class DatasetDocumentRow(Base):
    __tablename__ = "dataset_documents"

    dataset_id: Mapped[UUID] = mapped_column(
        ForeignKey("datasets.id"), primary_key=True
    )
    document_id: Mapped[UUID] = mapped_column(
        ForeignKey("documents.id"), primary_key=True
    )


class VersionEvidence(TypedDict):
    document_id: str
    start_offset: int
    end_offset: int


class VersionQuestion(TypedDict):
    id: str
    question: str
    reference_answer: str | None
    evidence: list[VersionEvidence]


class DatasetVersionRow(Base):
    __tablename__ = "dataset_versions"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    dataset_id: Mapped[UUID] = mapped_column(ForeignKey("datasets.id"))
    fingerprint: Mapped[str] = mapped_column(String(64))
    questions: Mapped[list[VersionQuestion]] = mapped_column(
        JSON, server_default=text("'[]'")
    )


class DatasetVersionDocumentRow(Base):
    __tablename__ = "dataset_version_documents"

    version_id: Mapped[UUID] = mapped_column(
        ForeignKey("dataset_versions.id"), primary_key=True
    )
    document_id: Mapped[UUID] = mapped_column(
        ForeignKey("documents.id"), primary_key=True
    )


class DatasetQuestionRow(Base):
    __tablename__ = "dataset_questions"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    dataset_id: Mapped[UUID] = mapped_column(ForeignKey("datasets.id"))
    question: Mapped[str] = mapped_column(Text)
    reference_answer: Mapped[str | None] = mapped_column(Text)


class DatasetEvidenceRow(Base):
    __tablename__ = "dataset_evidence"

    question_id: Mapped[UUID] = mapped_column(
        ForeignKey("dataset_questions.id"), primary_key=True
    )
    document_id: Mapped[UUID] = mapped_column(
        ForeignKey("documents.id"), primary_key=True
    )
    start_offset: Mapped[int] = mapped_column(Integer, primary_key=True)
    end_offset: Mapped[int] = mapped_column(Integer, primary_key=True)


class ExperimentRow(Base):
    __tablename__ = "experiments"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    version_id: Mapped[UUID] = mapped_column(ForeignKey("dataset_versions.id"))
    options: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16))
    error: Mapped[str | None] = mapped_column(Text)
    recommendation: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TrialRow(Base):
    __tablename__ = "trials"

    experiment_id: Mapped[UUID] = mapped_column(ForeignKey("experiments.id"), primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSON)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)


class AnswerBatchRow(Base):
    __tablename__ = "answer_batches"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    experiment_id: Mapped[UUID] = mapped_column(ForeignKey("experiments.id"), index=True)
    model: Mapped[str] = mapped_column(Text)
    trial_numbers: Mapped[list[int]] = mapped_column(JSON)
    question_ids: Mapped[list[str]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16))
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AnswerBatchItemRow(Base):
    __tablename__ = "answer_batch_items"

    batch_id: Mapped[UUID] = mapped_column(ForeignKey("answer_batches.id", ondelete="CASCADE"), primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    trial_number: Mapped[int] = mapped_column(Integer)
    question_id: Mapped[UUID] = mapped_column(Uuid)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
