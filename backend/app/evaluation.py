from math import ceil, log2
from statistics import fmean
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_engine
from app.documents import TextDocument
from app.models import DatasetVersionDocumentRow, DatasetVersionRow, DocumentRow, VersionEvidence, VersionQuestion
from app.retrieval import BASELINE_CONFIG, Passage, PipelineConfig, SearchHit, benchmark_search_depth, run_retrieval


class UnknownEvaluationInputError(Exception):
    pass


class EmptyBenchmarkError(Exception):
    pass


class EvidenceResult(BaseModel):
    document_id: UUID
    start_offset: int
    end_offset: int
    rank: int | None
    status: Literal["found", "ranked_below_k", "missed", "not_covered_by_chunks"]
    text: str | None = None


class RetrievalEvaluation(BaseModel):
    dataset_version_id: UUID
    question_id: UUID
    question: str
    top_k: int
    evidence_found: int
    evidence_total: int
    recall_at_k: float
    first_relevant_rank: int | None
    reciprocal_rank: float
    ndcg_at_k: float
    latency_ms: float
    evidence: list[EvidenceResult]
    hits: list[SearchHit]


class RetrievalBenchmark(BaseModel):
    dataset_version_id: UUID
    top_k: int
    question_count: int
    mean_recall_at_k: float
    mrr_at_k: float
    mean_ndcg_at_k: float
    p95_latency_ms: float
    indexing_ms: float
    estimated_cost_usd: float | None
    results: list[RetrievalEvaluation]


def load_benchmark(version_id: UUID) -> tuple[list[TextDocument], list[VersionQuestion]]:
    with Session(get_engine()) as session:
        version = session.get(DatasetVersionRow, version_id)
        if version is None:
            raise UnknownEvaluationInputError("Dataset version not found.")

        rows = session.execute(
            select(DocumentRow.id, DocumentRow.filename, DocumentRow.text)
            .join(DatasetVersionDocumentRow, DatasetVersionDocumentRow.document_id == DocumentRow.id)
            .where(DatasetVersionDocumentRow.version_id == version_id)
            .order_by(DocumentRow.id)
        )
        return [
            TextDocument(id=row.id, filename=row.filename, text=row.text)
            for row in rows
        ], version.questions


def contains_evidence(passage: Passage, span: VersionEvidence) -> bool:
    return (
        str(passage.document_id) == span["document_id"]
        and passage.start <= span["start_offset"]
        and passage.end >= span["end_offset"]
    )


def score_retrieval(
    version_id: UUID,
    question: VersionQuestion,
    top_k: int,
    hits: list[SearchHit],
    passages: list[Passage],
    latency_ms: float,
    document_text: dict[UUID, str],
) -> RetrievalEvaluation:
    evidence_results = []
    ranks = []
    for span in question["evidence"]:
        rank = next((rank for rank, hit in enumerate(hits, 1) if contains_evidence(hit, span)), None)
        if rank is not None and rank <= top_k:
            status = "found"
            ranks.append(rank)
        elif rank is not None:
            status = "ranked_below_k"
        elif any(contains_evidence(passage, span) for passage in passages):
            status = "missed"
        else:
            status = "not_covered_by_chunks"
        source = document_text.get(UUID(span["document_id"]))
        quote = source[span["start_offset"]:span["end_offset"]] if source is not None else None
        evidence_results.append(EvidenceResult(**span, rank=rank, status=status, text=quote))

    first_rank = min(ranks, default=None)
    total = len(evidence_results)
    return RetrievalEvaluation(
        dataset_version_id=version_id, question_id=UUID(question["id"]), question=question["question"],
        top_k=top_k, evidence_found=len(ranks), evidence_total=total,
        recall_at_k=len(ranks) / total if total else 0.0,
        first_relevant_rank=first_rank,
        reciprocal_rank=1 / first_rank if first_rank else 0.0,
        ndcg_at_k=sum(1 / log2(rank + 1) for rank in ranks) / total if total else 0.0,
        latency_ms=latency_ms, evidence=evidence_results, hits=hits[:top_k],
    )


def evaluate_questions(
    version_id: UUID,
    documents: list[TextDocument],
    questions: list[VersionQuestion],
    top_k: int,
    config: PipelineConfig = BASELINE_CONFIG,
    compute_usd_per_hour: float | None = None,
) -> RetrievalBenchmark:
    if not questions:
        raise EmptyBenchmarkError("This version has no evaluation questions.")

    retrieval = run_retrieval(documents, [question["question"] for question in questions], benchmark_search_depth(top_k), config)
    document_text = {document.id: document.text for document in documents}
    results = [
        score_retrieval(version_id, question, top_k, hits, retrieval.passages, latency, document_text)
        for question, hits, latency in zip(questions, retrieval.hits, retrieval.query_ms, strict=True)
    ]
    latencies = sorted(retrieval.query_ms)
    elapsed_ms = retrieval.indexing_ms + sum(latencies)
    return RetrievalBenchmark(
        dataset_version_id=version_id, top_k=top_k, question_count=len(results),
        mean_recall_at_k=fmean(result.recall_at_k for result in results),
        mrr_at_k=fmean(result.reciprocal_rank for result in results),
        mean_ndcg_at_k=fmean(result.ndcg_at_k for result in results),
        p95_latency_ms=latencies[ceil(len(latencies) * 0.95) - 1],
        indexing_ms=retrieval.indexing_ms,
        estimated_cost_usd=elapsed_ms / 3_600_000 * compute_usd_per_hour if compute_usd_per_hour is not None else None,
        results=results,
    )


def evaluate_retrieval(version_id: UUID, question_id: UUID, top_k: int) -> RetrievalEvaluation:
    documents, questions = load_benchmark(version_id)
    question = next((item for item in questions if item["id"] == str(question_id)), None)
    if question is None:
        raise UnknownEvaluationInputError("Question not found in this version.")
    return evaluate_questions(version_id, documents, [question], top_k).results[0]


def evaluate_benchmark(
    version_id: UUID,
    top_k: int,
    config: PipelineConfig = BASELINE_CONFIG,
    question_ids: set[UUID] | None = None,
) -> RetrievalBenchmark:
    documents, questions = load_benchmark(version_id)
    if question_ids is not None:
        questions = [question for question in questions if UUID(question["id"]) in question_ids]
        if len(questions) != len(question_ids):
            raise UnknownEvaluationInputError("At least one requested question is missing from this version.")
    return evaluate_questions(version_id, documents, questions, top_k, config)
