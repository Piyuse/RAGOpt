from dataclasses import dataclass
from io import BytesIO
from uuid import UUID, uuid4

from pypdf import PdfReader
from pypdf.errors import PyPdfError


@dataclass(frozen=True)
class TextDocument:
    id: UUID
    filename: str
    text: str


_documents: dict[UUID, TextDocument] = {}


class PdfExtractionError(Exception):
    pass


def extract_pdf_text(contents: bytes) -> str:
    try:
        with PdfReader(BytesIO(contents)) as reader:
            if reader.is_encrypted:
                raise PdfExtractionError("Upload an unencrypted PDF.")

            text = "\n\n".join(page.extract_text().strip() for page in reader.pages)
    except (PyPdfError, ValueError, KeyError, TypeError, NotImplementedError) as error:
        raise PdfExtractionError("Could not read the PDF.") from error

    if not text.strip():
        raise PdfExtractionError("The PDF has no extractable text. Upload a text-based PDF.")

    return text


def store_text_document(filename: str, text: str) -> TextDocument:
    document = TextDocument(id=uuid4(), filename=filename, text=text) #object creation of TextDocument
    _documents[document.id] = document
    return document


def get_text_document(document_id: UUID) -> TextDocument | None:
    return _documents.get(document_id)
