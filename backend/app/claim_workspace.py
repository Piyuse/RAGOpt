"""Assign the pre-account workspace to an existing account from the server CLI."""

import argparse

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.database import get_engine
from app.models import DatasetRow, DocumentRow, UserRow


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    args = parser.parse_args()
    with Session(get_engine()) as session, session.begin():
        user_id = session.scalar(select(UserRow.id).where(UserRow.email == args.email.strip().lower()))
        if user_id is None:
            parser.error("Create the account before assigning the workspace.")
        for model in (DocumentRow, DatasetRow):
            session.execute(update(model).where(model.owner_id.is_(None)).values(owner_id=user_id))
    print("Legacy workspace assigned.")


if __name__ == "__main__":
    main()
