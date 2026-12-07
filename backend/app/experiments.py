import logging
import os
from datetime import datetime
from importlib.metadata import version as package_version
from math import log1p
from random import Random
from typing import Literal
from uuid import UUID, uuid4

import optuna
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.comparison import ControlledComparison
from app.database import get_engine
from app.evaluation import EmptyBenchmarkError, RetrievalBenchmark, UnknownEvaluationInputError, evaluate_questions, load_benchmark
from app.models import DatasetRow, DatasetVersionRow, ExperimentRow, TrialRow, VersionQuestion
from app.retrieval import BASELINE_CONFIG, COMPARISON_CANDIDATE_POOL_SIZE, PipelineConfig

logger = logging.getLogger(__name__)


class ExperimentOptions(BaseModel):
    dataset_version_id: UUID
    trial_budget: int = Field(default=12, ge=1, le=100)
    top_k: int = Field(default=3, ge=1, le=20)
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    priority: Literal["balanced", "accuracy", "latency", "cost"] = "balanced"
    max_latency_ms: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    max_cost_usd: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    compute_usd_per_hour: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    holdout_fraction: float = Field(default=0.0, ge=0, le=0.5, allow_inf_nan=False)
    comparison: ControlledComparison | None = None

    @model_validator(mode="after")
    def validate_options(self) -> "ExperimentOptions":
        if (self.max_cost_usd is not None or self.priority == "cost") and self.compute_usd_per_hour is None:
            raise ValueError("Enter an hourly compute rate to optimize or cap cost.")
        if self.comparison is not None:
            if self.comparison.trial_count > 100:
                raise ValueError("Narrow the ranges to at most 100 comparison trials.")
            self.trial_budget = self.comparison.trial_count
        return self

    def comparison_trial(self, number: int) -> int | None:
        if self.comparison is None:
            return None
        # Consecutive trials use the same chunk settings and alternate models.
        return number - 1 if number % 2 else number + 1


class BenchmarkMetrics(BaseModel):
    mean_recall_at_k: float
    mrr_at_k: float
    mean_ndcg_at_k: float
    p95_latency_ms: float
    indexing_ms: float
    estimated_cost_usd: float | None


class TrialSummary(BaseModel):
    number: int
    config: PipelineConfig
    metrics: BenchmarkMetrics | None
    error: str | None


class TrialDetail(TrialSummary):
    result: RetrievalBenchmark | None


class Recommendation(BaseModel):
    schema_version: int = 1
    pipeline_version: str = "ragopt-retrieval-v1"
    vector_backend: Literal["qdrant"] = "qdrant"
    vector_mode: Literal["local", "server"] = "local"
    dependency_versions: dict[str, str] = Field(default_factory=dict)
    dataset_version_id: UUID
    dataset_fingerprint: str
    trial_number: int
    config: PipelineConfig
    options: ExperimentOptions
    metrics: BenchmarkMetrics
    tuning_question_ids: list[UUID] = Field(default_factory=list)
    holdout_question_ids: list[UUID] = Field(default_factory=list)
    holdout_metrics: BenchmarkMetrics | None = None
    holdout_baseline_metrics: BenchmarkMetrics | None = None
    comparison_trial_number: int | None = None

    def reference_pipeline(self) -> PipelineConfig:
        if self.options.comparison is None:
            return BASELINE_CONFIG
        assert self.comparison_trial_number is not None
        return self.options.comparison.pipeline(self.comparison_trial_number)


class ExperimentSummary(BaseModel):
    id: UUID
    dataset_version_id: UUID
    status: str
    created_at: datetime
    options: ExperimentOptions
    error: str | None


class DecisionExplanation(BaseModel):
    factor: Literal["accuracy", "latency", "cost", "limits", "tie", "baseline_selected", "baseline_unavailable"]


class ExperimentDetail(ExperimentSummary):
    trials: list[TrialSummary]
    recommendation: Recommendation | None
    decision: DecisionExplanation | None


class UnknownExperimentError(Exception):
    pass


class TrialEvaluationError(Exception):
    pass


def summary(row: ExperimentRow) -> ExperimentSummary:
    return ExperimentSummary(
        id=row.id, dataset_version_id=row.version_id, status=row.status, created_at=row.created_at,
        options=ExperimentOptions.model_validate(row.options), error=row.error,
    )


def trial_summary(row: TrialRow) -> TrialSummary:
    return TrialSummary(
        number=row.number, config=PipelineConfig.model_validate(row.config),
        metrics=BenchmarkMetrics.model_validate(row.result) if row.result else None, error=row.error,
    )


def create_experiment(options: ExperimentOptions) -> ExperimentSummary:
    with Session(get_engine(), expire_on_commit=False) as session, session.begin():
        version = session.get(DatasetVersionRow, options.dataset_version_id)
        if version is None:
            raise UnknownEvaluationInputError("Dataset version not found.")
        if not version.questions:
            raise EmptyBenchmarkError("Publish a version containing evaluation questions.")
        if options.holdout_fraction and len(version.questions) < 2:
            raise EmptyBenchmarkError("A holdout split needs at least two questions.")
        row = ExperimentRow(
            id=uuid4(), version_id=version.id, options=options.model_dump(mode="json"), status="queued",
        )
        session.add(row)
        session.flush()
        return summary(row)


def list_experiments(owner_id: UUID) -> list[ExperimentSummary]:
    with Session(get_engine()) as session:
        rows = session.scalars(
            select(ExperimentRow).join(DatasetVersionRow, ExperimentRow.version_id == DatasetVersionRow.id)
            .join(DatasetRow, DatasetVersionRow.dataset_id == DatasetRow.id)
            .where(DatasetRow.owner_id == owner_id).order_by(ExperimentRow.created_at.desc()).limit(100)
        )
        return [summary(row) for row in rows]


def get_experiment(experiment_id: UUID) -> ExperimentDetail:
    with Session(get_engine()) as session:
        row = session.get(ExperimentRow, experiment_id)
        if row is None:
            raise UnknownExperimentError("Experiment not found.")
        trials = [trial_summary(trial) for trial in session.scalars(
            select(TrialRow).where(TrialRow.experiment_id == experiment_id).order_by(TrialRow.number)
        )]
        recommendation = Recommendation.model_validate(row.recommendation) if row.recommendation else None
        paired_number = recommendation.comparison_trial_number if recommendation else None
        reference_number = paired_number if paired_number is not None else 0
        baseline = next((trial.metrics for trial in trials if trial.number == reference_number), None)
        return ExperimentDetail(
            **summary(row).model_dump(), trials=trials, recommendation=recommendation,
            decision=explain_decision(baseline, recommendation) if recommendation else None,
        )


def get_trial(experiment_id: UUID, number: int) -> TrialDetail:
    with Session(get_engine()) as session:
        row = session.get(TrialRow, (experiment_id, number))
        if row is None:
            raise UnknownExperimentError("Trial not found.")
        return TrialDetail(
            **trial_summary(row).model_dump(),
            result=RetrievalBenchmark.model_validate(row.result) if row.result else None,
        )


def record_enqueue_failure(
    experiment_id: UUID, message: str = "The job queue is unavailable. Start Redis and submit a new experiment.",
) -> None:
    with Session(get_engine()) as session, session.begin():
        row = session.get(ExperimentRow, experiment_id, with_for_update=True)
        if row is not None and row.status == "queued":
            row.status = "failed"
            row.error = message


def initial_trial_configs() -> list[PipelineConfig]:
    return [
        BASELINE_CONFIG,
        PipelineConfig(retrieval="bm25", chunking="paragraph"),
        PipelineConfig(retrieval="hybrid", reranker="term_coverage"),
        PipelineConfig(embedding_model="sentence-transformers/all-MiniLM-L6-v2"),
        PipelineConfig(retrieval="hybrid", candidate_pool_size=COMPARISON_CANDIDATE_POOL_SIZE),
        PipelineConfig(retrieval="hybrid", reranker="cross_encoder", candidate_pool_size=COMPARISON_CANDIDATE_POOL_SIZE),
    ]


def split_benchmark_questions(
    questions: list[VersionQuestion], options: ExperimentOptions,
) -> tuple[list[VersionQuestion], list[VersionQuestion]]:
    if not options.holdout_fraction:
        return questions, []
    size = min(len(questions) - 1, max(1, round(len(questions) * options.holdout_fraction)))
    indices = set(Random(options.seed).sample(range(len(questions)), size))
    return (
        [question for index, question in enumerate(questions) if index not in indices],
        [question for index, question in enumerate(questions) if index in indices],
    )


def sample_config(trial: optuna.Trial) -> PipelineConfig:
    return PipelineConfig(
        chunking=trial.suggest_categorical("chunking", ["fixed", "paragraph"]),
        chunk_size=trial.suggest_categorical("chunk_size", [200, 350, 500, 800, 1200]),
        chunk_overlap=trial.suggest_categorical("chunk_overlap", [0, 25, 50, 75]),
        embedding_model=trial.suggest_categorical("embedding_model", ["BAAI/bge-small-en-v1.5", "sentence-transformers/all-MiniLM-L6-v2"]),
        retrieval=trial.suggest_categorical("retrieval", ["dense", "bm25", "hybrid"]),
        reranker=trial.suggest_categorical("reranker", ["none", "term_coverage", "cross_encoder"]),
        candidate_pool_size=trial.suggest_categorical("candidate_pool_size", [None, COMPARISON_CANDIDATE_POOL_SIZE]),
    )


def objective_penalties(metrics: BenchmarkMetrics, options: ExperimentOptions) -> tuple[float, float]:
    latency_weight, cost_weight = {
        "balanced": (0.08, 0.04), "accuracy": (0.0, 0.0),
        "latency": (0.7, 0.04), "cost": (0.08, 0.7),
    }[options.priority]
    cost = metrics.estimated_cost_usd
    return (
        latency_weight * log1p(metrics.p95_latency_ms / 100.0),
        cost_weight * log1p(cost / 0.001) if cost is not None else 0.0,
    )


def utility(metrics: BenchmarkMetrics, options: ExperimentOptions) -> tuple[bool, float]:
    latency = metrics.p95_latency_ms
    cost = metrics.estimated_cost_usd
    allowed = (options.max_latency_ms is None or latency <= options.max_latency_ms) and (
        options.max_cost_usd is None or (cost is not None and cost <= options.max_cost_usd)
    )
    latency_penalty, cost_penalty = objective_penalties(metrics, options)
    return allowed, metrics.mean_ndcg_at_k - latency_penalty - cost_penalty


def explain_decision(baseline: BenchmarkMetrics | None, recommendation: Recommendation) -> DecisionExplanation:
    if recommendation.trial_number == 0 and recommendation.comparison_trial_number is None:
        return DecisionExplanation(factor="baseline_selected")
    if baseline is None:
        return DecisionExplanation(factor="baseline_unavailable")
    allowed, baseline_score = utility(baseline, recommendation.options)
    if not allowed:
        return DecisionExplanation(factor="limits")

    winner = recommendation.metrics
    _, winner_score = utility(winner, recommendation.options)
    if abs(winner_score - baseline_score) <= 1e-9:
        return DecisionExplanation(factor="tie")

    baseline_latency, baseline_cost = objective_penalties(baseline, recommendation.options)
    winner_latency, winner_cost = objective_penalties(winner, recommendation.options)
    gains: list[tuple[Literal["accuracy", "latency", "cost"], float]] = [
        ("accuracy", winner.mean_ndcg_at_k - baseline.mean_ndcg_at_k),
        ("latency", baseline_latency - winner_latency),
        ("cost", baseline_cost - winner_cost),
    ]
    factor, _ = max(gains, key=lambda item: item[1])
    return DecisionExplanation(factor=factor)


def execute_experiment(experiment_id: UUID) -> None:
    engine = get_engine()
    lock_key = int.from_bytes(experiment_id.bytes[:8], byteorder="big", signed=True)

    with engine.connect() as connection:
        if not connection.scalar(select(func.pg_try_advisory_lock(lock_key))):
            return
        connection.commit()
        try:
            run_locked_experiment(experiment_id)
        finally:
            connection.execute(select(func.pg_advisory_unlock(lock_key)))
            connection.commit()


def run_locked_experiment(experiment_id: UUID) -> None:
    engine = get_engine()
    with Session(engine) as session, session.begin():
        row = session.get(ExperimentRow, experiment_id)
        if row is None or row.status in ("completed", "failed"):
            return
        options = ExperimentOptions.model_validate(row.options)
        fingerprint = session.get(DatasetVersionRow, row.version_id).fingerprint
        row.status = "running"
        session.execute(delete(TrialRow).where(TrialRow.experiment_id == experiment_id))

    status = "completed"
    error_message = None
    best: Recommendation | None = None
    best_score = float("-inf")
    successful_trials = 0
    try:
        documents, questions = load_benchmark(options.dataset_version_id)
        dependency_versions = {
            package: package_version(package) for package in ("qdrant-client", "fastembed", "rank-bm25", "optuna")
        }
        questions, holdout = split_benchmark_questions(questions, options)
        def run_trial(number: int, config: PipelineConfig) -> float:
            nonlocal best, best_score, successful_trials
            benchmark = None
            trial_error = None
            try:
                benchmark = evaluate_questions(
                    options.dataset_version_id, documents, questions, options.top_k,
                    config, options.compute_usd_per_hour,
                )
            except Exception as error:
                logger.exception("Experiment %s trial %s failed", experiment_id, number)
                trial_error = f"Pipeline evaluation failed ({type(error).__name__})."
            with Session(engine) as session, session.begin():
                session.add(TrialRow(
                    experiment_id=experiment_id, number=number,
                    config=config.model_dump(mode="json"),
                    result=benchmark.model_dump(mode="json") if benchmark else None, error=trial_error,
                ))
            if benchmark is None:
                raise TrialEvaluationError(trial_error)

            successful_trials += 1
            metrics = BenchmarkMetrics.model_validate(benchmark.model_dump())
            allowed, score = utility(metrics, options)
            if allowed and score > best_score:
                best_score = score
                best = Recommendation(
                    dataset_version_id=options.dataset_version_id, dataset_fingerprint=fingerprint,
                    trial_number=number, config=config, options=options, metrics=metrics,
                    vector_mode="server" if os.getenv("RAGOPT_QDRANT_URL") else "local",
                    dependency_versions=dependency_versions,
                    tuning_question_ids=[UUID(question["id"]) for question in questions],
                    comparison_trial_number=options.comparison_trial(number),
                )
            return score + (0.0 if allowed else -1_000_000.0)

        if options.comparison is None:
            study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=options.seed, n_startup_trials=3))
            for config in initial_trial_configs():
                study.enqueue_trial(config.model_dump(exclude={"cross_encoder_model"}), skip_if_exists=True)
            study.optimize(
                lambda trial: run_trial(trial.number, sample_config(trial)),
                n_trials=options.trial_budget, catch=(TrialEvaluationError,),
            )
        else:
            for number in range(options.trial_budget):
                try:
                    run_trial(number, options.comparison.pipeline(number))
                except TrialEvaluationError:
                    continue

        if not successful_trials:
            status, error_message = "failed", "Every trial failed. Check the worker log."
        elif best is None:
            error_message = "No successful trial satisfied your latency and cost limits."
        elif holdout:
            scored = {}
            for key, config in (("holdout_metrics", best.config), ("holdout_baseline_metrics", best.reference_pipeline())):
                if config == best.config and "holdout_metrics" in scored:
                    scored[key] = scored["holdout_metrics"]
                    continue
                try:
                    result = evaluate_questions(
                        options.dataset_version_id, documents, holdout, options.top_k,
                        config, options.compute_usd_per_hour,
                    )
                    scored[key] = BenchmarkMetrics.model_validate(result.model_dump())
                except Exception:
                    logger.exception("Experiment %s %s could not be scored", experiment_id, key)
                    error_message = "At least one holdout evaluation failed. Check the worker log."
            best = best.model_copy(update={
                **scored, "holdout_question_ids": [UUID(question["id"]) for question in holdout],
            })
    except Exception as error:
        logger.exception("Experiment %s failed", experiment_id)
        status, error_message = "failed", f"Experiment failed ({type(error).__name__})."

    with Session(engine) as session, session.begin():
        row = session.get(ExperimentRow, experiment_id)
        row.status = status
        row.error = error_message
        row.recommendation = best.model_dump(mode="json") if best and status == "completed" else None
