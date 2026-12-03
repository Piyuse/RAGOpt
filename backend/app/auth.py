import os
from datetime import UTC, datetime, timedelta
from hashlib import scrypt, sha256
from hmac import compare_digest
from secrets import token_bytes, token_urlsafe
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field, StringConstraints
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_engine
from app.email_verification import consume_code, send_code
from app.models import SessionRow, UserRow

router = APIRouter(prefix="/api/auth")
COOKIE = "ragopt_session"
SESSION_AGE = timedelta(days=7)
CODE = Annotated[str, StringConstraints(pattern=r"^[0-9]{8}$")]
INVALID_CODE = "The verification code is incorrect or expired. Try again or request a new code."
EMAIL_ALREADY_REGISTERED = "An account already uses this email. Sign in instead."


class EmailAddress(BaseModel):
    email: EmailStr


class Credentials(EmailAddress):
    password: str = Field(min_length=1, max_length=128)


class Signup(Credentials):
    password: str = Field(min_length=12, max_length=128)
    code: CODE


class Login(Credentials):
    code: CODE | None = None


class VerificationRequired(BaseModel):
    verification_required: bool = True


class CurrentAccount(BaseModel):
    id: UUID
    email: str


def password_digest(password: str, salt: bytes) -> bytes:
    return scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2)


def check_origin(request: Request) -> None:
    # The Vite proxy keeps browser API requests on the same origin.
    origin = request.headers.get("origin")
    host = request.headers.get("host", "").lower()
    public_origin = os.getenv("RAGOPT_PUBLIC_ORIGIN", "").rstrip("/").lower()
    allowed = {public_origin} if public_origin else {f"http://{host}", f"https://{host}"}
    if request.headers.get("sec-fetch-site") in {"same-site", "cross-site"} or (
        origin and origin.lower() not in allowed
    ):
        raise HTTPException(403, "Use this application to make the request.")


def token_digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def start_session(session: Session, user_id: UUID) -> str:
    token = token_urlsafe(32)
    now = datetime.now(UTC)
    session.execute(delete(SessionRow).where(SessionRow.user_id == user_id, SessionRow.expires_at <= now))
    session.add(SessionRow(token_hash=token_digest(token), user_id=user_id, expires_at=now + SESSION_AGE))
    return token


def session_response(response: Response, account: CurrentAccount, token: str) -> CurrentAccount:
    response.set_cookie(
        COOKIE, token, max_age=int(SESSION_AGE.total_seconds()), httponly=True,
        secure=os.getenv("RAGOPT_SECURE_COOKIES") == "1", samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"
    return account


def require_user(request: Request) -> CurrentAccount:
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        check_origin(request)
    token = request.cookies.get(COOKIE)
    if token:
        with Session(get_engine()) as session:
            user = session.scalar(
                select(UserRow).join(SessionRow, SessionRow.user_id == UserRow.id).where(
                    SessionRow.token_hash == token_digest(token), SessionRow.expires_at > datetime.now(UTC),
                    UserRow.email_verified_at.is_not(None),
                )
            )
            if user is not None:
                return CurrentAccount(id=user.id, email=user.email)
    raise HTTPException(401, "Sign in to open your workspace.")


CurrentUser = Annotated[CurrentAccount, Depends(require_user)]


@router.post("/signup/code", status_code=204)
def signup_code(data: EmailAddress, request: Request) -> Response:
    check_origin(request)
    email = data.email.lower()
    with Session(get_engine()) as session:
        exists = session.scalar(select(UserRow.id).where(UserRow.email == email)) is not None
    if exists:
        raise HTTPException(409, EMAIL_ALREADY_REGISTERED)
    send_code(email, "signup")
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post("/signup", status_code=201)
def signup(data: Signup, request: Request, response: Response) -> CurrentAccount:
    check_origin(request)
    email = data.email.lower()
    account = CurrentAccount(id=uuid4(), email=email)
    token = None
    try:
        with Session(get_engine()) as session, session.begin():
            if consume_code(session, email, "signup", data.code):
                salt = token_bytes(16)
                digest = password_digest(data.password, salt)
                session.add(UserRow(
                    id=account.id, email=email, password_hash=f"{salt.hex()}:{digest.hex()}",
                    email_verified_at=datetime.now(UTC),
                ))
                session.flush()
                token = start_session(session, account.id)
    except IntegrityError as error:
        raise HTTPException(409, EMAIL_ALREADY_REGISTERED) from error
    if token is None:
        raise HTTPException(400, INVALID_CODE)
    return session_response(response, account, token)


@router.post("/login")
def login(data: Login, request: Request, response: Response) -> CurrentAccount | VerificationRequired:
    check_origin(request)
    token = None
    with Session(get_engine()) as session, session.begin():
        user = session.scalar(select(UserRow).where(UserRow.email == data.email.lower()).with_for_update())
        salt, expected = user.password_hash.split(":") if user else ("00" * 16, "00" * 64)
        valid = compare_digest(password_digest(data.password, bytes.fromhex(salt)), bytes.fromhex(expected))
        if user is None or not valid:
            raise HTTPException(401, "Email or password is incorrect.")
        account = CurrentAccount(id=user.id, email=user.email)
        if user.email_verified_at is not None:
            token = start_session(session, user.id)
        elif data.code is not None and consume_code(session, user.email, "login", data.code):
            user.email_verified_at = datetime.now(UTC)
            session.execute(delete(SessionRow).where(SessionRow.user_id == user.id))
            token = start_session(session, user.id)
    if token is not None:
        return session_response(response, account, token)
    if data.code is not None:
        raise HTTPException(400, INVALID_CODE)
    send_code(account.email, "login")
    response.status_code = 202
    response.headers["Cache-Control"] = "no-store"
    return VerificationRequired()


@router.get("/me")
def current_user(user: CurrentUser, response: Response) -> CurrentAccount:
    response.headers["Cache-Control"] = "no-store"
    return user


@router.post("/logout", status_code=204)
def logout(request: Request) -> Response:
    check_origin(request)
    token = request.cookies.get(COOKIE)
    if token:
        with Session(get_engine()) as session, session.begin():
            session.execute(delete(SessionRow).where(SessionRow.token_hash == token_digest(token)))
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, httponly=True, secure=os.getenv("RAGOPT_SECURE_COOKIES") == "1", samesite="strict")
    return response
