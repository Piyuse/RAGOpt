from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_engine
from app.datasets import UnknownDatasetError
from app.models import (
    DatasetDocumentRow,
    DatasetEvidenceRow,
    DatasetQuestionRow,
    DatasetRow,
    DocumentRow,
)


class InvalidEvidenceError(Exception):
    pass


def add_dataset_question(
    dataset_id: UUID,
    question: str,
    reference_answer: str | None,
    evidence: list[tuple[UUID, str]],
) -> UUID:
    question_id = uuid4()
    requested_ids = {document_id for document_id, _ in evidence}

    with Session(get_engine()) as session, session.begin():
        if session.get(DatasetRow, dataset_id) is None:
            raise UnknownDatasetError("Dataset not found.")

        rows = session.execute(
            select(DocumentRow.id, DocumentRow.text)
            .join(DatasetDocumentRow, DatasetDocumentRow.document_id == DocumentRow.id)
            .where(
                DatasetDocumentRow.dataset_id == dataset_id,
                DocumentRow.id.in_(requested_ids),
            )
        )
        document_texts = {document_id: text for document_id, text in rows}

        spans: set[tuple[UUID, int, int]] = set()
        for document_id, quote in evidence:
            text = document_texts.get(document_id)
            if text is None:
                raise InvalidEvidenceError("Evidence must come from this dataset.")

            if not quote.strip():
                raise InvalidEvidenceError("Enter a non-empty evidence quote.")

            start = text.find(quote)
            if start == -1:
                raise InvalidEvidenceError("Evidence quote was not found in the document.")
            if text.find(quote, start + 1) != -1:
                raise InvalidEvidenceError("Evidence quote repeats. Use a longer quote.")

            spans.add((document_id, start, start + len(quote)))

        session.add(
            DatasetQuestionRow(
                id=question_id,
                dataset_id=dataset_id,
                question=question,
                reference_answer=reference_answer,
            )
        )
        session.flush()
        session.add_all(
            DatasetEvidenceRow(
                question_id=question_id,
                document_id=document_id,
                start_offset=start,
                end_offset=end,
            )
            for document_id, start, end in spans
        )

    return question_id
