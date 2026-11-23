from dataclasses import dataclass
from uuid import UUID, uuid4


@dataclass(frozen=True)
class TextDocument:
    id: UUID
    filename: str
    text: str


_documents: dict[UUID, TextDocument] = {}


def store_text_document(filename: str, text: str) -> TextDocument:
    document = TextDocument(id=uuid4(), filename=filename, text=text) #object creation of TextDocument
    _documents[document.id] = document
    return document


def get_text_document(document_id: UUID) -> TextDocument | None:
    return _documents.get(document_id)
