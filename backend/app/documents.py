from dataclasses import dataclass
from io import BytesIO
from uuid import UUID, uuid4

from pypdf import PdfReader
from pypdf.errors import PyPdfError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_engine
from app.models import DocumentRow


@dataclass(frozen=True)
class TextDocument:
    id: UUID
    filename: str
    text: str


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


def store_text_document(filename: str, text: str, owner_id: UUID) -> TextDocument:
    document = TextDocument(id=uuid4(), filename=filename, text=text)

    with Session(get_engine()) as session:
        session.add(
            DocumentRow(id=document.id, filename=document.filename, text=document.text, owner_id=owner_id)
        )
        session.commit()

    return document


def get_text_document(document_id: UUID, owner_id: UUID) -> TextDocument | None:
    with Session(get_engine()) as session:
        row = session.scalar(select(DocumentRow).where(DocumentRow.id == document_id, DocumentRow.owner_id == owner_id))
        if row is None:
            return None

        return TextDocument(id=row.id, filename=row.filename, text=row.text)
