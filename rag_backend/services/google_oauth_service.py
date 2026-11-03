"""Sign in with Google: OpenID Connect authorization code flow with PKCE.

Google only proves who the user is (its stable account ID "sub" and a verified email).
The application's own database decides the role; this module never sets a role other
than "pending" for a brand-new account.

Flow:
1. start_google_sign_in() builds Google's authorization URL with a random state, nonce
   and PKCE code challenge (scopes: openid email profile; no Gmail or other API access).
   The state, nonce and code verifier travel in a short-lived signed "transaction"
   that the Next.js server keeps in an httpOnly cookie.
2. Google redirects the browser to the Next.js callback with a one-time code. The
   callback sends the code, the returned state and the transaction to this backend.
3. read_transaction() checks the signature, expiry and state (CSRF protection).
4. GoogleTokenClient.exchange_code() redeems the code at Google's token endpoint with
   the client secret and the PKCE verifier (server to server, over HTTPS).
5. validate_id_token() checks the ID token's issuer, audience, expiry, nonce and
   verified email.
6. resolve_google_user() finds or creates the local account.
No Google access or refresh token is stored.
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
from urllib.parse import urlencode

import httpx
from sqlalchemy.exc import IntegrityError

from rag_backend.config.settings import Settings
from rag_backend.database.models import User
from rag_backend.database.repositories import DocumentMetadataRepository, UserRepository
from rag_backend.services.auth_service import (
    USERNAME_PATTERN,
    create_signed_payload,
    read_signed_payload,
)
from rag_backend.services.roles import PENDING

logger = logging.getLogger(__name__)

GOOGLE_AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_ISSUERS = frozenset({"https://accounts.google.com", "accounts.google.com"})
# Identity only: no Gmail, Drive or other Google API scopes.
GOOGLE_SCOPES = "openid email profile"
TRANSACTION_PURPOSE = "google-oauth"
TRANSACTION_TTL_SECONDS = 600
CLOCK_SKEW_SECONDS = 60
MAX_SUBJECT_LENGTH = 255


class GoogleSignInError(Exception):
    """A sign-in failure with a short machine-readable code and a safe message."""

    def __init__(self, error_code: str, message: str, status_code: int) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.status_code = status_code


def not_configured() -> GoogleSignInError:
    return GoogleSignInError(
        "google_not_configured", "Google sign-in is not set up on this server.", 503
    )


def _invalid_state() -> GoogleSignInError:
    return GoogleSignInError(
        "invalid_state", "The sign-in attempt expired or was not valid. Please try again.", 400
    )


def _google_failed() -> GoogleSignInError:
    return GoogleSignInError("google_failed", "Google sign-in failed. Please try again.", 401)


@dataclass(frozen=True)
class GoogleIdentity:
    subject: str
    email: str
    name: str | None


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def pkce_challenge(code_verifier: str) -> str:
    return _b64url(hashlib.sha256(code_verifier.encode("ascii")).digest())


def start_google_sign_in(settings: Settings) -> tuple[str, str]:
    """Return (Google authorization URL, signed transaction for the callback)."""
    if not settings.google_oauth_enabled:
        raise not_configured()

    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    code_verifier = secrets.token_urlsafe(64)
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": GOOGLE_SCOPES,
        "state": state,
        "nonce": nonce,
        "code_challenge": pkce_challenge(code_verifier),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    transaction = create_signed_payload(
        {"state": state, "nonce": nonce, "verifier": code_verifier},
        TRANSACTION_PURPOSE,
        TRANSACTION_TTL_SECONDS,
    )
    return f"{GOOGLE_AUTHORIZATION_ENDPOINT}?{urlencode(params)}", transaction


def read_transaction(transaction: str, state: str) -> dict[str, str]:
    """Verify the signed transaction and that Google returned the same state."""
    payload = read_signed_payload(transaction, TRANSACTION_PURPOSE)
    if payload is None:
        raise _invalid_state()
    values = {key: payload.get(key) for key in ("state", "nonce", "verifier")}
    if not all(isinstance(value, str) and value for value in values.values()):
        raise _invalid_state()
    if not hmac.compare_digest(values["state"], state):
        raise _invalid_state()
    return values  # type: ignore[return-value]


class GoogleTokenClient:
    """Redeems the one-time authorization code at Google's token endpoint."""

    async def exchange_code(
        self,
        *,
        code: str,
        code_verifier: str,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
    ) -> dict:
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.post(
                    GOOGLE_TOKEN_ENDPOINT,
                    data={
                        "code": code,
                        "client_id": client_id,
                        "client_secret": client_secret,
                        "redirect_uri": redirect_uri,
                        "grant_type": "authorization_code",
                        "code_verifier": code_verifier,
                    },
                    headers={"Accept": "application/json"},
                )
        except httpx.HTTPError as error:
            logger.warning("Google token endpoint unreachable: %s", type(error).__name__)
            raise GoogleSignInError(
                "google_unavailable", "Google could not be reached. Please try again later.", 502
            ) from None

        if response.status_code != 200:
            # Log only Google's short error code, never the response body or the code.
            try:
                google_error = response.json().get("error", "unknown")
            except ValueError:
                google_error = "unreadable response"
            logger.warning(
                "Google token exchange rejected: status=%s error=%s",
                response.status_code, google_error,
            )
            raise _google_failed()
        try:
            return response.json()
        except ValueError:
            raise _google_failed() from None


def _decode_jwt_claims(token: str) -> dict:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("not a JWT")
    padded = parts[1] + "=" * (-len(parts[1]) % 4)
    claims = json.loads(base64.urlsafe_b64decode(padded))
    if not isinstance(claims, dict):
        raise ValueError("claims are not an object")
    return claims


def validate_id_token(id_token: str, *, client_id: str, nonce: str) -> GoogleIdentity:
    """Validate the claims of an ID token received directly from Google's token endpoint.

    The ID token is never accepted from the browser: this backend obtains it from Google
    over HTTPS in exchange for the one-time code, the client secret and the PKCE
    verifier. OpenID Connect Core 1.0 (section 3.1.3.7) allows TLS validation of the token
    endpoint to stand in for checking the token signature in exactly this case. The claims
    are still checked: issuer, audience, expiry, nonce, subject and verified email.
    """
    try:
        claims = _decode_jwt_claims(id_token)
    except (ValueError, TypeError, UnicodeError):
        raise _google_failed() from None

    now = int(time.time())
    audience = claims.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    expires_at = claims.get("exp")
    token_nonce = claims.get("nonce")
    subject = claims.get("sub")

    valid = (
        claims.get("iss") in GOOGLE_ISSUERS
        and client_id in audiences
        and (len(audiences) == 1 or claims.get("azp") == client_id)
        and isinstance(expires_at, int)
        and expires_at > now - CLOCK_SKEW_SECONDS
        and isinstance(token_nonce, str)
        and hmac.compare_digest(token_nonce, nonce)
        and isinstance(subject, str)
        and 0 < len(subject) <= MAX_SUBJECT_LENGTH
    )
    if not valid:
        logger.warning("Rejected a Google ID token with invalid claims")
        raise _google_failed()

    email = claims.get("email")
    email_verified = claims.get("email_verified") in (True, "true")
    if not isinstance(email, str) or "@" not in email or not email_verified:
        raise GoogleSignInError(
            "email_unavailable",
            "Your Google account must have a verified email address to sign in.",
            403,
        )

    name = claims.get("name")
    return GoogleIdentity(
        subject=subject,
        email=email.strip().lower()[:320],
        name=name.strip()[:255] if isinstance(name, str) and name.strip() else None,
    )


def _inactive() -> GoogleSignInError:
    return GoogleSignInError(
        "account_inactive",
        "Your account has been deactivated. Please contact the administrator.",
        403,
    )


def _conflict() -> GoogleSignInError:
    return GoogleSignInError(
        "account_conflict",
        "This email address is already linked to a different Google account. "
        "Please contact the administrator.",
        409,
    )


def _username_base(email: str) -> str:
    local_part = email.split("@", 1)[0].lower()
    base = re.sub(r"[^a-z0-9._-]+", "-", local_part).strip("._-")[:50]
    return base or "user"


async def _available_username(
    users: UserRepository, documents: DocumentMetadataRepository, base: str
) -> str:
    """Pick an unused username. Names that uploaded files (kept with project data after the
    account was deleted) are skipped, so a new user never appears as someone else's uploader."""
    candidates = [base] + [f"{base}-{n}" for n in range(2, 51)]
    for candidate in candidates:
        if (
            USERNAME_PATTERN.fullmatch(candidate)
            and await users.get_by_username(candidate) is None
            and not await documents.has_documents(candidate)
        ):
            return candidate
    return f"{base[:40]}-{secrets.token_hex(4)}"


async def resolve_google_user(
    users: UserRepository, documents: DocumentMetadataRepository, identity: GoogleIdentity
) -> User:
    """Find or create the local account for a verified Google identity.

    Matching rules (never by display name):
    1. The Google account ID (sub) is already linked: that account. Its role is kept.
    2. An administrator recorded this exact email on an account that has no Google
       account linked yet: link it (Google has verified the email). Its role is kept.
    3. Otherwise: create a new account with role "pending" (no workspace access until an
       administrator assigns a role).
    """
    user = await users.get_by_google_subject(identity.subject)
    if user is not None:
        if not user.is_active:
            raise _inactive()
        # Keep profile details current. The username and role are never changed here.
        updates: dict[str, str] = {}
        if identity.name and identity.name != user.name:
            updates["name"] = identity.name
        if identity.email != user.email and await users.get_by_email(identity.email) is None:
            updates["email"] = identity.email
        return await users.update_user(user, **updates) if updates else user

    user = await users.get_by_email(identity.email)
    if user is not None:
        if user.google_subject_id is not None:
            # The email belongs to an account linked to a different Google account.
            raise _conflict()
        if not user.is_active:
            raise _inactive()
        logger.info("Linked a Google account to existing user '%s'", user.username)
        return await users.update_user(
            user,
            google_subject_id=identity.subject,
            name=identity.name if identity.name and not user.name else None,
        )

    username = await _available_username(users, documents, _username_base(identity.email))
    try:
        user = await users.create_user(
            username,
            None,
            role=PENDING,
            email=identity.email,
            name=identity.name,
            google_subject_id=identity.subject,
        )
    except IntegrityError:
        # Two sign-ins for the same new Google account at the same moment.
        await users.session.rollback()
        existing = await users.get_by_google_subject(identity.subject)
        if existing is None:
            raise _conflict() from None
        if not existing.is_active:
            raise _inactive() from None
        return existing
    logger.info("Created pending account '%s' from Google sign-in", user.username)
    return user
