import logging
from itertools import zip_longest
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, StringConstraints

from app.answers import (
    AnswerProviderUnavailable, AnswerResponseError, PassageAnswer,
    answer_client, decompose_question, request_passage_answer,
)
from app.evaluation import load_benchmark
from app.experiments import Recommendation
from app.retrieval import SearchHit, benchmark_search_depth, run_retrieval

logger = logging.getLogger(__name__)


class RecommendationQuestion(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    generate_answer: bool = True
    decompose: bool = False


class RecommendationResponse(BaseModel):
    dataset_version_id: UUID
    trial_number: int
    question: str
    top_k: int
    passage_limit: int
    search_queries: list[str]
    decomposition_error: str | None = None
    indexing_ms: float
    retrieval_ms: float
    passages: list[SearchHit]
    answer: PassageAnswer | None = None
    answer_error: str | None = None


def collect_passages(ranked_lists: list[list[SearchHit]], limit: int) -> list[SearchHit]:
    # Interleave by rank so one query cannot take all the available context.
    passages = []
    seen = set()
    for round_of_hits in zip_longest(*ranked_lists):
        for hit in round_of_hits:
            if hit is None:
                continue
            key = (hit.document_id, hit.start, hit.end)
            if key in seen:
                continue
            seen.add(key)
            passages.append(hit)
            if len(passages) == limit:
                return passages
    return passages


def ask_recommendation(recommendation: Recommendation, request: RecommendationQuestion) -> RecommendationResponse:
    documents, _ = load_benchmark(recommendation.dataset_version_id)
    top_k = recommendation.options.top_k
    subquestions: list[str] = []
    decomposition_error = None
    if request.decompose:
        try:
            with answer_client() as client:
                subquestions = decompose_question(client, request.question)
        except AnswerProviderUnavailable as error:
            decomposition_error = str(error)
        except Exception:
            logger.exception("Question decomposition failed.")
            decomposition_error = "Question decomposition failed. Searched the original question."

    search_queries = [*subquestions, request.question]
    passage_limit = max(top_k, len(search_queries))
    retrieval = run_retrieval(documents, search_queries, benchmark_search_depth(top_k), recommendation.config)
    result = RecommendationResponse(
        dataset_version_id=recommendation.dataset_version_id,
        trial_number=recommendation.trial_number,
        question=request.question,
        top_k=top_k,
        passage_limit=passage_limit,
        search_queries=search_queries,
        decomposition_error=decomposition_error,
        indexing_ms=retrieval.indexing_ms,
        retrieval_ms=sum(retrieval.query_ms),
        passages=collect_passages(retrieval.hits, passage_limit) if subquestions else retrieval.hits[0][:top_k],
    )
    if not request.generate_answer or not result.passages:
        return result

    try:
        with answer_client() as client:
            answer = request_passage_answer(client, request.question, result.passages, allow_partial=request.decompose)
        answer.citation_numbers = list(dict.fromkeys(
            number for number in answer.citation_numbers if 1 <= number <= len(result.passages)
        ))
        result.answer = answer
    except (AnswerProviderUnavailable, AnswerResponseError) as error:
        result.answer_error = str(error)
    except Exception:
        logger.exception("Answer generation for the recommended pipeline failed.")
        result.answer_error = "Answer generation failed. Check the API log for details."

    return result
