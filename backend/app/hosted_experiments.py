import json
import logging
import os
from importlib.metadata import version as package_version
from urllib.request import Request, urlopen
from uuid import UUID

import optuna
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_engine
from app.documents import TextDocument
from app.evaluation import evaluate_questions, load_benchmark
from app.experiments import (
    BenchmarkMetrics, ExperimentOptions, Recommendation, initial_trial_configs,
    sample_config, split_benchmark_questions, utility,
)
from app.hosting import HOSTED_QUESTION_LIMIT, HOSTED_TEXT_LIMIT, HOSTED_TRIAL_LIMIT, require_workflow_secret
from app.models import DatasetVersionDocumentRow, DatasetVersionRow, DocumentRow, ExperimentRow, TrialRow, VersionQuestion
from app.retrieval import PipelineConfig

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/internal/experiments", dependencies=[Depends(require_workflow_secret)], include_in_schema=False)


def validate_hosted_experiment(options: ExperimentOptions) -> None:
    if options.trial_budget > HOSTED_TRIAL_LIMIT:
        raise HTTPException(422, f"Run at most {HOSTED_TRIAL_LIMIT} trials per hosted experiment.")
    with Session(get_engine()) as session:
        version = session.get(DatasetVersionRow, options.dataset_version_id)
        if version is None:
            raise HTTPException(404, "Dataset version not found.")
        length = session.scalar(
            select(func.coalesce(func.sum(func.length(DocumentRow.text)), 0))
            .join(DatasetVersionDocumentRow, DatasetVersionDocumentRow.document_id == DocumentRow.id)
            .where(DatasetVersionDocumentRow.version_id == version.id)
        )
        if len(version.questions) > HOSTED_QUESTION_LIMIT or length > HOSTED_TEXT_LIMIT:
            raise HTTPException(
                422, f"Hosted experiments support {HOSTED_QUESTION_LIMIT} questions and {HOSTED_TEXT_LIMIT:,} document characters.",
            )


def dispatch_hosted_experiment(experiment_id: UUID) -> None:
    dispatch_hosted_workflow({"experimentId": str(experiment_id)})


def dispatch_hosted_workflow(payload: dict[str, str]) -> None:
    origin = os.getenv("RAGOPT_PUBLIC_ORIGIN")
    secret = os.getenv("RAGOPT_WORKFLOW_SECRET")
    if not origin or not secret:
        raise OSError("Configure the hosted workflow URL and secret.")
    request = Request(
        f"{origin.rstrip('/')}/api/workflow/start",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {secret}", "Content-Type": "application/json"},
    )
    with urlopen(request, timeout=8) as response:
        if response.status != 202:
            raise OSError(f"Workflow startup returned HTTP {response.status}.")


def next_pipeline(options: ExperimentOptions, trials: list[TrialRow]) -> PipelineConfig:
    number = len(trials)
    if options.comparison is not None:
        return options.comparison.pipeline(number)
    initial = initial_trial_configs()
    if number < len(initial):
        return initial[number]

    # Recover Optuna's observations from committed trials. Use a stable seed per step.
    sampler = optuna.samplers.TPESampler(seed=(options.seed + number) % (2**32), n_startup_trials=3)
    study = optuna.create_study(direction="maximize", sampler=sampler)
    for row in trials:
        config = PipelineConfig.model_validate(row.config)
        study.enqueue_trial(config.model_dump(exclude={"cross_encoder_model"}))
        trial = study.ask()
        sample_config(trial)
        if row.result is None:
            study.tell(trial, state=optuna.trial.TrialState.FAIL)
        else:
            allowed, score = utility(BenchmarkMetrics.model_validate(row.result), options)
            study.tell(trial, score if allowed else score - 1_000_000)
    return sample_config(study.ask())


def finish_experiment(
    row: ExperimentRow, options: ExperimentOptions, trials: list[TrialRow], fingerprint: str,
    documents: list[TextDocument], questions: list[VersionQuestion], holdout: list[VersionQuestion],
) -> None:
    row.status = "completed"
    successful = [(trial, BenchmarkMetrics.model_validate(trial.result)) for trial in trials if trial.result]
    eligible = [
        (score, trial, metrics) for trial, metrics in successful
        for allowed, score in [utility(metrics, options)] if allowed
    ]
    if not eligible:
        if not successful:
            row.status = "failed"
        row.error = (
            "No successful trial satisfied your latency and cost limits." if successful
            else "Every trial failed. Check the hosted API log."
        )
        return

    _, winner, metrics = max(eligible, key=lambda item: item[0])
    config = PipelineConfig.model_validate(winner.config)
    recommendation = Recommendation(
        dataset_version_id=row.version_id, dataset_fingerprint=fingerprint, trial_number=winner.number,
        config=config, options=options, metrics=metrics,
        vector_mode="server" if os.getenv("RAGOPT_QDRANT_URL") else "local",
        dependency_versions={name: package_version(name) for name in ("qdrant-client", "fastembed", "rank-bm25", "optuna")},
        tuning_question_ids=[UUID(question["id"]) for question in questions],
        holdout_question_ids=[UUID(question["id"]) for question in holdout],
        comparison_trial_number=options.comparison_trial(winner.number),
    )
    if holdout:
        try:
            winner_result = evaluate_questions(row.version_id, documents, holdout, options.top_k, config, options.compute_usd_per_hour)
            recommendation.holdout_metrics = BenchmarkMetrics.model_validate(winner_result.model_dump())
            reference = recommendation.reference_pipeline()
            baseline_result = winner_result if config == reference else evaluate_questions(
                row.version_id, documents, holdout, options.top_k, reference, options.compute_usd_per_hour,
            )
            recommendation.holdout_baseline_metrics = BenchmarkMetrics.model_validate(baseline_result.model_dump())
        except Exception:
            logger.exception("Hosted experiment %s holdout evaluation failed", row.id)
            row.error = "At least one holdout evaluation failed. Check the hosted API log."
    row.recommendation = recommendation.model_dump(mode="json")


class StepRequest(BaseModel):
    number: int = Field(ge=0, le=HOSTED_TRIAL_LIMIT)


class StepResponse(BaseModel):
    done: bool


@router.post("/{experiment_id}/step")
def run_workflow_step(experiment_id: UUID, request: StepRequest) -> StepResponse:
    with Session(get_engine()) as session, session.begin():
        row = session.get(ExperimentRow, experiment_id, with_for_update=True)
        if row is None:
            raise HTTPException(404, "Experiment not found.")
        if row.status in ("completed", "failed"):
            return StepResponse(done=True)

        options = ExperimentOptions.model_validate(row.options)
        trials = list(session.scalars(
            select(TrialRow).where(TrialRow.experiment_id == experiment_id).order_by(TrialRow.number)
        ))
        if request.number < len(trials):
            return StepResponse(done=False)
        if request.number != len(trials) or request.number > options.trial_budget:
            raise HTTPException(409, "Hosted trial is out of sequence.")

        documents, questions = load_benchmark(row.version_id)
        questions, holdout = split_benchmark_questions(questions, options)
        row.status = "running"
        if request.number == options.trial_budget:
            version = session.get(DatasetVersionRow, row.version_id)
            assert version is not None
            finish_experiment(row, options, trials, version.fingerprint, documents, questions, holdout)
            return StepResponse(done=True)

        config = next_pipeline(options, trials)
        result = None
        error = None
        try:
            benchmark = evaluate_questions(
                row.version_id, documents, questions, options.top_k, config, options.compute_usd_per_hour,
            )
            result = benchmark.model_dump(mode="json")
        except Exception as exc:
            logger.exception("Hosted experiment %s trial %d failed", row.id, request.number)
            error = f"Pipeline evaluation failed ({type(exc).__name__})."
        session.add(TrialRow(
            experiment_id=experiment_id, number=request.number,
            config=config.model_dump(mode="json"), result=result, error=error,
        ))
        return StepResponse(done=False)


@router.post("/{experiment_id}/fail", status_code=204)
def fail_workflow(experiment_id: UUID) -> None:
    with Session(get_engine()) as session, session.begin():
        row = session.get(ExperimentRow, experiment_id, with_for_update=True)
        if row is not None and row.status not in ("completed", "failed"):
            row.status = "failed"
            row.error = "Hosted optimization stopped before finishing. Submit a new experiment to retry."
