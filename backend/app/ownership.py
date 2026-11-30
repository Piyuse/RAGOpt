from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_engine
from app.models import DatasetRow, DatasetVersionRow, ExperimentRow


def require_dataset(dataset_id: UUID, owner_id: UUID) -> None:
    with Session(get_engine()) as session:
        found = session.scalar(select(DatasetRow.id).where(DatasetRow.id == dataset_id, DatasetRow.owner_id == owner_id))
    if found is None:
        raise HTTPException(404, "Dataset not found.")


def require_version(version_id: UUID, owner_id: UUID) -> None:
    with Session(get_engine()) as session:
        found = session.scalar(
            select(DatasetVersionRow.id).join(DatasetRow, DatasetVersionRow.dataset_id == DatasetRow.id)
            .where(DatasetVersionRow.id == version_id, DatasetRow.owner_id == owner_id)
        )
    if found is None:
        raise HTTPException(404, "Dataset version not found.")


def require_experiment(experiment_id: UUID, owner_id: UUID) -> None:
    with Session(get_engine()) as session:
        found = session.scalar(
            select(ExperimentRow.id).join(DatasetVersionRow, ExperimentRow.version_id == DatasetVersionRow.id)
            .join(DatasetRow, DatasetVersionRow.dataset_id == DatasetRow.id)
            .where(ExperimentRow.id == experiment_id, DatasetRow.owner_id == owner_id)
        )
    if found is None:
        raise HTTPException(404, "Experiment not found.")
