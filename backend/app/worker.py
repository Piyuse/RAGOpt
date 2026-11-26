import os
from uuid import UUID

from celery import Celery
from sqlalchemy.exc import OperationalError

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
