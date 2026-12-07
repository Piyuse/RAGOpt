import os
from datetime import UTC, datetime
from hmac import compare_digest
from typing import Annotated
from uuid import UUID

from fastapi import Header, HTTPException
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.database import get_engine
from app.models import UsageRow

HOSTED_TRIAL_LIMIT = 8
HOSTED_QUESTION_LIMIT = 20
HOSTED_TEXT_LIMIT = 100_000
HOSTED_LIMITS = {
    "signup": (1, 30), "uploads": (6, 60), "sample": (2, 30),
    "experiments": (3, 20), "retrieval": (20, 150), "answers": (10, 60),
}


def hosted() -> bool:
    return os.getenv("RAGOPT_HOSTED") == "1"


def require_workflow_secret(authorization: Annotated[str, Header()] = "") -> None:
    secret = os.getenv("RAGOPT_WORKFLOW_SECRET")
    if not hosted() or not secret or not compare_digest(authorization.encode(), f"Bearer {secret}".encode()):
        raise HTTPException(404, "Route not found.")


def reserve_usage(
    action: str, user_id: UUID | None = None, *, session: Session | None = None, units: int = 1,
) -> None:
    if not hosted():
        return
    if session is None:
        with Session(get_engine()) as owned_session, owned_session.begin():
            reserve_usage(action, user_id, session=owned_session, units=units)
        return


    per_user, global_limit = HOSTED_LIMITS[action]
    limits = [("global", global_limit)]
    if user_id is not None:
        limits.append((str(user_id), per_user))
    day = datetime.now(UTC).date()
    for scope, limit in limits:
        if units > limit:
            raise HTTPException(429, "Daily demo limit reached. Try again tomorrow (UTC).")
        statement = insert(UsageRow).values(day=day, action=action, scope=scope, count=units)
        reserved = session.scalar(statement.on_conflict_do_update(
            index_elements=[UsageRow.day, UsageRow.action, UsageRow.scope],
            set_={"count": UsageRow.count + units},
            where=UsageRow.count <= limit - units,
        ).returning(UsageRow.count))
        if reserved is None:
            raise HTTPException(429, "Daily demo limit reached. Try again tomorrow (UTC).")
