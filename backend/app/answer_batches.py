import logging
import os
from datetime import datetime
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.answers import GenerationScore, answer_client, generate_from_passages, get_question
from app.database import get_engine
from app.evaluation import load_benchmark
from app.experiments import ExperimentOptions, TrialSummary, get_experiment, utility
from app.hosting import HOSTED_LIMITS, hosted, reserve_usage
from app.models import AnswerBatchItemRow, AnswerBatchRow, DatasetVersionRow, ExperimentRow, TrialRow
from app.retrieval import PipelineConfig, SearchHit, benchmark_search_depth, run_retrieval

logger = logging.getLogger(__name__)


class AnswerBatchPlan(BaseModel):
    candidates: list[TrialSummary]
    default_trials: list[int]
    holdout_count: int
    model: str
    answer_limit: int | None


class AnswerBatchRequest(BaseModel):
    trial_numbers: list[int] = Field(min_length=2, max_length=3)


class AnswerBatchSummary(BaseModel):
    id: UUID
    model: str
    trial_numbers: list[int]
    question_ids: list[UUID]
    status: str
    error: str | None
    created_at: datetime


class AnswerBatchResult(BaseModel):
    score: GenerationScore
    passages: list[SearchHit]
    retrieval_ms: float
    indexing_ms: float
    unsupported: bool


class AnswerBatchItem(BaseModel):
    trial_number: int
    question_id: UUID
    question: str
    reference_answer: str | None
    result: AnswerBatchResult | None
    error: str | None


class AnswerBatchDetail(AnswerBatchSummary):
    items: list[AnswerBatchItem]


def answer_batch_plan(experiment_id: UUID) -> AnswerBatchPlan:
    run = get_experiment(experiment_id)
    recommendation = run.recommendation
    if run.status != "completed" or recommendation is None:
        raise HTTPException(409, "Complete an experiment with a recommendation first.")

    ranked = []
    for trial in run.trials:
        if trial.metrics is not None:
            eligible, score = utility(trial.metrics, run.options)
            ranked.append((eligible, score, trial))
    ranked.sort(key=lambda item: (not item[0], -item[1], item[2].number))

    partner = recommendation.comparison_trial_number
    candidates = [trial for eligible, _, trial in ranked if eligible or trial.number in (0, partner)]
    if run.options.comparison is None:
        defaults = [trial.number for eligible, _, trial in ranked if eligible][:2]
        if len(defaults) == 1 and defaults[0] != 0 and any(trial.number == 0 for trial in candidates):
            defaults.append(0)
    else:
        available = {trial.number for trial in candidates}
        defaults = [number for number in (recommendation.trial_number, partner) if number is not None and number in available]

    return AnswerBatchPlan(
        candidates=candidates, default_trials=defaults, holdout_count=len(recommendation.holdout_question_ids),
        model=os.getenv("RAGOPT_GENERATION_MODEL", "gpt-4o-mini"),
        answer_limit=HOSTED_LIMITS["answers"][0] if hosted() else None,
    )


def batch_summary(row: AnswerBatchRow) -> AnswerBatchSummary:
    return AnswerBatchSummary.model_validate(row, from_attributes=True)


def create_answer_batch(experiment_id: UUID, owner_id: UUID, request: AnswerBatchRequest) -> AnswerBatchSummary:
    plan = answer_batch_plan(experiment_id)
    numbers = request.trial_numbers
    if len(set(numbers)) != len(numbers) or not set(numbers) <= {trial.number for trial in plan.candidates}:
        raise HTTPException(422, "Select two or three different finalist trials from this experiment.")
    if not plan.holdout_count:
        raise HTTPException(422, "Run another experiment with a holdout split before grading finalist answers.")
    count = len(numbers) * plan.holdout_count
    if plan.answer_limit is not None and count > plan.answer_limit:
        raise HTTPException(422, f"The hosted demo allows up to {plan.answer_limit} answer evaluations per batch.")
    with Session(get_engine()) as session, session.begin():
        experiment = session.get(ExperimentRow, experiment_id, with_for_update=True)
        assert experiment is not None and experiment.recommendation is not None
        existing = session.scalar(select(AnswerBatchRow.id).where(
            AnswerBatchRow.experiment_id == experiment_id, AnswerBatchRow.status.in_(("queued", "running")),
        ).limit(1))
        if existing is not None:
            raise HTTPException(409, "This experiment already has an active answer batch.")
        question_ids = experiment.recommendation["holdout_question_ids"]
        version = session.get(DatasetVersionRow, experiment.version_id)
        assert version is not None
        references = {question["id"]: question["reference_answer"] for question in version.questions}
        if any(not (references.get(question_id) or "").strip() for question_id in question_ids):
            raise HTTPException(422, "Every held-out question needs a reference answer in the frozen dataset version.")
        answer_client()
        reserve_usage("answers", owner_id, session=session, units=count)
        batch = AnswerBatchRow(
            id=uuid4(), experiment_id=experiment_id, model=plan.model,
            trial_numbers=numbers, question_ids=question_ids, status="queued",
        )
        session.add(batch)
        session.flush()
        for trial_index, trial_number in enumerate(numbers):
            for question_index, question_id in enumerate(question_ids):
                session.add(AnswerBatchItemRow(
                    batch_id=batch.id, number=trial_index * len(question_ids) + question_index,
                    trial_number=trial_number, question_id=UUID(question_id),
                ))
        return batch_summary(batch)


def list_answer_batches(experiment_id: UUID) -> list[AnswerBatchSummary]:
    with Session(get_engine()) as session:
        rows = session.scalars(select(AnswerBatchRow).where(AnswerBatchRow.experiment_id == experiment_id)
                               .order_by(AnswerBatchRow.created_at.desc()).limit(20))
        return [batch_summary(row) for row in rows]


def get_answer_batch(experiment_id: UUID, batch_id: UUID) -> AnswerBatchDetail:
    with Session(get_engine()) as session:
        batch = session.get(AnswerBatchRow, batch_id)
        if batch is None or batch.experiment_id != experiment_id:
            raise HTTPException(404, "Answer batch not found.")
        experiment = session.get(ExperimentRow, experiment_id)
        assert experiment is not None
        version = session.get(DatasetVersionRow, experiment.version_id)
        assert version is not None
        questions = {question["id"]: question for question in version.questions}
        rows = session.scalars(select(AnswerBatchItemRow).where(AnswerBatchItemRow.batch_id == batch_id)
                               .order_by(AnswerBatchItemRow.number))
        items = []
        for row in rows:
            question = questions[str(row.question_id)]
            items.append(AnswerBatchItem(
                trial_number=row.trial_number, question_id=row.question_id, question=question["question"],
                reference_answer=question["reference_answer"], result=row.result, error=row.error,
            ))
        return AnswerBatchDetail(**batch_summary(batch).model_dump(), items=items)


def evaluate_item(batch: AnswerBatchRow, item: AnswerBatchItemRow, session: Session) -> AnswerBatchResult:
    trial = session.get(TrialRow, (batch.experiment_id, item.trial_number))
    experiment = session.get(ExperimentRow, batch.experiment_id)
    assert trial is not None and experiment is not None
    documents, questions = load_benchmark(experiment.version_id)
    question = get_question(questions, item.question_id)
    top_k = ExperimentOptions.model_validate(experiment.options).top_k
    retrieval = run_retrieval(
        documents, [question["question"]], benchmark_search_depth(top_k), PipelineConfig.model_validate(trial.config),
    )
    passages = retrieval.hits[0][:top_k]
    score = generate_from_passages(
        answer_client(), experiment.version_id, question, documents, passages, use_ragas=False, model=batch.model,
    )
    return AnswerBatchResult(
        score=score, passages=passages, retrieval_ms=retrieval.query_ms[0], indexing_ms=retrieval.indexing_ms,
        unsupported=score.answer.strip().rstrip(".").casefold() == "unsupported",
    )


def run_answer_batch_step(batch_id: UUID, number: int) -> bool:
    with Session(get_engine()) as session, session.begin():
        batch = session.get(AnswerBatchRow, batch_id, with_for_update=True)
        if batch is None or batch.status in ("completed", "failed"):
            return True
        item = session.get(AnswerBatchItemRow, (batch.id, number))
        if item is None:
            raise ValueError("Answer batch item does not exist.")
        if item.result is not None or item.error is not None:
            return False
        if number:
            previous = session.get(AnswerBatchItemRow, (batch.id, number - 1))
            assert previous is not None
            if previous.result is None and previous.error is None:
                raise ValueError("Answer batch items must run in order.")
        batch.status = "running"
        try:
            item.result = evaluate_item(batch, item, session).model_dump(mode="json")
        except OperationalError:
            raise
        except Exception as error:
            logger.warning("Answer batch %s item %s failed (%s).", batch_id, number, type(error).__name__)
            item.error = "Retrieval or answer generation failed. See the API or worker logs."

        if number + 1 != len(batch.trial_numbers) * len(batch.question_ids):
            return False
        success = session.scalar(select(AnswerBatchItemRow.number).where(
            AnswerBatchItemRow.batch_id == batch.id, AnswerBatchItemRow.error.is_(None),
        ).limit(1))
        batch.status = "completed" if success is not None else "failed"
        if success is None:
            batch.error = "Every answer evaluation failed."
        return True


def fail_answer_batch(batch_id: UUID, message: str) -> None:
    with Session(get_engine()) as session, session.begin():
        batch = session.get(AnswerBatchRow, batch_id, with_for_update=True)
        if batch and batch.status in ("queued", "running"):
            batch.status = "failed"
            batch.error = message
