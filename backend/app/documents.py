import re
from collections.abc import Iterator
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_engine
from app.models import DocumentBlock, DocumentRow

PARAGRAPH_BREAK = r"\r?\n[ \t]*\r?\n"


@dataclass(frozen=True)
class TextDocument:
    id: UUID
    filename: str
    text: str
    blocks: list[DocumentBlock] | None = None


def plain_text_blocks(text: str) -> Iterator[DocumentBlock]:
    offset = 0
    for paragraph in re.split(f"({PARAGRAPH_BREAK})", text):
        if excerpt := paragraph.strip():
            start = offset + len(paragraph) - len(paragraph.lstrip())
            yield {"page": None, "kind": "text", "start_offset": start, "end_offset": start + len(excerpt)}
        offset += len(paragraph)


def evidence_blocks(document: TextDocument) -> Iterator[DocumentBlock]:
    source = document.blocks if document.blocks is not None else plain_text_blocks(document.text)
    for block in source:
        start, end = block["start_offset"], block["end_offset"]
        while block["kind"] == "text" and end - start > 2000:
            boundary = start + 2000
            for separator in ("\n", " "):
                found = document.text.rfind(separator, start + 1000, boundary)
                if found != -1:
                    boundary = found + 1
                    break
            yield {**block, "start_offset": start, "end_offset": boundary}
            start = boundary
        yield {**block, "start_offset": start}


def store_text_document(
    filename: str, text: str, owner_id: UUID, *, document_id: UUID | None = None,
    blocks: list[DocumentBlock] | None = None,
) -> TextDocument:
    document = TextDocument(id=document_id or uuid4(), filename=filename, text=text, blocks=blocks)

    try:
        with Session(get_engine()) as session, session.begin():
            session.add(DocumentRow(
                id=document.id, filename=document.filename, text=document.text,
                owner_id=owner_id, blocks=document.blocks,
            ))
    except IntegrityError:
        existing = get_text_document(document.id, owner_id) if document_id is not None else None
        if existing is None:
            raise
        return existing

    return document


def get_text_document(document_id: UUID, owner_id: UUID) -> TextDocument | None:
    with Session(get_engine()) as session:
        row = session.scalar(select(DocumentRow).where(DocumentRow.id == document_id, DocumentRow.owner_id == owner_id))
        if row is None:
            return None

        return TextDocument(id=row.id, filename=row.filename, text=row.text, blocks=row.blocks)
