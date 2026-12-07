import os
from uuid import UUID

from celery import Celery
from sqlalchemy.exc import OperationalError

from app.answer_batches import fail_answer_batch, run_answer_batch_step
from app.experiments import execute_experiment


celery_app = Celery("ragopt", broker=os.getenv("RAGOPT_REDIS_URL", "redis://127.0.0.1:6379/0"))
celery_app.conf.update(
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_timeout=3,
    broker_transport_options={"visibility_timeout": 86400, "socket_connect_timeout": 3},
)


@celery_app.task(name="ragopt.run_experiment", autoretry_for=(OperationalError,), retry_backoff=True, max_retries=3)
def run_experiment(experiment_id: str) -> None:
    execute_experiment(UUID(experiment_id))


@celery_app.task(name="ragopt.run_answer_batch", bind=True, max_retries=3)
def run_answer_batch(self, batch_id: str) -> None:
    identifier = UUID(batch_id)
    try:
        number = 0
        while not run_answer_batch_step(identifier, number):
            number += 1
    except OperationalError as error:
        if self.request.retries < self.max_retries:
            raise self.retry(exc=error, countdown=2 ** self.request.retries)
        fail_answer_batch(identifier, "The worker could not finish the answer batch.")
        raise
    except Exception:
        fail_answer_batch(identifier, "The worker could not finish the answer batch.")
        raise
