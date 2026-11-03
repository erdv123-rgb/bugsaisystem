"""Password hashing and signed session tokens for local user accounts.

Uses only the Python standard library:
- passwords are hashed with scrypt and a random salt;
- session tokens are HMAC-SHA256 signed with AUTH_SECRET_KEY and expire after
  SESSION_TTL_HOURS. A token also carries a fingerprint of the user's password hash,
  so changing a password signs out that user's existing sessions, and the id of its
  user_sessions row (Stage 7), so a session can be ended (sign out, or by an admin).
"""

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from dataclasses import dataclass
from functools import lru_cache

from rag_backend.config.settings import get_settings

logger = logging.getLogger(__name__)

USERNAME_MAX_LENGTH = 64
USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
USERNAME_RULES = (
    f"Usernames must be 1-{USERNAME_MAX_LENGTH} characters: lowercase letters, digits, "
    "dots, dashes or underscores, starting with a letter or digit."
)
MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 256
EMAIL_MAX_LENGTH = 320
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
LOGIN_IDENTIFIER_RULES = "Enter a valid email address or username."
# A Google-verified user without a password has this long to create one.
PASSWORD_SETUP_PURPOSE = "password-setup"
PASSWORD_SETUP_TTL_SECONDS = 15 * 60

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32


def normalize_username(raw: str) -> str:
    """Return the canonical (trimmed, lowercase) username or raise ValueError."""
    username = (raw or "").strip().lower()
    if not USERNAME_PATTERN.fullmatch(username):
        raise ValueError(USERNAME_RULES)
    return username


def normalize_email(raw: str) -> str:
    """Return the canonical (trimmed, lowercase) email or raise ValueError."""
    email = (raw or "").strip().lower()
    if len(email) > EMAIL_MAX_LENGTH or not EMAIL_PATTERN.fullmatch(email):
        raise ValueError(LOGIN_IDENTIFIER_RULES)
    return email


def normalize_login_identifier(raw: str) -> str:
    """Sign-in accepts an email address or a username; return it normalized."""
    value = (raw or "").strip()
    if "@" in value:
        return normalize_email(value)
    return normalize_username(value)


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64decode(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${_b64encode(salt)}${_b64encode(digest)}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored_hash.split("$")
        if scheme != "scrypt":
            return False
        expected = _b64decode(digest)
        actual = hashlib.scrypt(
            password.encode("utf-8"), salt=_b64decode(salt), n=int(n), r=int(r), p=int(p),
            dklen=len(expected),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


@lru_cache(maxsize=1)
def dummy_password_hash() -> str:
    """A hash to verify against when the username is unknown, so response time
    does not reveal which usernames exist."""
    return hash_password(secrets.token_urlsafe(16))


@lru_cache(maxsize=1)
def _signing_key() -> bytes:
    secret = get_settings().auth_secret_key
    if secret:
        return secret.encode("utf-8")
    # Only reachable in development: startup refuses to run elsewhere without the secret.
    logger.warning(
        "AUTH_SECRET_KEY is not set: using a temporary key. Users must sign in again "
        "after every backend restart (development only)."
    )
    return secrets.token_bytes(32)


def _sign(message: str) -> str:
    return _b64encode(hmac.new(_signing_key(), message.encode("ascii"), hashlib.sha256).digest())


def password_fingerprint(password_hash: str | None) -> str:
    # Google-only accounts have no password hash; their sessions end when the account is
    # deactivated (or when a password is set for them).
    return _sign("pwd:" + (password_hash or ""))[:22]


@dataclass(frozen=True)
class SessionClaims:
    username: str
    password_fingerprint: str
    expires_at: int
    session_id: str


def new_session_id() -> str:
    return secrets.token_urlsafe(24)  # 32 characters


def create_session_token(username: str, password_hash: str | None, ttl_seconds: int, session_id: str = "") -> str:
    payload = {
        "sub": username,
        "exp": int(time.time()) + ttl_seconds,
        "pwd": password_fingerprint(password_hash),
        "sid": session_id,
    }
    body = _b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return f"{body}.{_sign(body)}"


def read_session_token(token: str) -> SessionClaims | None:
    """Return the token's claims if its signature is valid and it has not expired."""
    try:
        body, signature = token.split(".")
        if not hmac.compare_digest(signature, _sign(body)):
            return None
        payload = json.loads(_b64decode(body))
        username, expires_at, fingerprint = payload["sub"], payload["exp"], payload["pwd"]
        # Tokens issued before Stage 7 have no session id: they are no longer accepted.
        session_id = payload["sid"]
    except (ValueError, KeyError, TypeError, UnicodeError):
        return None
    if not isinstance(username, str) or not isinstance(fingerprint, str):
        return None
    if not isinstance(session_id, str) or not session_id:
        return None
    if not isinstance(expires_at, int) or expires_at <= int(time.time()):
        return None
    return SessionClaims(username=username, password_fingerprint=fingerprint, expires_at=expires_at, session_id=session_id)


# --- Short-lived signed payloads (used for the Google sign-in round trip) ---------------
# Signed with a purpose prefix, so such a payload can never be accepted as a session
# token and a session token can never be accepted as one of these.


def create_signed_payload(payload: dict, purpose: str, ttl_seconds: int) -> str:
    data = dict(payload, exp=int(time.time()) + ttl_seconds)
    body = _b64encode(json.dumps(data, separators=(",", ":")).encode("utf-8"))
    return f"{body}.{_sign(purpose + ':' + body)}"


def read_signed_payload(token: str, purpose: str) -> dict | None:
    """Return the payload if the signature and purpose match and it has not expired."""
    try:
        body, signature = token.split(".")
        if not hmac.compare_digest(signature, _sign(purpose + ":" + body)):
            return None
        payload = json.loads(_b64decode(body))
    except (ValueError, TypeError, UnicodeError):
        return None
    if not isinstance(payload, dict):
        return None
    expires_at = payload.get("exp")
    if not isinstance(expires_at, int) or expires_at <= int(time.time()):
        return None
    return payload


# --- Password setup after Google verification -----------------------------------------
# A Google-verified account without a password gets this token instead of a session.
# It only allows creating the first password for that one account.


def create_password_setup_token(username: str, google_subject_id: str) -> str:
    return create_signed_payload(
        {"sub": username, "gsub": google_subject_id},
        PASSWORD_SETUP_PURPOSE,
        PASSWORD_SETUP_TTL_SECONDS,
    )


def read_password_setup_token(token: str) -> tuple[str, str] | None:
    """Return (username, Google subject ID) if the token is valid and not expired."""
    payload = read_signed_payload(token, PASSWORD_SETUP_PURPOSE)
    if payload is None:
        return None
    username, subject = payload.get("sub"), payload.get("gsub")
    if not isinstance(username, str) or not isinstance(subject, str) or not username or not subject:
        return None
    return username, subject
