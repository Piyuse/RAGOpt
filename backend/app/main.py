from typing import Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, UploadFile
from pydantic import BaseModel

from app.documents import store_text_document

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
