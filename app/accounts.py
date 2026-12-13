"""Accounts: passwords, invite code and sign-in sessions.

A session is a random token in an HttpOnly cookie. Only its hash is stored, so a copy of the database can't be used
to sign in. Passwords are hashed with scrypt.
"""
import asyncio
import base64
import hashlib
import hmac
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Account, User, UserSession

COOKIE = "hm_session"
SIGNUP_LOCK_ID = 7_401_002  # see REFRESH_LOCK_ID
_SCRYPT = {"n": 2**15, "r": 8, "p": 1, "maxmem": 64 * 1024 * 1024}


class SignInError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, dklen=32, **_SCRYPT)


async def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = await asyncio.to_thread(_hash, password, salt)  # slow on purpose, so keep it off the event loop
    return f"{base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


async def check_password(password: str, stored: str | None) -> bool:
    """Takes as long for an unknown account as for a wrong password, so timing doesn't reveal who has one."""
    salt, digest = (base64.b64decode(p) for p in stored.split("$")) if stored else (b"\0" * 16, b"")
    return hmac.compare_digest(await asyncio.to_thread(_hash, password, salt), digest)


def clean_email(email: str) -> str:
    email = email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise SignInError("That doesn't look like an email address.")
    return email


async def sign_up(session: AsyncSession, email: str, password: str, invite_code: str, name: str | None = None) -> User:
    if not settings.invite_code.strip():
        raise SignInError("Sign-ups are closed. Whoever runs this site needs to set INVITE_CODE.", 403)
    if not hmac.compare_digest(invite_code.strip().encode(), settings.invite_code.strip().encode()):
        raise SignInError("That invite code isn't right. Check it with the person who sent you the link.", 403)
    email = clean_email(email)
    password_hash = await hash_password(password)
    # One sign-up at a time, so two at once can't both take the last place
    await session.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": SIGNUP_LOCK_ID})
    # Also true for accounts from before passwords existed: only scripts.accounts can claim those
    if await session.scalar(select(User.id).where(User.email == email)):
        raise SignInError("This email already has an account. Sign in instead, or ask whoever runs this site "
                          "to reset your password.", 409)
    if await session.scalar(select(func.count()).select_from(Account)) >= settings.max_accounts:
        raise SignInError("This site is full: no more accounts can be created.", 403)
    user = User(email=email, name=name)
    session.add(user)
    await session.flush()
    session.add(Account(user_id=user.id, password_hash=password_hash))
    await session.commit()
    return user


async def sign_in(session: AsyncSession, email: str, password: str) -> User:
    row = (await session.execute(select(User, Account.password_hash).join(Account, Account.user_id == User.id)
                                 .where(User.email == email.strip().lower()))).first()
    if not await check_password(password, row[1] if row else None):
        raise SignInError("Wrong email or password.", 401)
    return row[0]


async def set_password(session: AsyncSession, user_id: uuid.UUID, password: str) -> None:
    """Also signs the account out everywhere."""
    account = await session.get(Account, user_id)
    if account is None:
        account = Account(user_id=user_id)
        session.add(account)
    account.password_hash = await hash_password(password)
    await session.execute(delete(UserSession).where(UserSession.user_id == user_id))
    await session.commit()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def start_session(session: AsyncSession, user_id: uuid.UUID) -> str:
    now, token = datetime.now(timezone.utc), secrets.token_urlsafe(32)
    await session.execute(delete(UserSession).where(UserSession.expires_at < now))
    session.add(UserSession(token_hash=_token_hash(token), user_id=user_id,
                            expires_at=now + timedelta(days=settings.session_days)))
    await session.commit()
    return token


async def user_for_token(session: AsyncSession, token: str | None) -> User | None:
    if not token:
        return None
    return await session.scalar(
        select(User).join(UserSession, UserSession.user_id == User.id)
        .where(UserSession.token_hash == _token_hash(token), UserSession.expires_at > datetime.now(timezone.utc)))


async def end_session(session: AsyncSession, token: str | None) -> None:
    if token:
        await session.execute(delete(UserSession).where(UserSession.token_hash == _token_hash(token)))
        await session.commit()
