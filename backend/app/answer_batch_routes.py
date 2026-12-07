from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from kombu.exceptions import OperationalError
from pydantic import BaseModel, Field
from redis.exceptions import RedisError

from app.answer_batches import (
    AnswerBatchDetail, AnswerBatchPlan, AnswerBatchRequest, AnswerBatchSummary, answer_batch_plan,
    create_answer_batch, fail_answer_batch, get_answer_batch, list_answer_batches, run_answer_batch_step,
)
from app.auth import CurrentUser
from app.hosted_experiments import dispatch_hosted_workflow
from app.hosting import hosted, require_workflow_secret
from app.ownership import require_experiment
from app.worker import run_answer_batch

router = APIRouter(prefix="/api/experiments/{experiment_id}/answer-batches")
internal_router = APIRouter(
    prefix="/api/internal/answer-batches", dependencies=[Depends(require_workflow_secret)], include_in_schema=False,
)


class StepRequest(BaseModel):
    number: int = Field(ge=0)


@router.get("/plan")
def plan(experiment_id: UUID, user: CurrentUser) -> AnswerBatchPlan:
    require_experiment(experiment_id, user.id)
    return answer_batch_plan(experiment_id)


@router.get("")
def history(experiment_id: UUID, user: CurrentUser) -> list[AnswerBatchSummary]:
    require_experiment(experiment_id, user.id)
    return list_answer_batches(experiment_id)


@router.post("", status_code=202)
def start_batch(experiment_id: UUID, request: AnswerBatchRequest, user: CurrentUser) -> AnswerBatchSummary:
    require_experiment(experiment_id, user.id)
    batch = create_answer_batch(experiment_id, user.id, request)
    try:
        if hosted():
            dispatch_hosted_workflow({"answerBatchId": str(batch.id)})
        else:
            run_answer_batch.apply_async(args=[str(batch.id)], retry=False)
    except (OperationalError, RedisError, OSError) as error:
        message = "The answer batch could not start. Check the workflow or Redis queue."
        fail_answer_batch(batch.id, message)
        raise HTTPException(503, message) from error
    return batch


@router.get("/{batch_id}")
def detail(experiment_id: UUID, batch_id: UUID, user: CurrentUser) -> AnswerBatchDetail:
    require_experiment(experiment_id, user.id)
    return get_answer_batch(experiment_id, batch_id)


@internal_router.post("/{batch_id}/step")
def step(batch_id: UUID, request: StepRequest) -> dict[str, bool]:
    return {"done": run_answer_batch_step(batch_id, request.number)}


@internal_router.post("/{batch_id}/fail", status_code=204)
def workflow_failed(batch_id: UUID) -> None:
    fail_answer_batch(batch_id, "The hosted workflow could not finish the answer batch.")
