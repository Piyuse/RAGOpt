import logging
from uuid import UUID

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from kombu.exceptions import OperationalError
from pydantic import BaseModel, Field
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.answers import (
    AnswerProviderUnavailable, AnswerRequest, AnswerResponseError, AnswerScore, GenerateRequest, GenerationScore,
    MissingReferenceAnswerError, TrialAnswerRequest, evaluate_answer, generate_answer, generate_trial_answer,
)
from app.auth import CurrentUser
from app.database import DatabaseConfigurationError, get_engine
from app.evaluation import EmptyBenchmarkError, RetrievalBenchmark, UnknownEvaluationInputError, evaluate_benchmark
from app.experiments import (
    ExperimentDetail, ExperimentOptions, ExperimentSummary, TrialDetail, UnknownExperimentError,
    create_experiment, get_experiment, get_trial, list_experiments, record_enqueue_failure,
)
from app.hosted_experiments import dispatch_hosted_experiment, validate_hosted_experiment
from app.hosting import hosted, reserve_usage
from app.models import DatasetDocumentRow, DatasetRow, DatasetVersionRow, DocumentRow
from app.ownership import require_experiment, require_version
from app.playground import RecommendationQuestion, RecommendationResponse, ask_recommendation
from app.retrieval import PipelineConfig
from app.worker import run_experiment

router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)


class DocumentSummary(BaseModel):
    id: UUID
    filename: str


class DatasetSummary(BaseModel):
    id: UUID
    name: str
    document_ids: list[UUID]


class VersionSummary(BaseModel):
    id: UUID
    dataset_id: UUID
    fingerprint: str
    question_count: int


class Workspace(BaseModel):
    documents: list[DocumentSummary]
    datasets: list[DatasetSummary]
    versions: list[VersionSummary]


@router.get("/workspace")
def workspace(user: CurrentUser) -> Workspace:
    with Session(get_engine()) as session:
        documents = [DocumentSummary(id=id_, filename=filename) for id_, filename in session.execute(
            select(DocumentRow.id, DocumentRow.filename).where(DocumentRow.owner_id == user.id)
            .order_by(DocumentRow.filename, DocumentRow.id)
        )]
        membership: dict[UUID, list[UUID]] = {}
        links = select(DatasetDocumentRow.dataset_id, DatasetDocumentRow.document_id).join(
            DatasetRow, DatasetDocumentRow.dataset_id == DatasetRow.id
        ).where(DatasetRow.owner_id == user.id).order_by(DatasetDocumentRow.document_id)
        for dataset_id, doc_id in session.execute(links):
            membership.setdefault(dataset_id, []).append(doc_id)
        datasets = [DatasetSummary(id=id_, name=name, document_ids=membership.get(id_, [])) for id_, name in session.execute(
            select(DatasetRow.id, DatasetRow.name).where(DatasetRow.owner_id == user.id)
            .order_by(DatasetRow.name, DatasetRow.id)
        )]
        owned_versions = select(DatasetVersionRow).join(DatasetRow, DatasetVersionRow.dataset_id == DatasetRow.id).where(
            DatasetRow.owner_id == user.id
        ).order_by(DatasetVersionRow.id)
        versions = [VersionSummary(id=row.id, dataset_id=row.dataset_id, fingerprint=row.fingerprint, question_count=len(row.questions))
                    for row in session.scalars(owned_versions)]
    return Workspace(documents=documents, datasets=datasets, versions=versions)


class RetrievalBenchmarkRequest(BaseModel):
    dataset_version_id: UUID
    top_k: int = Field(default=3, ge=1, le=20)
    config: PipelineConfig = Field(default_factory=PipelineConfig)
    question_ids: set[UUID] | None = Field(default=None, min_length=1)


@router.post("/evaluations/retrieval/batch")
def post_retrieval_benchmark(request: RetrievalBenchmarkRequest, user: CurrentUser) -> RetrievalBenchmark:
    require_version(request.dataset_version_id, user.id)
    if hosted():
        validate_hosted_experiment(ExperimentOptions(dataset_version_id=request.dataset_version_id, trial_budget=1))
        reserve_usage("retrieval", user.id)
    return evaluate_benchmark(request.dataset_version_id, request.top_k, request.config, request.question_ids)


@router.post("/evaluations/answer")
def post_answer_evaluation(request: AnswerRequest, user: CurrentUser) -> AnswerScore:
    require_version(request.dataset_version_id, user.id)
    if request.use_ragas:
        reserve_usage("answers", user.id)
    try:
        return evaluate_answer(request)
    except (UnknownEvaluationInputError, AnswerProviderUnavailable, SQLAlchemyError, DatabaseConfigurationError):
        raise
    except Exception as error:
        logger.exception("Answer grading failed.")
        raise HTTPException(502, "Answer grading failed. Check the API log.") from error


@router.post("/evaluations/generate")
def post_generate_answer(request: GenerateRequest, user: CurrentUser) -> GenerationScore:
    require_version(request.dataset_version_id, user.id)
    if hosted():
        validate_hosted_experiment(ExperimentOptions(dataset_version_id=request.dataset_version_id, trial_budget=1))
    reserve_usage("answers", user.id)
    try:
        return generate_answer(request)
    except AnswerResponseError as error:
        raise HTTPException(502, str(error)) from error
    except (UnknownEvaluationInputError, AnswerProviderUnavailable, SQLAlchemyError, DatabaseConfigurationError):
        raise
    except Exception as error:
        logger.exception("Answer generation failed.")
        raise HTTPException(502, "Answer generation failed. Check the API log.") from error


@router.post("/experiments", status_code=202)
def post_experiment(options: ExperimentOptions, user: CurrentUser) -> ExperimentSummary:
    require_version(options.dataset_version_id, user.id)
    if hosted():
        validate_hosted_experiment(options)
        reserve_usage("experiments", user.id)
        experiment = create_experiment(options)
        try:
            dispatch_hosted_experiment(experiment.id)
        except OSError as error:
            logger.exception("Could not start hosted experiment %s", experiment.id)
            record_enqueue_failure(experiment.id, "The hosted workflow could not start. Try again later.")
            raise HTTPException(503, "The hosted workflow could not start. Try again later.") from error
        return experiment

    experiment = create_experiment(options)
    try:
        run_experiment.apply_async(args=[str(experiment.id)], retry=False)
    except (OperationalError, RedisError, OSError) as error:
        record_enqueue_failure(experiment.id)
        raise HTTPException(503, "The Redis job queue is unavailable.") from error
    return experiment


@router.get("/experiments")
def experiments(user: CurrentUser) -> list[ExperimentSummary]:
    return list_experiments(user.id)


@router.get("/experiments/{experiment_id}")
def experiment(experiment_id: UUID, user: CurrentUser) -> ExperimentDetail:
    require_experiment(experiment_id, user.id)
    return get_experiment(experiment_id)


@router.get("/experiments/{experiment_id}/trials/{number}")
def trial(experiment_id: UUID, number: int, user: CurrentUser) -> TrialDetail:
    require_experiment(experiment_id, user.id)
    return get_trial(experiment_id, number)


@router.post("/experiments/{experiment_id}/trials/{number}/answer")
def post_trial_answer(experiment_id: UUID, number: int, request: TrialAnswerRequest, user: CurrentUser) -> GenerationScore:
    require_experiment(experiment_id, user.id)
    saved_trial = get_trial(experiment_id, number)
    if saved_trial.result is None:
        raise HTTPException(409, "This trial has no saved retrieval results.")
    reserve_usage("answers", user.id)

    try:
        return generate_trial_answer(saved_trial.result, request)
    except MissingReferenceAnswerError as error:
        raise HTTPException(422, str(error)) from error
    except AnswerResponseError as error:
        raise HTTPException(502, str(error)) from error
    except (UnknownEvaluationInputError, AnswerProviderUnavailable, SQLAlchemyError, DatabaseConfigurationError):
        raise
    except Exception as error:
        logger.exception("Trial answer generation or grading failed.")
        raise HTTPException(502, "Answer generation or grading failed. Check the API log.") from error


@router.post("/experiments/{experiment_id}/ask")
def post_recommendation_question(
    experiment_id: UUID, request: RecommendationQuestion, user: CurrentUser,
) -> RecommendationResponse:
    require_experiment(experiment_id, user.id)
    recommendation = get_experiment(experiment_id).recommendation
    if recommendation is None:
        raise HTTPException(409, "This experiment has no recommendation yet.")
    reserve_usage("retrieval", user.id)
    if request.generate_answer or request.decompose:
        reserve_usage("answers", user.id)
    return ask_recommendation(recommendation, request)


@router.get("/experiments/{experiment_id}/export")
def export_config(experiment_id: UUID, user: CurrentUser) -> JSONResponse:
    require_experiment(experiment_id, user.id)
    recommendation = get_experiment(experiment_id).recommendation
    if recommendation is None:
        raise HTTPException(409, "This experiment has no recommendation yet.")
    return JSONResponse(
        recommendation.model_dump(mode="json"),
        headers={"Content-Disposition": f'attachment; filename="ragopt-{experiment_id}.json"'},
    )
