from typing import Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.documents import get_text_document, store_text_document
from app.retrieval import SearchHit, retrieve_passages

app = FastAPI(title="RAGOpt")


class HealthResponse(BaseModel):
    status: Literal["ok"]


@app.get("/api/health")
def get_health() -> HealthResponse:
    return HealthResponse(status="ok")


MAX_UPLOAD_BYTES = 1024 * 1024


class DocumentUploadResponse(BaseModel):
    id: UUID
    filename: str


@app.post("/api/documents", status_code=201)
def upload_document(file: UploadFile) -> DocumentUploadResponse:
    filename = file.filename or ""
    if not filename.lower().endswith(".txt"):
        raise HTTPException(status_code=415, detail="Upload a .txt file.")

    contents = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(contents) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds 1 MiB.")

    try:
        text = contents.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise HTTPException(
            status_code=400, detail="Save the file as UTF-8."
        ) from error

    if not text.strip():
        raise HTTPException(status_code=400, detail="The file is empty.")

    document = store_text_document(filename, text)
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

    document = get_text_document(request.document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Upload the document again.")

    return retrieve_passages(document, question, request.top_k)
