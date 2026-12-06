import re
from dataclasses import dataclass
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_engine
from app.datasets import UnknownDatasetError
from app.models import DatasetDocumentRow, DatasetEvidenceRow, DatasetQuestionRow, DatasetRow, DocumentRow


class InvalidEvidenceError(Exception):
    pass


class EvidenceInput(BaseModel):
    document_id: UUID
    quote: str | None = Field(default=None, min_length=1, max_length=2000)
    start_offset: int | None = Field(default=None, ge=0, strict=True)
    end_offset: int | None = Field(default=None, gt=0, strict=True)

    @model_validator(mode="after")
    def validate_input(self) -> "EvidenceInput":
        if self.quote is not None:
            if self.start_offset is not None or self.end_offset is not None:
                raise ValueError("Provide a quote or a text selection for each piece of evidence.")
        elif self.start_offset is None or self.end_offset is None or not 1 <= self.end_offset - self.start_offset <= 2000:
            raise ValueError("Select between 1 and 2,000 characters for each piece of evidence.")
        return self


@dataclass(frozen=True)
class QuestionInput:
    question: str
    reference_answer: str
    evidence: list[EvidenceInput]


def find_evidence_span(text: str, quote: str) -> tuple[int, int]:
    words = quote.split()
    if not words:
        raise InvalidEvidenceError("Enter a non-empty evidence quote.")

    start = text.find(quote)
    if start != -1:
        if text.find(quote, start + 1) != -1:
            raise InvalidEvidenceError("Evidence quote repeats. Use a longer quote.")
        return start, start + len(quote)

    # PDF extraction can insert line breaks and extra spaces within the quote.
    pattern = re.compile(r"\s+".join(re.escape(word) for word in words))
    match = pattern.search(text)
    if match is None:
        raise InvalidEvidenceError(
            "Evidence quote was not found in the document. Copy a short passage from the Search view for this file."
        )
    if pattern.search(text, match.start() + 1) is not None:
        raise InvalidEvidenceError("Evidence quote repeats. Use a longer quote.")

    return match.span()


def add_dataset_question(
    dataset_id: UUID,
    question: str,
    reference_answer: str,
    evidence: list[EvidenceInput],
) -> UUID:
    return add_dataset_questions(dataset_id, [QuestionInput(question, reference_answer, evidence)])[0]


def add_dataset_questions(dataset_id: UUID, questions: list[QuestionInput]) -> list[UUID]:
    requested_ids = {evidence.document_id for item in questions for evidence in item.evidence}
    with Session(get_engine()) as session, session.begin():
        if session.get(DatasetRow, dataset_id) is None:
            raise UnknownDatasetError("Dataset not found.")

        rows = session.execute(
            select(DocumentRow.id, DocumentRow.filename, DocumentRow.text)
            .join(DatasetDocumentRow, DatasetDocumentRow.document_id == DocumentRow.id)
            .where(DatasetDocumentRow.dataset_id == dataset_id, DocumentRow.id.in_(requested_ids))
        )
        documents = {document_id: (filename, text) for document_id, filename, text in rows}
        return [save_question(session, dataset_id, item, documents) for item in questions]


def save_question(
    session: Session, dataset_id: UUID, item: QuestionInput, documents: dict[UUID, tuple[str, str]]
) -> UUID:
    question_id = uuid4()
    spans: set[tuple[UUID, int, int]] = set()
    for index, evidence in enumerate(item.evidence, start=1):
        document_id = evidence.document_id
        document = documents.get(document_id)
        if document is None:
            raise InvalidEvidenceError(f"Evidence {index}: Select a document from this dataset.")
        filename, text = document
        try:
            if evidence.quote is not None:
                start, end = find_evidence_span(text, evidence.quote)
            else:
                start, end = evidence.start_offset, evidence.end_offset
                assert start is not None and end is not None
                if end > len(text) or not text[start:end].strip():
                    raise InvalidEvidenceError("Select a non-empty passage within the document.")
        except InvalidEvidenceError as error:
            raise InvalidEvidenceError(f'Evidence {index} in "{filename}": {error}') from error
        spans.add((document_id, start, end))

    session.add(DatasetQuestionRow(
        id=question_id, dataset_id=dataset_id, question=item.question,
        reference_answer=item.reference_answer,
    ))
    session.flush()
    session.add_all(
        DatasetEvidenceRow(
            question_id=question_id, document_id=document_id, start_offset=start, end_offset=end,
        )
        for document_id, start, end in spans
    )
    return question_id
