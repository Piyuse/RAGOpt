from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.database import get_engine
from app.dataset_questions import EvidenceInput, QuestionInput, save_question
from app.datasets import publish_dataset_version
from app.models import DatasetDocumentRow, DatasetRow, DocumentRow

SAMPLE_TEXT = (
    "Library hours\nThe library closes at 6 PM on Fridays. Normal weekday opening time is 9 AM.\n\n"
    "Loans and fees\nMembers can borrow books for 21 days. Overdue books incur a fee of $1 per day.\n\n"
    "Room bookings\nStudy rooms may be booked for up to two hours. Members reserve rooms through the library desk."
)
SAMPLE_ITEMS = [
    ("When does the library close on Friday?", "6 PM", "The library closes at 6 PM on Fridays."),
    ("How long are books loaned for?", "21 days", "Members can borrow books for 21 days."),
    ("How long can a study room be reserved?", "Two hours", "Study rooms may be booked for up to two hours."),
]


def create_sample_dataset(owner_id: UUID) -> tuple[UUID, UUID]:
    dataset_id, document_id = uuid4(), uuid4()
    filename = "Library handbook.txt"
    with Session(get_engine()) as session, session.begin():
        session.add(DatasetRow(id=dataset_id, name="Sample library handbook", owner_id=owner_id))
        session.add(DocumentRow(id=document_id, filename=filename, text=SAMPLE_TEXT, owner_id=owner_id))
        session.flush()
        session.add(DatasetDocumentRow(dataset_id=dataset_id, document_id=document_id))
        session.flush()
        documents = {document_id: (filename, SAMPLE_TEXT)}
        for question, answer, evidence in SAMPLE_ITEMS:
            question_input = QuestionInput(question, answer, [EvidenceInput(document_id=document_id, quote=evidence)])
            save_question(session, dataset_id, question_input, documents)
        session.flush()
        version = publish_dataset_version(session, dataset_id)
    return dataset_id, version.id
