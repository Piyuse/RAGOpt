import json
import logging
import os
from base64 import urlsafe_b64encode
from datetime import UTC, datetime, timedelta
from hmac import compare_digest, digest
from http.client import HTTPException as HTTPClientError, HTTPSConnection
from secrets import randbelow
from typing import Literal

from fastapi import HTTPException
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.database import get_engine
from app.hosting import reserve_usage
from app.models import EmailVerificationRow

Purpose = Literal["signup", "login"]
CODE_LIFETIME = timedelta(minutes=15)
RESEND_DELAY = timedelta(minutes=1)
SEND_WINDOW = timedelta(hours=1)
MAX_SENDS = 3
MAX_ATTEMPTS = 5
logger = logging.getLogger(__name__)


def code_hash(email: str, purpose: Purpose, code: str) -> str:
    secret = os.getenv("RAGOPT_EMAIL_CODE_SECRET", "")
    if len(secret) < 32:
        raise HTTPException(503, "Email verification is temporarily unavailable.")
    hashed = digest(secret.encode(), f"{purpose}\0{email}\0{code}".encode(), "sha256")
    return f"{purpose}:{urlsafe_b64encode(hashed).decode()}"


def send_email(api_key: str, sender: str, email: str, code: str) -> None:
    payload = json.dumps({
        "from": sender,
        "to": [email],
        "subject": "Your RAGOpt verification code",
        "text": f"Your RAGOpt verification code is {code}. It expires in 15 minutes. "
                "If you did not request this code, you can ignore this email.",
    })
    connection = HTTPSConnection("api.resend.com", timeout=10)
    try:
        connection.request("POST", "/emails", body=payload, headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        })
        status = connection.getresponse().status
    except (OSError, HTTPClientError):
        logger.warning("Email delivery request failed.")
        raise HTTPException(503, "Could not send a code. Try again in a minute.") from None
    finally:
        connection.close()
    if not 200 <= status < 300:
        logger.warning("Email provider returned HTTP %s.", status)
        raise HTTPException(503, "Could not send a code. Check the address and try again in a minute.")


def send_code(email: str, purpose: Purpose) -> None:
    api_key = os.getenv("RESEND_API_KEY")
    sender = os.getenv("RAGOPT_EMAIL_FROM")
    if not api_key or not sender:
        raise HTTPException(503, "Email verification is temporarily unavailable.")

    code = f"{randbelow(10**8):08d}"
    hashed = code_hash(email, purpose, code)
    with Session(get_engine()) as session, session.begin():
        session.execute(insert(EmailVerificationRow).values(email=email).on_conflict_do_nothing())
        row = session.get_one(EmailVerificationRow, email, with_for_update=True)
        now = datetime.now(UTC)
        if row.sent_at is not None and now < row.sent_at + RESEND_DELAY:
            raise HTTPException(429, "Wait one minute before requesting another code.")
        if row.window_started_at is None or now >= row.window_started_at + SEND_WINDOW:
            row.window_started_at = now
            row.sends = 0
        if row.sends >= MAX_SENDS:
            raise HTTPException(429, "Too many codes requested. Try again in an hour.")
        reserve_usage("signup", session=session)
        row.sent_at = now
        row.sends += 1
        row.code_hash = hashed
        row.expires_at = now + CODE_LIFETIME
        row.attempts = 0

    send_email(api_key, sender, email, code)


def consume_code(session: Session, email: str, purpose: Purpose, code: str) -> bool:
    row = session.get(EmailVerificationRow, email, with_for_update=True)
    if (
        row is None or row.code_hash is None or not row.code_hash.startswith(f"{purpose}:") or row.expires_at is None
        or row.expires_at <= datetime.now(UTC) or row.attempts >= MAX_ATTEMPTS
    ):
        return False
    row.attempts += 1
    if not compare_digest(row.code_hash, code_hash(email, purpose, code)):
        return False
    row.code_hash = None
    row.expires_at = None
    return True
