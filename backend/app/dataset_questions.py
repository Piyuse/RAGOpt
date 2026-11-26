import re
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_engine
from app.datasets import UnknownDatasetError
from app.models import DatasetDocumentRow, DatasetEvidenceRow, DatasetQuestionRow, DatasetRow, DocumentRow


class InvalidEvidenceError(Exception):
    pass


@dataclass(frozen=True)
class QuestionInput:
    question: str
    reference_answer: str | None
    evidence: list[tuple[UUID, str]]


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
    reference_answer: str | None,
    evidence: list[tuple[UUID, str]],
) -> UUID:
    return add_dataset_questions(dataset_id, [QuestionInput(question, reference_answer, evidence)])[0]


def add_dataset_questions(dataset_id: UUID, questions: list[QuestionInput]) -> list[UUID]:
    requested_ids = {document_id for item in questions for document_id, _ in item.evidence}
    with Session(get_engine()) as session, session.begin():
        if session.get(DatasetRow, dataset_id) is None:
            raise UnknownDatasetError("Dataset not found.")

        rows = session.execute(
            select(DocumentRow.id, DocumentRow.text)
            .join(DatasetDocumentRow, DatasetDocumentRow.document_id == DocumentRow.id)
            .where(DatasetDocumentRow.dataset_id == dataset_id, DocumentRow.id.in_(requested_ids))
        )
        document_texts = {document_id: text for document_id, text in rows}
        return [save_question(session, dataset_id, item, document_texts) for item in questions]


def save_question(
    session: Session, dataset_id: UUID, item: QuestionInput, document_texts: dict[UUID, str]
) -> UUID:
    question_id = uuid4()
    spans: set[tuple[UUID, int, int]] = set()
    for document_id, quote in item.evidence:
        text = document_texts.get(document_id)
        if text is None:
            raise InvalidEvidenceError("Evidence must come from this dataset.")
        start, end = find_evidence_span(text, quote)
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
