import os
import re
from http.client import HTTPSConnection
from itertools import islice
from typing import Annotated, BinaryIO, Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query, Request, Response, UploadFile
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.exc import SQLAlchemyError

from app.answers import AnswerProviderUnavailable
from app.auth import CurrentUser, router as auth_router
from app.answer_batch_routes import internal_router as answer_batch_internal_router, router as answer_batch_router
from app.dashboard import router
from app.database import DatabaseConfigurationError, check_database
from app.dataset_questions import EvidenceInput, InvalidEvidenceError, QuestionInput, add_dataset_question, add_dataset_questions
from app.datasets import (
    UnknownDatasetError,
    UnknownDocumentError,
    create_dataset,
    create_dataset_version,
)
from app.demo import create_sample_dataset
from app.documents import (
    evidence_blocks,
    get_text_document,
    store_text_document,
)
from app.evaluation import (
    EmptyBenchmarkError,
    RetrievalEvaluation,
    UnknownEvaluationInputError,
    evaluate_retrieval,
)
from app.experiments import ExperimentOptions, UnknownExperimentError
from app.hosted_experiments import router as hosted_experiments_router, validate_hosted_experiment
from app.hosting import HOSTED_TEXT_LIMIT, hosted, reserve_usage
from app.ownership import require_dataset, require_version
from app.pdf_extraction import PdfExtractionError, extract_pdf
from app.retrieval import SearchHit, retrieve_passages

app = FastAPI(title="RAGOpt")
app.include_router(auth_router)
app.include_router(router)
app.include_router(hosted_experiments_router)
app.include_router(answer_batch_router)
app.include_router(answer_batch_internal_router)


@app.exception_handler(RequestValidationError)
async def handle_validation(request: Request, error: RequestValidationError) -> JSONResponse:
    if request.url.path in {"/api/auth/signup", "/api/auth/login"}:
        detail = (
            "Enter a valid email and a password between 12 and 128 characters."
            if request.url.path.endswith("/signup") else "Enter a valid email and password."
        )
        return JSONResponse(status_code=422, content={"detail": detail})
    return await request_validation_exception_handler(request, error)


@app.exception_handler(UnknownEvaluationInputError)
@app.exception_handler(UnknownExperimentError)
def handle_not_found(request: Request, error: Exception) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(error)})


@app.exception_handler(EmptyBenchmarkError)
def handle_empty_benchmark(request: Request, error: EmptyBenchmarkError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(error)})


@app.exception_handler(AnswerProviderUnavailable)
def handle_provider_unavailable(request: Request, error: AnswerProviderUnavailable) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(error)})


@app.exception_handler(SQLAlchemyError)
@app.exception_handler(DatabaseConfigurationError)
def handle_database_error(request: Request, error: Exception) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": "Database unavailable."})


class HealthResponse(BaseModel):
    status: Literal["ok"]


@app.get("/api/health")
def get_health() -> HealthResponse:
    return HealthResponse(status="ok")


@app.get("/api/health/db")
def get_database_health() -> HealthResponse:
    try:
        check_database()
    except (KeyError, SQLAlchemyError) as error:
        raise HTTPException(status_code=503, detail="Database unavailable.") from error

    return HealthResponse(status="ok")


BYTES_PER_MIB = 1024 * 1024
UPLOAD_LIMITS_MIB = {
    ".txt": 1,
    ".pdf": 10,
    ".md": 1,
    ".markdown": 1,
}


class DocumentUploadResponse(BaseModel):
    id: UUID
    filename: str


@app.post("/api/documents", status_code=201)
def upload_document(file: UploadFile, user: CurrentUser) -> DocumentUploadResponse:
    reserve_usage("uploads", user.id)
    filename = file.filename or ""
    return save_document_upload(filename, file.file, user.id)


def save_document_upload(filename: str, source: BinaryIO, user_id: UUID, document_id: UUID | None = None) -> DocumentUploadResponse:
    _, dot, suffix = filename.lower().rpartition(".")
    extension = dot + suffix if dot else ""
    limit_mib = UPLOAD_LIMITS_MIB.get(extension)
    if limit_mib is None:
        raise HTTPException(
            status_code=415,
            detail="Upload a .txt, .pdf, .md, or .markdown file.",
        )

    max_bytes = limit_mib * BYTES_PER_MIB
    contents = source.read(max_bytes + 1)
    if len(contents) > max_bytes:
        raise HTTPException(status_code=413, detail=f"File exceeds {limit_mib} MiB.")

    blocks = None
    try:
        if extension == ".pdf":
            extracted = extract_pdf(contents)
            text, blocks = extracted.text, extracted.blocks
        else:
            text = contents.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise HTTPException(
            status_code=400, detail="Save the file as UTF-8."
        ) from error
    except PdfExtractionError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    if not text.strip():
        raise HTTPException(status_code=400, detail="The file is empty.")
    if hosted() and len(text) > HOSTED_TEXT_LIMIT:
        raise HTTPException(413, f"Hosted documents support up to {HOSTED_TEXT_LIMIT:,} extracted characters.")

    try:
        document = store_text_document(filename, text, user_id, document_id=document_id, blocks=blocks)
    except (KeyError, SQLAlchemyError) as error:
        raise HTTPException(status_code=503, detail="Database unavailable.") from error

    return DocumentUploadResponse(id=document.id, filename=document.filename)


class EvidenceBlockView(BaseModel):
    page: int | None
    kind: Literal["text", "table_row"]
    start_offset: int
    end_offset: int
    text: str


class DocumentEvidenceView(BaseModel):
    blocks: list[EvidenceBlockView]
    next_offset: int | None


@app.get("/api/documents/{document_id}/evidence")
def get_document_evidence(
    document_id: UUID, user: CurrentUser, response: Response,
    q: Annotated[str, Query(max_length=200)] = "",
    offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=30)] = 12,
) -> DocumentEvidenceView:
    document = get_text_document(document_id, user.id)
    if document is None:
        raise HTTPException(404, "Document not found.")
    response.headers["Cache-Control"] = "private, no-store"
    term = q.strip().casefold()
    blocks = (
        EvidenceBlockView(**block, text=document.text[block["start_offset"]:block["end_offset"]])
        for block in evidence_blocks(document)
    )
    matches = (block for block in blocks if term in block.text.casefold())
    page = list(islice(matches, offset, offset + limit + 1))
    return DocumentEvidenceView(blocks=page[:limit], next_offset=offset + limit if len(page) > limit else None)


class HostedPdf(BaseModel):
    id: UUID
    filename: str = Field(min_length=5, max_length=255)


@app.post("/api/hosted/uploads/reserve")
def reserve_hosted_upload(user: CurrentUser) -> dict[str, UUID]:
    if not hosted():
        raise HTTPException(404, "Route not found.")
    reserve_usage("uploads", user.id)
    return {"owner_id": user.id}


@app.post("/api/hosted/uploads/pdf", status_code=201)
def import_hosted_pdf(request: HostedPdf, user: CurrentUser) -> DocumentUploadResponse:
    if not hosted():
        raise HTTPException(404, "Route not found.")
    if not request.filename.lower().endswith(".pdf"):
        raise HTTPException(415, "Upload a PDF file.")
    existing = get_text_document(request.id, user.id)
    if existing is not None:
        return DocumentUploadResponse(id=existing.id, filename=existing.filename)
    hostname = os.getenv("RAGOPT_BLOB_HOST", "")
    token = os.getenv("BLOB_READ_WRITE_TOKEN")
    if not token or not re.fullmatch(r"[A-Za-z0-9-]+\.private\.blob\.vercel-storage\.com", hostname):
        raise HTTPException(503, "Private PDF storage is unavailable.")
    blob = HTTPSConnection(hostname, timeout=20)
    try:
        blob.request("GET", f"/uploads/{user.id}/{request.id}.pdf", headers={"Authorization": f"Bearer {token}"})
        response = blob.getresponse()
        if response.status == 404:
            raise HTTPException(404, "The PDF upload was not found.")
        if response.status != 200:
            raise HTTPException(502, "Could not read the uploaded PDF.")
        return save_document_upload(request.filename, response, user.id, request.id)
    except OSError as error:
        raise HTTPException(502, "Could not read the uploaded PDF.") from error
    finally:
        blob.close()


@app.post("/api/hosted/sample", status_code=201)
def post_sample_dataset(user: CurrentUser) -> dict[str, UUID]:
    if not hosted():
        raise HTTPException(404, "Route not found.")
    reserve_usage("sample", user.id)
    dataset_id, version_id = create_sample_dataset(user.id)
    return {"dataset_id": dataset_id, "version_id": version_id}


class SearchRequest(BaseModel):
    document_id: UUID
    question: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=3, ge=1, le=20)


@app.post("/api/search")
def search_document(request: SearchRequest, user: CurrentUser) -> list[SearchHit]:
    reserve_usage("retrieval", user.id)
    question = request.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Enter a question.")

    try:
        document = get_text_document(request.document_id, user.id)
    except (KeyError, SQLAlchemyError) as error:
        raise HTTPException(status_code=503, detail="Database unavailable.") from error

    if document is None:
        raise HTTPException(status_code=404, detail="Upload the document again.")

    return retrieve_passages(document, question, request.top_k)


class DatasetCreateRequest(BaseModel):
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
    ]
    document_ids: set[UUID] = Field(min_length=1, max_length=100)


class DatasetCreateResponse(BaseModel):
    id: UUID
    name: str
    document_ids: list[UUID]


@app.post("/api/datasets", status_code=201)
def post_dataset(request: DatasetCreateRequest, user: CurrentUser) -> DatasetCreateResponse:
    try:
        dataset_id = create_dataset(request.name, request.document_ids, user.id)
    except UnknownDocumentError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (KeyError, SQLAlchemyError) as error:
        raise HTTPException(status_code=503, detail="Database unavailable.") from error

    return DatasetCreateResponse(
        id=dataset_id,
        name=request.name,
        document_ids=sorted(request.document_ids),
    )


class DatasetVersionResponse(BaseModel):
    id: UUID
    dataset_id: UUID
    fingerprint: str
    document_ids: list[UUID]
    question_count: int


@app.post("/api/datasets/{dataset_id}/versions", status_code=201)
def post_dataset_version(dataset_id: UUID, user: CurrentUser) -> DatasetVersionResponse:
    require_dataset(dataset_id, user.id)
    try:
        version = create_dataset_version(dataset_id)
    except UnknownDatasetError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (KeyError, SQLAlchemyError) as error:
        raise HTTPException(status_code=503, detail="Database unavailable.") from error

    return DatasetVersionResponse(
        id=version.id,
        dataset_id=dataset_id,
        fingerprint=version.fingerprint,
        document_ids=list(version.document_ids),
        question_count=version.question_count,
    )


class DatasetQuestionCreateRequest(BaseModel):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
    ]
    reference_answer: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]
    evidence: list[EvidenceInput] = Field(min_length=1, max_length=20)


class DatasetQuestionCreateResponse(BaseModel):
    id: UUID
    dataset_id: UUID


class DatasetQuestionImportRequest(BaseModel):
    questions: list[DatasetQuestionCreateRequest] = Field(min_length=1, max_length=250)


class DatasetQuestionImportResponse(BaseModel):
    dataset_id: UUID
    question_ids: list[UUID]


@app.post("/api/datasets/{dataset_id}/questions", status_code=201)
def post_dataset_question(
    dataset_id: UUID, request: DatasetQuestionCreateRequest, user: CurrentUser
) -> DatasetQuestionCreateResponse:
    require_dataset(dataset_id, user.id)
    try:
        question_id = add_dataset_question(
            dataset_id,
            request.question,
            request.reference_answer,
            request.evidence,
        )
    except UnknownDatasetError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except InvalidEvidenceError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except (KeyError, SQLAlchemyError) as error:
        raise HTTPException(status_code=503, detail="Database unavailable.") from error

    return DatasetQuestionCreateResponse(id=question_id, dataset_id=dataset_id)


@app.post("/api/datasets/{dataset_id}/questions/import", status_code=201)
def import_dataset_questions(
    dataset_id: UUID, request: DatasetQuestionImportRequest, user: CurrentUser
) -> DatasetQuestionImportResponse:
    require_dataset(dataset_id, user.id)
    try:
        question_ids = add_dataset_questions(dataset_id, [
            QuestionInput(
                item.question, item.reference_answer,
                item.evidence,
            ) for item in request.questions
        ])
    except UnknownDatasetError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except InvalidEvidenceError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    return DatasetQuestionImportResponse(dataset_id=dataset_id, question_ids=question_ids)


class RetrievalEvaluationRequest(BaseModel):
    dataset_version_id: UUID
    question_id: UUID
    top_k: int = Field(default=3, ge=1, le=20)


@app.post("/api/evaluations/retrieval")
def post_retrieval_evaluation(
    request: RetrievalEvaluationRequest, user: CurrentUser,
) -> RetrievalEvaluation:
    require_version(request.dataset_version_id, user.id)
    if hosted():
        validate_hosted_experiment(ExperimentOptions(dataset_version_id=request.dataset_version_id, trial_budget=1))
        reserve_usage("retrieval", user.id)
    try:
        return evaluate_retrieval(
            request.dataset_version_id, request.question_id, request.top_k
        )
    except UnknownEvaluationInputError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (KeyError, SQLAlchemyError) as error:
        raise HTTPException(status_code=503, detail="Database unavailable.") from error
