from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_engine
from app.documents import TextDocument
from app.models import DatasetVersionDocumentRow, DatasetVersionRow, DocumentRow
from app.retrieval import SearchHit, retrieve_corpus_passages


class UnknownEvaluationInputError(Exception):
    pass


class RetrievalEvaluation(BaseModel):
    dataset_version_id: UUID
    question_id: UUID
    question: str
    top_k: int
    evidence_found: int
    evidence_total: int
    recall_at_k: float
    hits: list[SearchHit]


def evaluate_retrieval(
    version_id: UUID, question_id: UUID, top_k: int
) -> RetrievalEvaluation:
    with Session(get_engine()) as session:
        version = session.get(DatasetVersionRow, version_id)
        if version is None:
            raise UnknownEvaluationInputError("Dataset version not found.")

        question = next(
            (item for item in version.questions if item["id"] == str(question_id)),
            None,
        )
        if question is None:
            raise UnknownEvaluationInputError("Question not found in this version.")

        rows = session.scalars(
            select(DocumentRow)
            .join(
                DatasetVersionDocumentRow,
                DatasetVersionDocumentRow.document_id == DocumentRow.id,
            )
            .where(DatasetVersionDocumentRow.version_id == version_id)
            .order_by(DocumentRow.id)
        )
        documents = [
            TextDocument(id=row.id, filename=row.filename, text=row.text)
            for row in rows
        ]

    hits = retrieve_corpus_passages(documents, question["question"], top_k)
    evidence = question["evidence"]

    found = sum(
        any(
            str(hit.document_id) == span["document_id"]
            and hit.start <= span["start_offset"]
            and hit.end >= span["end_offset"]
            for hit in hits
        )
        for span in evidence
    )

    return RetrievalEvaluation(
        dataset_version_id=version_id,
        question_id=question_id,
        question=question["question"],
        top_k=top_k,
        evidence_found=found,
        evidence_total=len(evidence),
        recall_at_k=found / len(evidence),
        hits=hits,
    )
