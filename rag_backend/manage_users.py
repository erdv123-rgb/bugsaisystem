"""Manage login accounts and roles for the document workspace.

There is no public sign-up with a role: an administrator creates accounts or assigns
roles with this tool (or with the admin API). Roles: admin, site_engineer, contractor,
manager, pending (signed in but no workspace access yet).

Usage (from the project root, or inside the backend container):
    python -m rag_backend.manage_users create <username> --role <role> [--email <email>] [--google-only]
    python -m rag_backend.manage_users set-role <username> <role>
    python -m rag_backend.manage_users set-email <username> <email>
    python -m rag_backend.manage_users set-password <username>
    python -m rag_backend.manage_users deactivate <username>
    python -m rag_backend.manage_users activate <username>
    python -m rag_backend.manage_users unlock <username>
    python -m rag_backend.manage_users list

--email records the person's Google email on the account: their first "Continue with
Google" sign-in with that (Google-verified) email links to this account and keeps its
role. --google-only creates the account without a password.

Account changes made here are in the audit log (actor empty, source "cli"). unlock ends an
account's sign-in lockout (too many wrong passwords) before it runs out.

Passwords are typed at a hidden prompt. Add --password-stdin to read the password
from standard input instead (for scripts).
"""

import argparse
import asyncio
import getpass
import sys

from rag_backend.database.postgres import SessionLocal, engine
from rag_backend.database.repositories import UserRepository
from rag_backend.services import audit
from rag_backend.services.auth_service import (
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    hash_password,
    normalize_email as normalize_email_value,
    normalize_username,
)
from rag_backend.services.roles import ALL_ROLES

class CommandError(Exception):
    pass


def read_password(from_stdin: bool) -> str:
    if from_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("Password: ")
        if getpass.getpass("Repeat password: ") != password:
            raise CommandError("Passwords do not match.")
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise CommandError(
            f"Password must be {MIN_PASSWORD_LENGTH}-{MAX_PASSWORD_LENGTH} characters long."
        )
    return password


def normalize_email(raw: str) -> str:
    try:
        return normalize_email_value(raw)
    except ValueError:
        raise CommandError(f"'{raw}' is not a valid email address.") from None


async def ensure_email_free(users: UserRepository, email: str, username: str) -> None:
    owner = await users.get_by_email(email)
    if owner is not None and owner.username != username:
        raise CommandError(f"Email '{email}' is already used by '{owner.username}'.")


async def run(args: argparse.Namespace) -> str:
    async with SessionLocal() as session:
        users = UserRepository(session)

        if args.command == "list":
            rows = await users.list_users()
            if not rows:
                return "No users yet."
            lines = ["username\trole\tstatus\temail\tsign-in"]
            for u in rows:
                methods = [m for m, on in (("password", u.password_hash), ("google", u.google_subject_id)) if on]
                lines.append(
                    f"{u.username}\t{u.role}\t{'active' if u.is_active else 'deactivated'}\t"
                    f"{u.email or '-'}\t{'+'.join(methods) or '-'}"
                )
            return "\n".join(lines)

        try:
            username = normalize_username(args.username)
        except ValueError as error:
            raise CommandError(str(error)) from None
        user = await users.get_by_username(username)

        if args.command == "create":
            if user is not None:
                raise CommandError(f"User '{username}' already exists.")
            email = normalize_email(args.email) if args.email else None
            if email:
                await ensure_email_free(users, email, username)
            if args.google_only and not email:
                raise CommandError("--google-only needs --email so the Google account can be linked.")
            password_hash = None if args.google_only else hash_password(read_password(args.password_stdin))
            await users.create_user(username, password_hash, role=args.role, email=email)
            await audit.record(session, audit.ACCOUNT_CREATED, **_cli(username), details={"source": "cli", "role": args.role})
            return f"Created user '{username}' with role '{args.role}'."

        if user is None:
            raise CommandError(f"User '{username}' does not exist.")

        if args.command == "set-role":
            before = user.role
            await users.update_user(user, role=args.role)
            if before != args.role:
                await audit.record(session, audit.ROLE_CHANGED, **_cli(username), details={"source": "cli", "from": before, "to": args.role})
            return f"Role of '{username}' is now '{args.role}'."
        if args.command == "set-email":
            email = normalize_email(args.email)
            await ensure_email_free(users, email, username)
            await users.update_user(user, email=email)
            return f"Email of '{username}' is now '{email}'."
        if args.command == "set-password":
            password = read_password(args.password_stdin)
            await users.update_user(user, password_hash=hash_password(password))
            return f"Password updated for '{username}'. Their existing sessions are signed out."
        if args.command == "deactivate":
            await users.update_user(user, is_active=False)
            await audit.record(session, audit.ACCOUNT_DEACTIVATED, **_cli(username), details={"source": "cli"})
            return f"Deactivated '{username}'. They can no longer sign in."
        if args.command == "activate":
            await users.update_user(user, is_active=True)
            await audit.record(session, audit.ACCOUNT_ACTIVATED, **_cli(username), details={"source": "cli"})
            return f"Activated '{username}'."
        if args.command == "unlock":
            await users.clear_lock(user)
            await audit.record(session, audit.ACCOUNT_UNLOCKED, **_cli(username), details={"source": "cli"})
            return f"Unlocked '{username}'."

    raise CommandError(f"Unknown command: {args.command}")


def _cli(username: str) -> dict:
    return {"target_type": "user", "target_id": username}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage login accounts and roles.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="List all accounts.")

    create = commands.add_parser("create", help="Create an account.")
    create.add_argument("username")
    create.add_argument("--role", required=True, choices=ALL_ROLES)
    create.add_argument("--email", help="Google email to link on first Google sign-in.")
    create.add_argument("--google-only", action="store_true", help="No password; Google sign-in only.")
    create.add_argument("--password-stdin", action="store_true")

    set_role = commands.add_parser("set-role", help="Assign a role.")
    set_role.add_argument("username")
    set_role.add_argument("role", choices=ALL_ROLES)

    set_email = commands.add_parser("set-email", help="Record the Google email for an account.")
    set_email.add_argument("username")
    set_email.add_argument("email")

    for name, help_text in (
        ("set-password", "Change an account's password."),
        ("deactivate", "Block an account from signing in."),
        ("activate", "Allow a deactivated account to sign in again."),
        ("unlock", "End a sign-in lockout (too many wrong passwords) early."),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("username")
        if name == "set-password":
            command.add_argument("--password-stdin", action="store_true")
    return parser


async def main_async(args: argparse.Namespace) -> int:
    try:
        print(await run(args))
        return 0
    except CommandError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    finally:
        await engine.dispose()


def main() -> None:
    sys.exit(asyncio.run(main_async(build_parser().parse_args())))


if __name__ == "__main__":
    main()
