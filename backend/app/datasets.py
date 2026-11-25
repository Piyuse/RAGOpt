from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_engine
from app.models import DatasetDocumentRow, DatasetRow, DocumentRow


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
