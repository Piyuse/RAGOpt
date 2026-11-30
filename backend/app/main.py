from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.exc import SQLAlchemyError

from app.answers import AnswerProviderUnavailable
from app.dashboard import router
from app.database import DatabaseConfigurationError, check_database
from app.dataset_questions import InvalidEvidenceError, QuestionInput, add_dataset_question, add_dataset_questions
from app.datasets import (
    UnknownDatasetError,
    UnknownDocumentError,
    create_dataset,
    create_dataset_version,
)
from app.documents import (
    PdfExtractionError,
    extract_pdf_text,
    get_text_document,
    store_text_document,
)
from app.evaluation import (
    EmptyBenchmarkError,
    RetrievalEvaluation,
    UnknownEvaluationInputError,
    evaluate_retrieval,
)
from app.experiments import UnknownExperimentError
from app.retrieval import SearchHit, retrieve_passages

app = FastAPI(title="RAGOpt")
app.include_router(router)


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
def upload_document(file: UploadFile) -> DocumentUploadResponse:
    filename = file.filename or ""
    _, dot, suffix = filename.lower().rpartition(".")
    extension = dot + suffix if dot else ""
    limit_mib = UPLOAD_LIMITS_MIB.get(extension)
    if limit_mib is None:
        raise HTTPException(
            status_code=415,
            detail="Upload a .txt, .pdf, .md, or .markdown file.",
        )

    max_bytes = limit_mib * BYTES_PER_MIB
    contents = file.file.read(max_bytes + 1)
    if len(contents) > max_bytes:
        raise HTTPException(status_code=413, detail=f"File exceeds {limit_mib} MiB.")

    try:
        if extension == ".pdf":
            text = extract_pdf_text(contents)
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

    try:
        document = store_text_document(filename, text)
    except (KeyError, SQLAlchemyError) as error:
        raise HTTPException(status_code=503, detail="Database unavailable.") from error

    return DocumentUploadResponse(id=document.id, filename=document.filename)


class SearchRequest(BaseModel):
    document_id: UUID
    question: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=3, ge=1, le=20)


@app.post("/api/search")
def search_document(request: SearchRequest) -> list[SearchHit]:
    question = request.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Enter a question.")

    try:
        document = get_text_document(request.document_id)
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
def post_dataset(request: DatasetCreateRequest) -> DatasetCreateResponse:
    try:
        dataset_id = create_dataset(request.name, request.document_ids)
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
def post_dataset_version(dataset_id: UUID) -> DatasetVersionResponse:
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


class EvidenceInput(BaseModel):
    document_id: UUID
    quote: str = Field(min_length=1, max_length=2000)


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
    dataset_id: UUID, request: DatasetQuestionCreateRequest
) -> DatasetQuestionCreateResponse:
    try:
        question_id = add_dataset_question(
            dataset_id,
            request.question,
            request.reference_answer,
            [(item.document_id, item.quote) for item in request.evidence],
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
    dataset_id: UUID, request: DatasetQuestionImportRequest
) -> DatasetQuestionImportResponse:
    try:
        question_ids = add_dataset_questions(dataset_id, [
            QuestionInput(
                item.question, item.reference_answer,
                [(span.document_id, span.quote) for span in item.evidence],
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
    request: RetrievalEvaluationRequest,
) -> RetrievalEvaluation:
    try:
        return evaluate_retrieval(
            request.dataset_version_id, request.question_id, request.top_k
        )
    except UnknownEvaluationInputError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except (KeyError, SQLAlchemyError) as error:
        raise HTTPException(status_code=503, detail="Database unavailable.") from error
