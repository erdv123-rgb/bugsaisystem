"""One-time: create the first admin account in a remote (e.g. Render) PostgreSQL database.

Not run by the app or on startup. Run it by hand from the project root:

    $env:RENDER_DATABASE_URL = "<the Render EXTERNAL database URL>"
    .\\.venv\\Scripts\\python.exe scripts\\create_first_admin.py

The URL is read from the RENDER_DATABASE_URL environment variable only (never saved). It is
turned into the app's driver form (postgresql+asyncpg://) with SSL required, as Render's
external connections need. The username, optional email and the password are asked for at a
prompt; the password is typed hidden (getpass) and never stored, only its hash.

It reuses the app's own account code (rag_backend.manage_users "create"): the same username and
email checks, the same password rules and scrypt hashing used at sign-in, and the same audit
log entry. The tables must already exist (the backend's start runs the migrations).
"""

import asyncio
import os
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def asyncpg_url(raw: str) -> str:
    """postgres:// or postgresql:// -> postgresql+asyncpg://, with ssl=require (libpq's sslmode removed)."""
    parts = urlsplit(raw.strip())
    if parts.scheme not in ("postgres", "postgresql", "postgresql+asyncpg"):
        raise SystemExit("RENDER_DATABASE_URL must start with postgres:// or postgresql://")
    query = [(key, value) for key, value in parse_qsl(parts.query) if key not in ("sslmode", "ssl")]
    query.append(("ssl", "require"))
    return urlunsplit(("postgresql+asyncpg", parts.netloc, parts.path, urlencode(query), ""))


def main() -> int:
    raw = os.environ.get("RENDER_DATABASE_URL", "")
    if not raw:
        print('Set it first:  $env:RENDER_DATABASE_URL = "<Render external database URL>"', file=sys.stderr)
        return 2

    # The app's settings are read on import: point them at the remote database. This script
    # uses no API, vector store or Gemini, so placeholders are enough for those required settings
    # when no .env is present (real environment values and .env still win where set).
    os.environ["DATABASE_URL"] = asyncpg_url(raw)
    for name in ("QDRANT_URL", "GOOGLE_API_KEY", "COHERE_API_KEY"):
        os.environ.setdefault(name, "unused-by-this-script")
    os.chdir(PROJECT_ROOT)
    sys.path.insert(0, str(PROJECT_ROOT))

    from rag_backend import manage_users  # noqa: E402  (after the environment is set)

    host = urlsplit(raw).hostname or "?"
    print(f"Database host: {host}")
    username = input("Admin username: ").strip()
    email = input("Email for Google sign-in (optional, Enter to skip): ").strip() or None
    args = manage_users.build_parser().parse_args(
        ["create", username, "--role", "admin", *(["--email", email] if email else [])]
    )
    # Asks for the password twice (hidden), checks it, hashes it and creates the account.
    return asyncio.run(manage_users.main_async(args))


if __name__ == "__main__":
    sys.exit(main())
