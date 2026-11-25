import json
from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_engine
from app.models import (
    DatasetDocumentRow,
    DatasetRow,
    DatasetVersionDocumentRow,
    DatasetVersionRow,
    DocumentRow,
)


class UnknownDocumentError(Exception):
    pass


def create_dataset(name: str, document_ids: set[UUID]) -> UUID:
    dataset_id = uuid4()

    with Session(get_engine()) as session, session.begin():
        existing_ids = set(
            session.scalars(
                select(DocumentRow.id).where(DocumentRow.id.in_(document_ids))
            )
        )
        if existing_ids != document_ids:
            raise UnknownDocumentError("One or more document IDs were not found.")

        session.add(DatasetRow(id=dataset_id, name=name))
        session.flush()

        session.add_all(
            DatasetDocumentRow(dataset_id=dataset_id, document_id=document_id)
            for document_id in document_ids
        )

    return dataset_id


class UnknownDatasetError(Exception):
    pass


@dataclass(frozen=True)
class DatasetVersion:
    id: UUID
    fingerprint: str
    document_ids: tuple[UUID, ...]


def create_dataset_version(dataset_id: UUID) -> DatasetVersion:
    version_id = uuid4()

    with Session(get_engine()) as session, session.begin():
        if session.get(DatasetRow, dataset_id) is None:
            raise UnknownDatasetError("Dataset not found.")

        rows = session.execute(
            select(DocumentRow.id, DocumentRow.filename, DocumentRow.text)
            .join(DatasetDocumentRow, DatasetDocumentRow.document_id == DocumentRow.id)
            .where(DatasetDocumentRow.dataset_id == dataset_id)
            .order_by(DocumentRow.id)
        ).all()

        manifest = [
            (str(document_id), filename, sha256(text.encode("utf-8")).hexdigest())
            for document_id, filename, text in rows
        ]
        manifest_bytes = json.dumps(manifest, separators=(",", ":")).encode("utf-8")
        fingerprint = sha256(manifest_bytes).hexdigest()
        document_ids = tuple(document_id for document_id, _, _ in rows)

        session.add(
            DatasetVersionRow(
                id=version_id, dataset_id=dataset_id, fingerprint=fingerprint
            )
        )
        session.flush()
        session.add_all(
            DatasetVersionDocumentRow(version_id=version_id, document_id=document_id)
            for document_id in document_ids
        )

    return DatasetVersion(
        id=version_id, fingerprint=fingerprint, document_ids=document_ids
    )
