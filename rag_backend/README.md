# Construction Project Monitoring System

An internal web system for monitoring construction projects in the Philippines. Each project
has its PERT-CPM schedule (the contractor's file, verified by the manager), Daily Construction
Logbooks read from scanned sheets, actual progress against the plan (planned vs. actual %,
slippage, S-curve, status), weather at the site, letters and notifications, and AI
memoranda (the Daily Memo of nine types, the Catch-up Plan) grounded only in the project's own data. Every rule is enforced by the backend.

## Roles

| Role | What they do |
|------|--------------|
| **Manager** | Opens every project. Creates projects with the PERT-CPM file (its schedule is read from an Excel/CSV file at upload, otherwise imported on Schedule setup), uploads and reviews PERT-CPM revisions, sets the site location, is the **only role that manages project members**, deletes projects, sends the memoranda to contractors (the only letters), gets the Alerts for every project. |
| **Site engineer** | Works on the projects they are a member of: uploads, reviews and verifies Daily Logbooks, approves, changes or rejects the AI's matches of logbook lines to activities (actual progress), reviews PERT-CPM revisions, sees the members. |
| **Contractor** | **View only**, on the projects they are a member of: project information, PERT-CPM baseline and revisions, schedule, progress, weather and map, members; receives Notifications (letters, progress status changes, confirmed plan changes). No logbooks. |
| **Admin** | **Accounts and security only**: approves accounts, assigns roles, activates, deactivates and deletes accounts, sees the system overview. Sees **no project data** and has no project pages. |
| Pending | Signed in with Google, waiting for an administrator to assign a role. No access. |

Details: "Roles" below and `rag_backend/services/roles.py`.

## Architecture

```text
Browser ──► Next.js 16 (pages + server-side API routes) ──► FastAPI backend
                                                              ├── PostgreSQL  (users, projects, schedules, logbooks, progress, letters, ...)
                                                              ├── Files       (original PERT-CPM files, logbook scans, SWA files; stored_files table)
                                                              ├── Qdrant      (the project records index, Stage 3)
                                                              └── External APIs: Gemini (logbook reading, line matching, memoranda, embeddings),
                                                                  Cohere (rerank), Open-Meteo, Nominatim
```

- **PERT-CPM:** the original file is stored unchanged. When the manager uploads it (.xlsx/.csv),
  the schedule is read from its item table and saved at once; a file it cannot be read from
  (a PDF or image, no item table) is still stored, and the manager imports the schedule on
  Schedule setup (a read-only preview, then save). Planned dates come from its predecessors
  (CPM), its Start/Finish columns or its Excel bar chart. PDFs are shown with their pages side by side.
- **Daily Logbook:** the site engineer uploads a scan; Gemini reads it into the official
  form's fields; the site engineer reviews and verifies it. On verify, Gemini matches its
  activity lines to PERT-CPM activities; the site engineer approves, changes or rejects each match.
- **Progress:** planned % from the stored planned dates, weighted by amount (or duration); actual %
  only from the SWA the Manager encodes and uploads (the system does not compute it); the
  verified logbooks' approved lines are site records (work days) that earn no progress. Shown in
  the official PERT-CPM layout and an S-curve; status changes after an SWA notify the contractors.

### Frontend (`src/`)

| Path | Who | Content |
|------|-----|---------|
| `/` | everyone | Sign in (email/username + password), Continue with Google, Create your password |
| `/dashboard` | signed in | Redirects to the dashboard of the user's role |
| `/dashboard/manager` | manager | Every project with its progress, Alerts for every project |
| `/dashboard/site-engineer` | site engineer | Their projects with progress, Alerts for their projects |
| `/dashboard/contractor` | contractor | Their projects with progress, Alerts for their projects, Notifications |
| `/dashboard/admin` | admin | System overview, user and role management (incl. deleting accounts) |
| `/dashboard/pending` | pending | "Account pending approval" |
| `/dashboard/projects/assign` | manager, site engineer | Projects and their members (managers create projects and manage members; site engineers view) |
| `/dashboard/projects/[id]` | manager, members | Project page: PERT-CPM viewer, revisions, the Progress section (figures, activities planned vs. actual in the PERT-CPM layout, S-curve), weather and map, memoranda (manager only: Daily Memo, Catch-up Plan, the sent letters) |
| `/dashboard/projects/[id]/schedule` | manager | Schedule setup: import the schedule from a PERT-CPM Excel/CSV file, offered while none could be read from the baseline |
| `/dashboard/projects/[id]/logbooks[/id]` | manager, member site engineers | Daily Logbooks: upload, review, verify, approve the AI's matches to the PERT-CPM |
| `/dashboard/forms[/…]` | signed in | The official forms (PERT-CPM, SWA, weekly and monthly reports, Daily Logbook) |

- Pages are server components that load their data from the backend; `app/api/*` route
  handlers forward the browser's calls to the backend (`BACKEND_API_URL`) with the API key
  and the user's session token, server-side only.
- `lib/*.ts` hold the page rules and parsers (unit-tested in `tests/frontend`); the backend
  checks every permission again.

### Backend (`rag_backend/`)

FastAPI app with Alembic migrations (`migrations/`, head `0025_security_monitoring`) for PostgreSQL.

## Folder structure

```text
.
├── docker-compose.yml        PostgreSQL, Qdrant and the backend
├── Dockerfile                Backend image (Python 3.12, runs as a non-root user)
├── .env.example              All settings with safe placeholder values
├── requirements.txt          Backend production dependencies (incl. openpyxl for the schedule import)
├── requirements-dev.txt      Test dependencies
├── pytest.ini
├── migrations/               Alembic migrations 0001-0025 (there is no 0024; 0025 follows 0023)
├── rag_backend/
│   ├── main.py               App setup, startup security checks, error handlers, /health
│   ├── manage_users.py       Command-line tool to manage accounts and roles
│   ├── reindex_projects.py   Rebuilds the project knowledge index from the database
│   ├── retrieval_report.py   Prints what the project retriever returns for the memoranda
│   ├── api/
│   │   ├── routes.py         /api/v1 endpoints
│   │   └── schemas.py        Request and response models
│   ├── config/settings.py    Settings from environment variables / .env
│   ├── database/
│   │   ├── models.py         Users, projects, members, documents, activities, revisions, alerts,
│   │   │                     letters, notifications, logbooks, line matches and links,
│   │   │                     schedule periods, progress status
│   │   ├── postgres.py       Async engine and sessions
│   │   └── repositories.py
│   ├── middleware/           X-API-Key check; signed-in user and role checks
│   └── services/
│       ├── roles.py                  Roles and every permission constant
│       ├── auth_service.py, google_oauth_service.py   Passwords, sessions, Google sign-in
│       ├── document_storage.py, file_validation.py    Original files and upload checks
│       ├── schedule_import.py, schedule_build.py, pert_cpm.py   PERT-CPM import and CPM
│       ├── logbook_extraction.py     Reading Daily Logbook scans (Gemini)
│       ├── logbook_matching.py       Matching verified logbook lines to PERT-CPM activities (Gemini)
│       ├── progress.py, local_time.py               Planned (PERT-CPM) vs. actual (uploaded SWA) progress, Manila dates
│       ├── progress_sheet.py         The progress in the official PERT-CPM layout
│       ├── weather_service.py, weather_advisory.py, geocoding_service.py
│       ├── dss_documents.py      Daily Memo and Catch-up Plan: facts, the AI call, the silent check, the letter
│       ├── daily_memos.py        The Daily Memo types read from the verified logbook (and notes)
│       ├── weekly_reports.py     Weekly Accomplishment Report, built by code (no AI)
│       ├── monthly_reports.py    Monthly Progress Report and its SWA, built by code (no AI)
│       ├── boq.py                The BOQ items and Project Cost for the reports (temporary: PERT-CPM items)
│       ├── project_context.py    Missing project data listed by the weather notes
│       ├── project_records.py, project_index.py, project_retriever.py   Project knowledge index
│       │                             and its LangChain retriever (Stage 3)
│       └── embedding_service.py, vector_store_service.py, rerank_service.py,
│           llm_service.py, errors.py   Gemini embeddings and chat, Qdrant connection, Cohere rerank
├── src/
│   ├── app/                  Pages and /api route handlers
│   ├── components/           Page components (project page cards, viewers, consoles, forms)
│   ├── lib/                  Page rules, parsers and the server-side backend proxy
│   └── styles/
└── tests/                    Backend tests (pytest) and frontend tests (tests/frontend)
```

## Authentication and authorization

There are three layers:

1. **User sign-in (always on).** Every document endpoint requires a signed-in user.
   New users register with **Continue with Google** and then create a password for
   this system. After that they sign in with their **email (or username) and that
   password**; Google sign-in stays available as an option. Both methods end in the
   same application session:
   - On sign-in the backend issues a session token signed with `AUTH_SECRET_KEY`
     (HMAC-SHA256) that expires after `SESSION_TTL_HOURS`. The Next.js server keeps it in
     an **httpOnly, SameSite=Strict cookie**, so page scripts cannot read it.
   - The backend takes the user's identity **only** from that verified token. Requests
     that try to send a `user_id` or `role` are rejected (JSON bodies) or ignored (upload form).
   - Passwords are stored as salted **scrypt** hashes. The Google password is never
     requested or stored. An account without a password cannot get a session.
   - Changing a user's password or deactivating the account ends their existing sessions.
2. **Roles (database, enforced by the backend).** See "Roles" below.
3. **API key between Next.js and the backend.** The Next.js server sends `API_KEY` as the
   `X-API-Key` header. The key is read server-side only and is never sent to the browser.
   Do not create a `NEXT_PUBLIC_` copy of it.

Uploaded documents are stored under the signed-in username in PostgreSQL and Qdrant.
Searches are filtered by that username, and asking about another user's `file_id`
returns "Document not found." This is the same for password and Google sign-in.

With `APP_ENV=development`, `API_KEY` and `AUTH_SECRET_KEY` may be empty (a warning is
logged, and sessions then end on every backend restart). With any other `APP_ENV`, the
backend **refuses to start** unless both are real secrets of at least 16 characters.

### Roles

| Role | Dashboard | Projects |
|------|-----------|----------|
| `admin` | `/dashboard/admin` | **None: accounts and security only.** No project is created, opened or listed, no project data (files, schedules, logbooks, progress, weather, memoranda), no member management, and an admin cannot be a project member. Admin API: users, roles, activate/deactivate, delete, system overview. The Projects navigation is hidden. |
| `manager` | `/dashboard/manager` | Opens every project. Creates projects **with the PERT-CPM file** (or uploads the baseline later, once), uploads PERT-CPM revisions and reviews them (also their own), gets the schedule (PERT-CPM activities) read from the baseline's Excel/CSV item table at upload (or imports it on Schedule setup when it could not be read), is the **only role that sets the project location**, the **only role that manages members**, deletes projects, sends the memoranda to contractors (the only letters), gets the Alerts. Verifies the contractor's schedule outside the system before uploading it. |
| `site_engineer` | `/dashboard/site-engineer` | Projects they are a member of: uploads, reviews and verifies daily logbooks, approves, changes or rejects the AI's matches of logbook lines to activities (actual progress), reviews PERT-CPM revisions, sees the members (never changes them). |
| `contractor` | `/dashboard/contractor` | **View only**, projects they are a member of: project information, PERT-CPM baseline and revisions, progress (planned/actual %, slippage, S-curve, the PERT-CPM progress sheet without the logbook lines), weather and map, members. Receives Notifications: manager letters, progress status changes and confirmed plan changes. Sees **no daily logbooks or scans**. Uploads, creates, edits, links, sets and deletes nothing. |
| `pending` | `/dashboard/pending` | None |

Each user can open only the dashboard of their own role. The personal document Q&A was removed
in NEW-11 (migration `0023` deletes its documents and drops the "documents" Qdrant collection).

Every rule is enforced on the backend with the constants in `rag_backend/services/roles.py`
(hiding a button is never relied on): `WORKSPACE_ROLES = (SITE_ENGINEER, CONTRACTOR, MANAGER)`
(every project, schedule, progress and weather endpoint); `PROJECT_ADMIN_ROLES`,
`PROJECT_MEMBER_MANAGER_ROLES`, `PROJECT_DOCUMENT_UPLOADERS[PERT_CPM]`, `REVISION_UPLOADER_ROLES`,
`PROJECT_ACTIVITY_EDITOR_ROLES`, `PROJECT_LOCATION_EDITOR_ROLES`, `PROJECT_DELETER_ROLES` and
`DSS_EDITOR_ROLES` are `(MANAGER,)`; `PLAN_REVIEWER_ROLES`, `LOGBOOK_VIEWER_ROLES`,
`WEATHER_ADVISORY_ROLES` and `DSS_VIEWER_ROLES` are `(MANAGER, SITE_ENGINEER)`.
A role that is not allowed gets **403** (the admin on every project endpoint, contractors on
every write endpoint, site engineers on adding or removing members); a project the user may not
open gets **404**, the same answer as a project that does not exist. Managers open every
project; site engineers and contractors need membership. Data contractors uploaded before this
role design (baselines, revisions, activities) stays as it is.
Tests: `python -m pytest tests/test_contractor_view_only.py` (a contractor member opens the
project, schedule, revisions, progress, weather and notifications; every write endpoint returns
403; no logbook, scan or link; a non-member contractor gets 404) and `npm test`
(`tests/frontend/contractor-view.test.mjs`, `pert-cpm-upload.test.mjs`).

- Roles are stored in `users.role` (a database check constraint allows only these values).
- **Google never decides a role.** A first-time Google user is created as `pending`.
  Only an administrator can assign a role (admin API or `manage_users set-role`).
- The role is read from the database on **every request** (it is not stored in the
  session token), so a role change applies immediately.
- The backend enforces roles with FastAPI dependencies in `rag_backend/middleware/auth.py`:
  `require_authenticated_user`, `require_workspace_user`, `require_admin`,
  `require_role("manager")` / `require_roles("admin", "manager")`. Hiding buttons in the
  page is never relied on.
- Which roles may open the workspace (their projects, schedule, progress, weather) is defined
  in one place: `WORKSPACE_ROLES` in `rag_backend/services/roles.py` (manager, site engineer,
  contractor; not the admin).
- Project files (documents with a `document_type`: the PERT-CPM baseline and revisions, Daily
  Logbook scans) are managed on the project pages only; they are removed only by deleting the
  project (an unverified logbook's scan with that logbook).
- The manager homepage lists every project (`GET /projects`); site engineers and contractors
  see the projects they are members of.
- An administrator cannot remove their own admin role or deactivate their own account.

### Sign in with Google

Google is used **only to verify identity** (OpenID Connect, scopes `openid email profile`).
No Gmail or other Google API access is requested, and no Google access token is stored.

Flow:

1. "Continue with Google" opens `/api/auth/google/start` (Next.js). The backend builds
   Google's authorization URL with a random `state`, `nonce` and PKCE code challenge.
   These are kept in a signed, 10-minute, httpOnly cookie (`rag_oauth`).
2. Google sends the browser back to `GOOGLE_REDIRECT_URI`
   (`/api/auth/google/callback`) with a one-time code.
3. The backend checks the signature and expiry of the cookie and that `state` matches
   (CSRF protection), then redeems the code at Google's token endpoint with
   `GOOGLE_CLIENT_SECRET` and the PKCE verifier (server to server).
4. The backend validates the ID token's issuer, audience (`GOOGLE_CLIENT_ID`), expiry,
   nonce and verified email. The token comes directly from Google over HTTPS and is
   never accepted from the browser.
5. The backend finds or creates the local account (below) and loads its role from the
   database.
6. **If the account has no password yet** (first Google sign-in, or an account created
   with `--google-only`), no session is issued. The backend returns a signed, single-use
   setup token (15 minutes, httpOnly `rag_setup` cookie) and the page shows **Create your
   password**. `POST /auth/password-setup` checks the token, the linked Google account and
   that no password exists yet, stores the scrypt hash and then issues the normal session.
   The role is not changed.
7. If the account already has a password, the normal session is issued straight away.
   The page then opens the workspace, or "Account pending approval" for `pending` users.

Account matching (never by display name):

1. The Google account ID (`sub`) is already linked: sign in as that account and keep its role.
2. Otherwise, if an administrator recorded the same email on an account
   (`manage_users create ... --email` or `set-email`) and that account has no Google
   account linked yet: link it (Google has verified the email) and keep its role.
3. Otherwise create a new account with role `pending`. The username is derived from
   the email (for example `juan` for `juan@gmail.com`, or `juan-2` if taken) and never
   changes. Names that already own documents are skipped.

If the email is already linked to a *different* Google account, sign-in is refused.
Repeated sign-ins with the same Google account always resolve to the same user.

Signing out removes the application session only (and cancels an unfinished password
setup). It does not sign the user out of their Google account.

An existing account created with `--google-only` (for example the first administrator)
sets its password the same way: **Continue with Google** once, then **Create your
password**. Its role is kept. An administrator can also set a password directly with
`manage_users set-password <username>`.

### Managing accounts and roles

```bash
# Backend running in Docker (or run "python -m rag_backend.manage_users ..." from the
# project root with the Python 3.12 virtual environment active):

# Password account
docker compose exec backend python -m rag_backend.manage_users create maria --role admin
# Google-only account for a known person: their first Google sign-in links to it
docker compose exec backend python -m rag_backend.manage_users create juan --role site_engineer --email juan@gmail.com --google-only
# Assign a role (for example to a "pending" user created by Google sign-in)
docker compose exec backend python -m rag_backend.manage_users set-role pedro contractor
docker compose exec backend python -m rag_backend.manage_users set-email ana ana@gmail.com
docker compose exec backend python -m rag_backend.manage_users set-password maria
docker compose exec backend python -m rag_backend.manage_users deactivate pedro
docker compose exec backend python -m rag_backend.manage_users activate pedro
docker compose exec backend python -m rag_backend.manage_users unlock pedro
docker compose exec backend python -m rag_backend.manage_users list
```

Administrators can also do this on the admin dashboard (`/dashboard/admin`), which uses
the admin API: `GET /api/admin/users` and `PATCH /api/admin/users/<username>` with
`{"role": "manager"}` or `{"is_active": false}`.

### Security monitoring (Stage 7)

- **Audit log** (`audit_log`): who, when, IP, action and target for sign-ins (success and
  failure), sign-outs, account changes (created, deleted, activated, deactivated, role),
  project created/deleted, members changed, PERT-CPM uploaded/re-imported, logbook verified,
  line matches approved/changed/rejected, memoranda sent/deleted, weekly/monthly reports
  generated/deleted, contract values changed and sessions ended by an admin. Entries older
  than `AUDIT_RETENTION_DAYS` are deleted at backend start and daily.
- **Sessions** (`user_sessions`): every token carries its session id; signing out or
  "Log out" by an admin ends it at once. Tokens from before migration 0025 are refused
  (everyone signs in once more).
- **Lockout**: `LOCKOUT_MAX_ATTEMPTS` wrong passwords in a row lock the account for
  `LOCKOUT_SECONDS` (423, "Account temporarily locked, try again in N seconds."). Google
  sign-in respects the lock. The admin can unlock early (Security panel or `manage_users unlock`).
- **Rate limits** (in memory, per backend process): `LOGIN_RATE_LIMIT_PER_MINUTE` sign-in
  attempts per client IP and `API_RATE_LIMIT_PER_MINUTE` requests per user (429 with
  `Retry-After`).
- **Client IP**: the Next.js server sends it as `X-Client-IP` (right-most `X-Forwarded-For`
  entry); the backend reads it only on requests with a valid `X-API-Key`. Put a reverse proxy
  that overwrites `X-Forwarded-For` in front of Next.js in production, or a client can choose
  the IP that is recorded (and so avoid the per-IP sign-in limit; the lockout and the
  per-user limit still apply).
- **Security panel** (admin dashboard): failed sign-ins (per account and per IP), locked
  accounts with Unlock, active sessions with Log out, and the audit log with filters (user,
  action, dates) and paging. No project data.

Usernames are 1-64 characters (lowercase letters, digits, `.`, `-`, `_`) and are
case-insensitive at sign-in. Passwords must be at least 10 characters. Accounts that
existed before roles were added start as `pending` until a role is assigned.

## Requirements

- **Python 3.12** for the backend (the Docker image uses `python:3.12-slim`, and
  `.python-version` pins 3.12). The pinned dependencies are not supported on 3.13+.
- **Node.js 22.18 or newer** for the frontend.
- Docker Desktop (or Docker Engine with Compose).
- API keys for Google Gemini and Cohere.

## Local deployment

1. Create the settings file and fill in real values:

   ```bash
   cp .env.example .env
   ```

   Generate `API_KEY`, `AUTH_SECRET_KEY` and `POSTGRES_PASSWORD` with
   `python -c "import secrets; print(secrets.token_urlsafe(32))"` (use letters and
   digits only for the PostgreSQL password).

2. Start PostgreSQL, Qdrant and the backend:

   ```bash
   docker compose up --build -d
   ```

   The backend applies the Alembic migrations before it starts.

3. Create the first administrator (password sign-in, or `--email you@gmail.com --google-only`
   to sign in with Google):

   ```bash
   docker compose exec backend python -m rag_backend.manage_users create admin --role admin
   ```

   Optional: to enable Google sign-in, fill in the `GOOGLE_*` settings (see
   "Google Cloud configuration") and restart the backend and the frontend.

4. Start the frontend:

   ```bash
   npm install
   npm run dev          # or: npm run build && npm run start
   ```

   Open http://localhost:3000 and sign in. Other computers on the internal network can
   use `http://<this-computer's-IP>:3000`.

### Ports

All ports published by Docker Compose are bound to `127.0.0.1`, so other machines on the
network cannot reach PostgreSQL, Qdrant or the backend directly.

| Port | Service | Why it is published |
|------|---------|---------------------|
| 8000 | Backend | The Next.js server (running outside Docker) calls it |
| `POSTGRES_HOST_PORT` (default 5432) | PostgreSQL | Only for running the backend, migrations or `manage_users` outside Docker |
| 6333 | Qdrant | Only for running the backend outside Docker |

If another PostgreSQL already uses port 5432 on your computer, set `POSTGRES_HOST_PORT`
(for example `5433`) and use the same port in `DATABASE_URL`.

### Changing the PostgreSQL password of an existing database

`POSTGRES_USER` and `POSTGRES_PASSWORD` are only applied when the database volume is first
created. To change the password of an existing database, update `.env`, then run:

```bash
docker compose exec postgres psql -U <POSTGRES_USER> -d <POSTGRES_DB> -c "ALTER USER <POSTGRES_USER> PASSWORD '<new password>';"
docker compose up -d backend
```

## Environment variables

See `.env.example` for every setting with a description. The main ones are listed below.

| Variable | Purpose |
|----------|---------|
| `GOOGLE_API_KEY`, `COHERE_API_KEY` | External API keys |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `POSTGRES_HOST_PORT` | Docker PostgreSQL |
| `DATABASE_URL` | Database URL when the backend runs outside Docker |
| `QDRANT_URL`, `QDRANT_API_KEY` | Vector database |
| `QDRANT_PROJECT_COLLECTION` | The project knowledge index (default `project_records`, the only collection) |
| `PROJECT_INDEX_BATCH_PAUSE_SECONDS` | Pause between batches of 100 embedded project records (default 60, for the Gemini free tier's 100 per minute; 0 without such a limit) |
| `GEMINI_MATCHING_THINKING_BUDGET` | Thinking tokens for the logbook line matching only (default 0) |
| `GEMINI_DSS_MODEL` | The model writing the memoranda (Daily Memorandum, Catch-up Plan); empty: `GEMINI_CHAT_MODEL`. The free tier's daily limit counts per model, so another model has its own requests |
| `GEMINI_DSS_THINKING_BUDGET` | Thinking tokens for the memoranda call only; empty: the model's default (0: no thinking, faster; -1: the model decides) |
| `GEMINI_EMBEDDING_MODEL`, `GEMINI_CHAT_MODEL` | Gemini models |
| `APP_ENV` | `development`, or anything else to enforce secrets |
| `API_KEY` | Shared secret between the Next.js server and the backend |
| `AUTH_SECRET_KEY`, `SESSION_TTL_HOURS` | Session signing key and lifetime |
| `LOCKOUT_MAX_ATTEMPTS`, `LOCKOUT_SECONDS` | Account lockout (default 5 wrong passwords, 30 s) |
| `LOGIN_RATE_LIMIT_PER_MINUTE`, `API_RATE_LIMIT_PER_MINUTE` | Sign-in attempts per IP and API requests per user per minute (default 10, 300) |
| `AUDIT_RETENTION_DAYS` | Audit log retention (default 365) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` | Sign in with Google (optional; all three or none) |
| `CORS_ORIGINS` | Empty by default (see Security considerations) |
| `MAX_UPLOAD_SIZE_MB`, `ALLOWED_FILE_TYPES` | Upload limits |
| `BACKEND_API_URL` | Backend address used by the Next.js server |

## Supported file types

`pdf, docx, doc, txt, pptx, xlsx, csv, jpg, jpeg, png` (configurable with
`ALLOWED_FILE_TYPES`), up to `MAX_UPLOAD_SIZE_MB` (default 50 MB).

Each upload is checked on the backend:

- The extension must be allowed. Executable and script types such as `exe`, `bat`,
  `sh`, `js` and `html` are always blocked.
- The content must match the extension (PDF header, Office ZIP structure, image
  signatures, no binary data in `txt`/`csv`).
- Empty files and files over the size limit are rejected.
- File names are sanitized: folders such as `../` are removed, along with control and
  unsafe characters, and the name may be at most 255 characters.

Every upload is first validated from a randomly named temporary file (`file_validation.py`).
Project files (the PERT-CPM baseline and revisions, Daily Logbook scans, SWA Excel files) are
then stored unchanged by `services/document_storage.py` in the `stored_files` table (migration
0030), named by keys the backend builds (`<document type>/<file id>.<extension>`), never by the
uploaded name. They are in the database so they survive restarts and redeploys of a host without
a lasting disk (Render free empties its disk on every restart). Before 0030 they were written to
`DOCUMENT_STORAGE_DIR` (in Docker the `document_files` volume, `/app/storage/documents`); a file
still there and not yet in the table is read from there and copied into the table the first time
it is opened, so nothing has to be copied by hand. The files are served only through the project
endpoints, to the roles allowed to open them, and are removed only with their project (or an
unverified logbook's scan with that logbook).

## API endpoints (backend, all under `/api/v1`, all require `X-API-Key` when set)

| Method and path | Auth | Purpose |
|-----------------|------|---------|
| `POST /auth/login` | none | `{ "username": "<email or username>", "password" }` returns a session token |
| `GET /auth/providers` | none | Which sign-in methods are enabled |
| `POST /auth/google/start` | none | Google authorization URL + signed transaction |
| `POST /auth/google/callback` | none | `{ "code", "state", "transaction" }` returns a session token, or `setup_required` + a setup token |
| `POST /auth/password-setup/info` | setup token | Username and email of the account being set up |
| `POST /auth/password-setup` | setup token | `{ "setup_token", "password", "password_confirmation" }` creates the first password, returns a session token |
| `GET /auth/me` | any signed-in user | Username, role and name |
| `GET /auth/profile` | any signed-in user | Own profile: username, name, email, role, `has_password`, `google_linked`, `created_at`, `last_login_at` (latest sign-in other than this session, from the audit log) |
| `PATCH /auth/profile` | any signed-in user | `{ "name" }` changes only the display name (1-100 characters, spaces collapsed); audit `profile_updated` |
| `POST /auth/change-password` | any signed-in user | `{ "current_password", "new_password", "new_password_confirmation" }` (10-256 characters, must differ). A wrong current password is a failed sign-in (counts toward the lockout, 400). Ends every session of the user and returns a new session token for this browser; audit `password_changed` |
| `GET /dashboards/{admin,site-engineer,manager,contractor,pending}` | that role only | Dashboard data (the admin also gets the system overview) |
| `POST /projects` | manager | Create a project (with optional `latitude`/`longitude`); the creating manager becomes its first member |
| `POST`, `DELETE /projects/{id}/members…`, `GET /projects/{id}/assignable-users` | manager | Add or remove a member (never an admin or a pending user); `GET /projects/{id}/members` for everyone who can open the project |
| `POST /projects/pert-cpm` | manager | Multipart project details + `file`: the project and its PERT-CPM baseline in one commit, with the creating manager as its first member |
| `POST /projects/{id}/documents` | manager | Multipart `document_type=pert_cpm` + `file`: the baseline of a project created without one (409 when it already has one) |
| `POST /projects/{id}/pert-cpm/revisions` | manager | Multipart `file` + optional `change_summary`: a revision awaiting review |
| `POST /projects/{id}/pert-cpm/revisions/{revision_id}/review` | manager, member site engineer | `{ "decision", "note" }`, once; "confirmed_significant" alerts the managers and notifies the contractors |
| `POST /projects/{id}/activities/import` | manager | Preview of the schedule read from the baseline (or an optional multipart `file`), .xlsx or .csv only, exactly as Save would store it: codes (repeats get `-1`, `-2`…), predecessors, planned dates (CPM from a Predecessor column, else Start/Finish columns, else the Excel bar chart), how they were found (`basis`), renamed codes, ambiguous predecessors, skipped rows, warnings and the `import_hash` (SHA-256 of the file). Refused with what to fix (missing or partial No. of Days, unknown predecessors, no dates). Saves nothing; the stored file is not changed |
| `PUT /projects/{id}/activities` | manager | Multipart `import_hash` (+ the chosen `file` again, or nothing for the baseline): reads the same file again and replaces the whole activity list with its schedule (409 when the file is not the previewed one). Typed activity lists are refused (422): activities come only from an imported file |
| `PATCH /projects/{id}/location`, `GET /projects/{id}/geocode` | manager | Set the map location / search an address for it |
| `GET /projects/{id}/memoranda`, `GET /projects/{id}/memoranda/{document_id}` | manager | The project's Daily Memos and Catch-up Plans (drafts and sent) as letters only: `memo_type`, `notes`, the header, the clean text (`body`), header and text as sent or previewed (`letter`) and, once sent, `read_at` (no facts or fact IDs); polled while `status` is `generating` |
| `POST /projects/{id}/memoranda` | manager | `{ "kind": "daily_memorandum" \| "catch_up_plan", "memo_type", "memo_date", "notes", "recipient_id" }`: 202 at once with `status` "generating"; generated in the background (one Gemini call), then `draft` or `failed` with a plain-language `error`. 422 for a missing type, a date without a verified logbook, missing notes (materials, quality), no concerns and no notes (safety, incident), an empty logbook section (manpower, equipment, weather), or a Catch-up Plan when nothing is behind |
| `PATCH /projects/{id}/memoranda/{document_id}` | manager | Edit a draft's `subject`, `body` (the text without the header) or `recipient_id` |
| `POST /projects/{id}/memoranda/{document_id}/regenerate` | manager | Try again for a letter that could not be created: the same type, date, notes and recipient (409 for a draft, while one is running, or once sent) |
| `DELETE /projects/{id}/memoranda/{document_id}` | manager | Delete a draft, failed or sent document; a sent one goes with its letter and the contractor's notification, in one commit (409 while generating) |
| `POST /projects/{id}/memoranda/{document_id}/send` | manager | `{ "recipient_id" }` (optional when chosen before): sends header and text, **without the fact IDs**, to an active contractor member as a project letter (the only way letters are sent) (category `daily_memorandum` or `catch_up_plan`), which notifies only that contractor; the document becomes read-only (`sent`, `sent_by`, `sent_at`) |
| `GET /admin/users` | admin | All accounts with role and status |
| `PATCH /admin/users/{username}` | admin | `{ "role": "..." }` and/or `{ "is_active": true/false }` (deactivating suspends an account without deleting it) |
| `DELETE /admin/users/{username}` | admin | `{ "confirm_username": "<the username>" }`: deletes the account in one transaction with its project memberships and contractor notifications; its sessions end at once. **All project history stays** (it records usernames; a letter keeps its recipient's username, `recipient_id` becomes NULL). 409 for one's own account or the last active administrator; the deletion is logged |
| `GET /health` (no prefix) | none | Status of PostgreSQL and Qdrant (503 if either is down) |

## Daily Construction Logbook (OCR)

The project's Site Engineer uploads a photo or scan of the handwritten Daily Construction
Logbook Sheet (SD-ECO-ECO-008, Rev. 00) for one date. The system reads it into the form's
fields, the Site Engineer reviews and corrects them, and the verified logbook becomes the
project's monitoring data for that date. Verified logbooks feed the progress, the project records (Stage 3) and the memoranda (Stage 4).

### Reading engines (`LOGBOOK_READER`)

`gemini` (the default) lets Gemini read the scan image itself, the clock included (see Flow below).

`ocr` (`services/logbook_ocr.py`):

1. **Gemini** (`GEMINI_OCR_MODEL`, `LOGBOOK_OCR_ENGINES=gemini`) transcribes the scan only.
2. **Gemini** (`LOGBOOK_LLM_PROVIDER=gemini`, `LOGBOOK_GEMINI_LLM_MODEL`) places the text into
   the form's schema: the values as read, each with a confidence, plus the suggested corrections.

The system uses Gemini for every AI task: logbook reading, line matching, memoranda and
embeddings (`GEMINI_CHAT_MODEL=gemini-flash-latest`). DeepSeek and Groq are no longer used.

OCR text has no colours, so the weather clock is never filled in automatically: the Site Engineer
fills in the weather on review.

### Flow

1. **Upload** (Site Engineer who is a member of the project). JPG, PNG or PDF, checked like
   every upload (extension, matching content, size limit, sanitized name), and at most 18 MB
   because the scan is sent to Gemini inline. One logbook per project and date: a date with a
   verified logbook is refused; a date with an unverified draft is refused unless the upload
   explicitly replaces the draft.
2. **Reading.** Gemini (`GEMINI_CHAT_MODEL`) receives the scan itself in **one** LangChain
   structured-output call (a PDF is sent as a PDF) and returns the official fields: CL No.,
   date, the weather clock (hour slots `am-0`..`am-11`, `pm-0`..`pm-11`), manpower, equipment
   status and units, "Others" rows, activities, visitors and concerns. The call times out
   after 180 s; if Gemini is unreachable, over quota, too slow or returns an unusable answer,
   the upload fails with a readable 503 and **nothing is saved**.
3. **Checks.** The backend keeps only the form's own rows, slots, statuses and genders, keeps
   every value exactly as written, never fills in a blank or unreadable field, and lowers the
   confidence (or drops the value, with a note in `extraction_issues`) when a value fails a
   check. Each value has a confidence from 0 to 1. This is the **model's self-rated
   confidence, not a measured accuracy**.
4. **Suggestions.** Free-text values (activity lines, concerns and the "Others" names) may
   carry a `suggestion`: the text with its spelling corrected and construction abbreviations
   written out, guided by `rag_backend/resources/construction_glossary.csv` (a **draft** list
   to be checked by the site engineers). The value as written is never replaced. Counts,
   dates, CL No., statuses and visitor details never get suggestions.
5. **Draft.** The original scan is stored (document type `daily_logbook`) and the logbook is
   saved as a draft (`needs_review`).
6. **Review.** The review page shows the scan beside the values. Values below the review
   threshold (0.8) are highlighted and must be corrected or confirmed. Each suggestion can be
   used or declined.
7. **Verify.** Allowed only when no value is below the threshold. It records who verified it
   and when, and locks the logbook: a verified logbook is never edited, replaced or deleted.
   Suggestions that were not used are dropped from the verified values.

The machine reading (`extracted_data`, suggestions included) is never changed. The reviewed
values are stored separately (`reviewed_data`). Comparing the two measures the OCR accuracy
and how many suggestions were accepted.

### Endpoints (under `/api/v1`)

| Method and path | Who | Purpose |
|-----------------|-----|---------|
| `GET /projects/{id}/logbooks` | manager, member site engineer (not contractors) | The project's logbooks by date, with status and the number of values still to review |
| `POST /projects/{id}/logbooks` | member Site Engineer | Multipart `file`, `log_date` (YYYY-MM-DD), optional `replace_draft=true`; reads the scan and saves a draft |
| `GET /projects/{id}/logbooks/{logbook_id}` | manager, member site engineer | Current values (`data`), machine reading (`extracted`), issues, model, review threshold |
| `GET /projects/{id}/logbooks/{logbook_id}/file` | manager, member site engineer | The original scan, unchanged |
| `PUT /projects/{id}/logbooks/{logbook_id}` | member Site Engineer | `{ "data": ... }` saves corrections; stays a draft |
| `POST /projects/{id}/logbooks/{logbook_id}/verify` | member Site Engineer | `{ "data": ... }` saves the final values and verifies (409 while values need review) |
| `DELETE /projects/{id}/logbooks/{logbook_id}` | member Site Engineer | Deletes an unverified draft and its scan |

Users who cannot open the project get the same 404 as the other project routes. The
uploader and editor roles are `LOGBOOK_UPLOADER_ROLES` and `LOGBOOK_EDITOR_ROLES` in
`rag_backend/services/roles.py`.

### Database

`daily_logbooks` (migration `0008`, with `0009` making `ocr_text` optional): one row per
project and date (unique), linked to the project and to the stored scan
(`document_metadata`), with `extracted_data` and `reviewed_data` as JSON in the `LogbookData`
shape of `src/lib/forms/form-data.ts`, `status` (`needs_review` or `verified`, check
constraint), `uploaded_by`, `reviewed_by`, `verified_by` and `verified_at`. `ocr_text` holds
the LlamaParse transcription of logbooks read before migration `0009`; it is empty since then.

### Testing the logbook

- **Automated:** `python -m pytest tests/test_daily_logbooks.py` (Gemini is a fake; covers
  upload permissions per role, wrong file types, project isolation, unreadable fields, model
  failure and timeout, draft versus verified, duplicate dates, suggestions and the original
  value being kept) and `npm test` (`tests/frontend/daily-logbooks.test.mjs`).
- **By hand** (uses the real Gemini API: one request per upload and one per verification (line
  matching), and the free tier allows
  about 20 requests a day per model): sign in as a Site Engineer who is a member of a
  project, open the project's **Daily logbooks**, upload a scan with its date, then review,
  correct and verify it, and open it in the official form view.

## Progress (the PERT-CPM plan vs. the SWA) and the logbook site records

The baseline PERT-CPM (the imported schedule) is the **plan**. The **actual** comes only from the
**SWA** (Statement of Work Accomplished) that the Manager encodes and uploads: the system does
NOT compute it (`rag_backend/services/swa_excel.py` keeps every value as encoded). Verified
Daily Logbooks are **site records**: their activity lines are matched to PERT-CPM activities and
approved below, and each approved line makes its date a **work day** of the activity, shown on
the PERT-CPM sheet and the weekly report. A work day earns **no progress** (no work-day estimate,
no weather factor, no quantity credit).

1. **AI matching on verify.** When the Site Engineer verifies a logbook, Gemini
   (`GEMINI_CHAT_MODEL`, LangChain structured output, text only;
   `rag_backend/services/logbook_matching.py`) matches each construction activity line to the
   project's activities (code, work group, description). For each line it returns the activity
   code or none, a confidence (0–1, the model's own rating), a one-sentence reason, and a status
   hint (started / ongoing / completed) only when the line's text says so. The answer is
   checked: a code not in the schedule, an answer for an unknown line or a hint whose word is
   not in the line is dropped. `MATCH_THRESHOLD = 0.75`: at or above it a match is **proposed**,
   below it the line **needs review**; no code leaves it **unmatched**. To keep each call small
   and fast, the lines are sent in **batches of at most 4** (one Gemini call each, one after
   another), each line with a shortlist of its 10 most likely activities (shared words with
   the description and work group, or the code written in the line; each activity as code,
   work group and description only); a code of the schedule outside a line's shortlist is
   still kept as a proposal. Each batch's proposals are saved as soon as it is answered. The
   matching call is made **without thinking** (`GEMINI_MATCHING_THINKING_BUDGET`, default 0)
   and **without retries**: langchain-google-genai 2.1.2 ignores `max_retries` and retries any
   Google error once, so the matching uses its own client (`single_attempt_chat_model()` in
   `llm_service.py`) whose call is made once, with Google's deadline at 115 s and ours at
   120 s. Each call logs its batch, number of lines, prompt size in characters and duration.
   The matching **runs in the background** (it can take longer than a request may wait):
   verify and **Match lines** / **Match again** (`POST .../matches`) answer at once, and the
   logbook keeps `matching_status` (idle, running, done or failed) with a plain-language
   `matching_error` (for example "Today's usage limit has been reached. Try again tomorrow." on a 429,
   "The AI service was too slow. Try again." on a 504 or our own timeout; the technical reason
   is logged). When a batch fails, the other batches are kept: the lines of the failed batch
   are flagged (`match_failed`) and **Match again** redoes only those; after a 429 the
   remaining batches are not sent. Only one run at a time; a run with no sign of life (its
   start or a finished batch) for 5 minutes (for example the backend restarted) counts as
   failed and may be started again. While it runs, the panel reads the lines every 3 s; the
   activity dropdowns keep working. A matching failure never blocks the verification: the page
   offers **Match again**, which also serves logbooks verified before matching existed
   (they are not re-matched automatically). Lines already decided on (approved, changed,
   rejected, or an older "not a PERT-CPM activity") are never sent again.
   The project's Progress section lists the verified logbooks whose lines were never matched
   (no match and no link), each with a link to its **Match lines** button; listing them never
   runs the matching.
2. **The Site Engineer decides.** On the logbook's **Match to PERT-CPM** panel each line is
   approved, changed to another activity, or rejected. A line that is not PERT-CPM work (for
   example housekeeping) is rejected. "Not a PERT-CPM activity" decisions recorded before this
   change are kept as they are. **Approve all proposed** approves only the proposed lines still
   waiting. A stated completion is approved on its own line (a checkbox shown only when the
   line says so; a site record, the activity's % still comes from the SWA). Only an approved
   match (a link) is a work day; the matches record each decision and the link history keeps
   every change. The verified logbook itself is never changed. Saving or removing a link does
   **not** re-check the progress status or notify anyone (links never change the actual).
3. **Links reference the activity code**, because a schedule save replaces the activity rows;
   work days on a code later removed from the PERT-CPM are kept and listed. A quantity or
   percent stored on older links is kept as history and not used.

Gemini quota: reading the scan uses one request at upload; matching its lines (on verify, or
**Match lines**) uses one request per batch of 4 lines (a 10-line logbook: 3); **Match again**
after a failure uses one per failed batch only. The free tier allows about 20 requests a day
per model.

### Formulas (`rag_backend/services/progress.py`, worked out on the backend only)

- **Day convention:** an activity of D days runs on `planned_start .. planned_finish`
  (inclusive), and progress is counted at the end of each day.
- **Planned % of an activity on day d:** 0 before `planned_start`, 100 from `planned_finish`
  on, otherwise the planned days up to d / No. of Days (bar segments when imported from the bar
  chart). A milestone (D = 0) is 0% before its date and 100% from it.
- **Weight (planned):** `amount / total amount` when every activity that is **not a milestone**
  has an amount above 0, otherwise `duration / total duration`. Milestones weigh 0. Project
  planned % = `Σ weight × activity planned %`.
- **Actual % of the project on day d:** the encoded **total accomplishment to date** of the
  latest SWA dated on or before d. On the S-curve it is a **step line**: 0 before the first
  SWA, then each SWA's total until the next one (drawn up to the as-of date). Without any SWA
  there is no actual line, and the page shows "—" ("No SWA uploaded yet").
- **Actual % of an activity on day d:** its SWA item's encoded % (the item matched to the
  activity by its Item No., `swa_excel.activity_shares`) on the latest SWA on or before d, held
  until the next SWA; 0 before the first SWA. An activity missing from an SWA keeps the previous
  SWA's %. Actual start = the first SWA date showing it above 0; actual finish = the first SWA
  date showing 100%; last progress = the latest SWA date on which it went up.
- **Work day (site record):** a verified logbook date on which the activity has an approved
  match, with that logbook's heavy-rain working hours. It earns nothing.
- **Slippage:** `actual % − planned %` (negative = behind), as in the monthly report.
  Status (percentage points, constants in `progress.py`):

  | Status | Slippage | Constant |
  |---|---|---|
  | far ahead | ≥ +15 | `SLIPPAGE_FAR_AHEAD` |
  | ahead | ≥ +5 | `SLIPPAGE_AHEAD` |
  | on track | between −5 and +5 (exclusive) | |
  | behind | ≤ −5 | `SLIPPAGE_BEHIND` |
  | critical | ≤ −15 | `SLIPPAGE_CRITICAL` |
- **Delay days:** `max(0, finish − planned_finish)`, where finish is the actual finish, or a
  forecast from the SWA rate (`activity SWA % / days from its start — the earlier of planned
  start and actual start — to the latest SWA's date`), never before today; an activity not
  started after its planned start is assumed to start today. **Late critical activity:** on
  the critical path and either delayed (delay days > 0) or with an activity slippage ≤ −5
  (`SLIPPAGE_BEHIND`).
- **S-curve:** planned % per day from the project start to the later of the schedule's last day
  and today; the actual step line as above; each verified logbook is marked with a dot (a site
  record).

### The uploaded SWA (`rag_backend/services/swa_excel.py`)

The Manager uploads the SWA Excel (`POST /projects/{id}/swa/preview`, then `POST
/projects/{id}/swa`; both official layouts are read). Every value is kept **exactly as
encoded**; a blank cell stays blank. Nothing is filled in by computing: no "previous + this
period", no "% done = quantity to date / quantity", no "Wt.% = amount / total", no total from the
quantities.

- **Actual (project):** the printed **TOTAL ACCOMPLISHMENT TO DATE (%)**. An SWA without it is
  refused (an error check, `can_save` false, 422 on save): *"The SWA has no total accomplishment
  to date (%). Encode the TOTAL ACCOMPLISHMENT TO DATE (%) on the SWA (the signed figure), then
  upload it again."*
- **Item %** (the activity's actual): the item's encoded weighted % to date read against its
  encoded Wt.% (its share of its own Wt.%). An item without both has no % on that SWA, and its
  activity keeps the previous SWA's %.
- **Checks:** an SWA that is not for this project (most PERT-CPM items missing) or has no printed
  total is refused; everything else is a **warning** only (items not in the bill, original
  quantities that differ, encoded arithmetic, the items' weighted % vs. the total, items without
  a %, quantities changed since the previous upload, progress this period without approved
  site-log work or the reverse). A warning never changes a value.
- Saving or deleting an SWA re-checks the progress status and notifies the contractors of a
  change. SWAs saved before this rule keep their stored figures (`actual_from` "quantities"
  marks an older upload whose total was computed); upload them again to use the printed total.

### The PERT-CPM progress sheet (`rag_backend/services/progress_sheet.py`)

The project page has one **Progress** section: planned / actual / slippage, then **Activities:
planned vs. actual (PERT-CPM)** in the layout of the official PERT-CPM sheet (it replaces the
former "PERT-CPM activities" section and the activity table), then the S-curve, drawn only from
the backend's daily values (no chart without a schedule). Before a schedule exists, the blank
form is shown: the header, the calendar months of the project's duration, empty rows and why no
schedule was read; it fills in from the schedule, the uploaded SWAs and the verified logbooks.

- **Header:** Name of Project, Location, Duration (calendar days from the project dates).
- **Item table** from the baseline: Item No., Work Description, Unit, Quantity, Discounted Unit
  Cost, Discounted Contract Amount, wt%, No. of Days; work groups as heading rows.
- **Periods:** the bar chart's period headers saved with the schedule (as written in the file),
  else calendar months from the project start (a first month under 15 days joins the next, as
  on the official sample).
- **Bar area:** the planned bar (red on the critical path) with each logbook work day drawn
  over it (site records), and per period the activity's planned and actual share of the project.
- **PLANNED / ACTUAL rows** per period: percent, cumulative percent, accomplishment and
  cumulative accomplishment (amounts of the total cost, only when weighted by amount), and the
  total cost. Actual values come from the SWAs only (each activity's SWA % at the end of the
  period minus at the end of the period before, weighted as above) and stop at the latest SWA:
  later periods are **blank**, not 0, and without an SWA every actual value is blank.
- **Manpower and equipment:** per period, the average count per verified logbook day in the
  period (a role missing on a logbook counts 0 that day), rounded to a whole number; blank
  without a verified logbook in the period. Equipment marked not applicable is not counted.
- **Per activity:** its work days (dates, heavy-rain hours and approved lines), labelled as site
  records; its actual % is the SWA's. Contractors see the numbers and dates but not the
  logbook lines (they see no logbooks).
- It scrolls sideways (item columns stay in view), sets its own paper colors (readable in light
  and dark schemes) and prints.

### Endpoints (under `/api/v1`)

| Method and path | Who | Purpose |
|-----------------|-----|---------|
| `GET /projects/{id}/logbooks/{logbook_id}/links` | manager, member site engineer | The verified logbook's activity lines with the AI's matches and the approved links, the threshold, whether the lines were matched, `matching_status` / `matching_error`, each line's `match_failed`, and the PERT-CPM activities |
| `POST /projects/{id}/logbooks/{logbook_id}/matches` | member Site Engineer | Start the AI matching in the background (one Gemini call per batch of 4 lines; after a failure only the failed lines) and answer at once with `matching_status` "running"; while a run is active nothing new starts. Lines already decided keep theirs |
| `PUT /projects/{id}/logbooks/{logbook_id}/links` | member Site Engineer | `{ "category", "line_index", "link_type": "activity", "activity_code", "completed" }`: approve or change a line (a quantity or percent is refused with 422; `link_type` "not_activity" is refused with 422, such lines are rejected instead; `completed` only when the line says so; 409 for a logbook still under review) |
| `PUT /projects/{id}/logbooks/{logbook_id}/links/batch` | member Site Engineer | `{ "links": [ ...as above, up to 100 ] }`: several lines together ("Approve all proposed"): all are checked first and saved in one commit or none (site records: the progress status is not re-checked) |
| `POST /projects/{id}/logbooks/{logbook_id}/matches/reject` | member Site Engineer | `{ "category", "line_index" }`: reject the line's match (a link it had is removed) |
| `DELETE /projects/{id}/logbooks/{logbook_id}/links/{link_id}` | member Site Engineer | Undo an approval; the line's match waits for a decision again |
| `GET /projects/{id}/progress?as_of=YYYY-MM-DD` | anyone who can open the project | Planned %, actual % (the latest SWA's, `swa`), slippage, status, weighting, per-activity progress (actual from the SWA; work days as site records), the S-curve points (default date: today in Manila) and the verified logbooks never matched (`unmatched_logbooks`, only for managers and site engineers) |
| `GET /projects/{id}/progress/sheet` | anyone who can open the project | The PERT-CPM progress sheet (actual from the SWAs, `latest_swa_date`; logbook lines only for managers and site engineers); without a schedule the blank form's periods, `has_baseline` and `schedule_problem` |

Uploading the baseline (`POST /projects/pert-cpm`, `POST /projects/{id}/documents`) also reads
and saves its schedule; the response's `schedule_import` gives `saved`, the number of
`activities`, or the `problem`. The upload itself never fails because of the schedule.

The verify response (`POST .../verify`) also says whether the matching of the lines was
started in the background (`line_matching`: started or not needed). Users who cannot open the project get
the same 404 as the other project routes. The editor role is `PROGRESS_EDITOR_ROLES` in
`roles.py`.

### Database (migrations `0010`, `0015`)

- `logbook_line_links`: one row per decided line (`UNIQUE(logbook_id, category, line_index)`),
  with the project, the verified logbook, the line's text, `link_type`, `activity_code`,
  `log_date`, `completed` (an approved completion, a site record), `entered_by/at`,
  `updated_by/at`. Links saved before `0015` may also hold `quantity` + `unit` or `percent`
  (kept, not used).
- `logbook_line_link_history`: every creation, change and removal, with the values before and
  after, who and when (kept when a link is removed).
- `logbook_line_matches` (`0015`): the AI's match of each line (code or none, confidence,
  reason, status hint, model) and the Site Engineer's decision (pending, approved, changed or
  rejected) with who and when. `not_activity` (links and decisions) remains allowed by the
  database for rows recorded before that option was removed; it is never counted.
- `project_schedule_periods` (`0015`): the bar chart's period headers (label, start, end),
  saved and replaced with the activities. Schedules saved before have none until imported again
  on Schedule setup.

### Dates

"Today" for progress and the contractors' notices is the **Manila date** (Asia/Manila,
UTC+8, no daylight saving time; `rag_backend/services/local_time.py` and
`src/lib/local-date.ts`), never the UTC date or the server's own time zone. At 23:30 UTC it
is already the next day in Manila. A Daily Memorandum's progress is as of its date; a Catch-up
Plan's is as of the Manila date it is generated.

### Contractor notifications on status changes

When a project's status **changes** to far ahead, ahead, behind or critical, every active
contractor member of that project gets a notification in **Notifications** on the contractor
dashboard (the same list as the managers' letters), for example *"As of 2026-10-20 the project
is critically behind schedule: planned 54%, actual 33%, slippage -21%."*

- The status is evaluated (as of today in Manila) after an SWA is saved or deleted, after the
  PERT-CPM schedule is saved (at upload or on Schedule setup), when today's progress is read (the
  project page, `GET /projects/{id}/progress` without a past or future `as_of`), and when a
  dashboard lists the project (`GET /projects/me`, `GET /projects`). So a project that slips
  only because days pass is noticed the next time anyone looks at it; there is no timer or
  background job. Approving, changing, rejecting or undoing a logbook line does **not**
  evaluate it (site records never change the actual). It is not evaluated before the first SWA
  is uploaded, since there is no actual progress until then.
- Only a **change** notifies: the same status again sends nothing, and returning to on track
  sends nothing (but a later change away from on track notifies again). A project without a
  stored status counts as on track.
- The last status is stored per project (`project_progress_status`, migration `0011`), so this
  survives restarts. Notices are `contractor_notifications` rows of kind `progress_status`
  (letters are kind `letter`).

### Testing progress

- **Automated:** `python -m pytest tests/test_progress.py` (the SWA step actual, activities held
  until the next SWA, logbook work days earning nothing, slippage, delay, late critical,
  milestones), `tests/test_swa_upload.py` (values kept as encoded, blank cells stay blank, an SWA
  without its printed total refused),
  `tests/test_logbook_matching.py` (the AI matching with a fake model: confident, low
  confidence, no match, completion hint, invented codes and hints dropped),
  `tests/test_progress_api.py` (matching on verify and on demand, approve / change / reject /
  undo with history, no quantity accepted, logbooks never matched, permissions),
  `tests/test_logbook_links_batch.py` (Approve all: all or none, no status re-check),
  `tests/test_progress_sheet.py` (planned and SWA actual rows, blank future periods, the
  blank form, totals, manpower and equipment, the endpoint), `tests/test_project_activities.py`
  (the schedule read at upload, unreadable files still uploaded) and
  `tests/test_progress_notifications.py`; `npm test` (`tests/frontend/line-matches.test.mjs`:
  decisions, no quantity inputs; `tests/frontend/progress-sheet.test.mjs`: the sheet, the blank
  form, the section order and the S-curve's logbook dots; `tests/frontend/progress.test.mjs`).
- **By hand** (uses the real Gemini API): as the manager, upload the PERT-CPM Excel/CSV file
  (its schedule is read at once); as the Site Engineer, verify a daily logbook, then approve its
  matches on **Match to PERT-CPM** (work days appear on the sheet; the actual does not change);
  as the manager, upload the month's SWA. The project page's **Progress** section then shows
  planned vs. the SWA actual, the activities in the PERT-CPM layout and the S-curve.

### Confirmed plan changes

A manager uploads PERT-CPM revisions (the baseline is never replaced); each one waits for
review. A manager (also the one who uploaded it) or a site engineer who is a member of the
project reviews it once: **confirmed significant** alerts the managers (`plan_change_confirmed`)
and gives every active contractor member a notification of kind `plan_change` ("PERT-CPM
revision 2 was confirmed as a significant plan change."), with a link to the project; **not
significant** notifies nobody. Uploads by the manager create no alert (the `pert_cpm_uploaded`
alerts of earlier contractor uploads are still shown). Migration `0012` adds
`contractor_notifications.revision_id` and the `plan_change` kind.

### Dashboard Alerts

`GET /api/v1/alerts` (manager: every project; site engineer and contractor: their own
projects; admin and pending: 403) returns `{ "alerts": [...], "weather_unavailable": [...] }`.
Each alert names its project. Besides the stored PERT-CPM alerts (site engineers and
contractors see only `plan_change_confirmed`), two kinds are worked out on each load and never
stored (`services/project_alerts.py`); the contractors' Notifications stay the history:

- **Slippage** (`slippage_behind` at -5 or worse, `slippage_critical` at -15 or worse): the
  progress card's own figures as of today, with planned %, actual % (the latest SWA's),
  slippage, the latest SWA's date (`latest_swa_date`; the Note says when there is no SWA yet)
  and the latest verified logbook date.
- **Severe weather** from the project's 7-day forecast (Open-Meteo, or MET Norway; PAGASA categories):
  `weather_storm` at sustained wind >= 62 km/h, gusts >= 89 km/h, rain >= 50 mm in the day, or a
  thunderstorm (codes 95/96/99) with >= 20 mm rain or gusts >= 62 km/h; `weather_heat` at a
  feels-like high (apparent temperature) >= 42 °C, or a high >= 38 °C when the forecast has no
  feels-like value. Each lists the outdoor or critical activities planned that day, as the
  Weather Recommendations do.

Completed and cancelled projects get neither, and projects without coordinates no weather
alerts. Forecasts are fetched by the backend only: one per location (projects at the same place
share it), at most 4 at once, reused for up to `WEATHER_ALERT_CACHE_MINUTES` (60); a failed fetch
falls back to the last forecast (marked with its time), else the project is listed in
`weather_unavailable` and its other alerts still load.

### Weather providers and the weather_cache table (`services/weather_service.py`, `services/weather_cache.py`)

The project page, the general weather, the Daily Weather Report and the Alerts share one weather
client. A place is the latitude/longitude rounded to 2 decimals (about 1 km).

1. A forecast fetched less than the cache time ago (`WEATHER_CACHE_MINUTES`, 60, for the pages;
   `WEATHER_ALERT_CACHE_MINUTES`, 60, for the Alerts) comes from memory or the `weather_cache`
   table (migration 0029), with no external call. The table survives restarts and redeploys.
2. Otherwise Open-Meteo is called. A timeout, connection error or 5xx is retried once after 1 s
   (8 s per request). A **429** (Open-Meteo's daily limit per IP, which other apps on a shared cloud
   IP such as Render's can use up) is not retried: Open-Meteo is skipped for 1 hour.
3. If Open-Meteo fails or is skipped, MET Norway's Locationforecast 2.0 (`api.met.no`, no key,
   User-Agent `BugsAI/1.0 https://github.com/erdv123-rgb/bugsaisystem`) is called once. Its UTC
   timeseries is normalized to the same forecast: Manila days, wind in km/h, MET symbols as WMO
   codes (any thunder symbol = 95), hourly rain in the working hours for the PAGASA heavy-rain note
   (hourly steps cover about the first 2-3 days; later days use the daily 20 mm rule), no
   feels-like temperature (the heat alert then uses the actual high). Rain of a 6-hour step counts
   on the Manila day it starts.
4. The forecast is saved to memory and the table with its provider and fetch time.
5. If both fail, the last saved forecast up to 24 hours old is shown with `stale: true` and its
   `fetched_at` ("Last updated ..." on the page); with none, 503.

`ProjectWeatherResponse.provider` is `open-meteo` or `met-norway`, and the page credits the provider
shown (both CC BY 4.0). Every failed request is logged at WARNING with its cause; cache hits at DEBUG.

## Project knowledge index and retriever (Stage 3)

The Decision Support System generates two documents from project facts: the **Daily
Memorandum** and the **Catch-up Plan Memorandum** (Stage 4, below). Stage 3 gives them a
LangChain retriever over the project's own records, so every fact they use can be cited.

**Records** (`services/project_records.py`), in their own Qdrant collection
`QDRANT_PROJECT_COLLECTION` (default `project_records`).
Each record is a short text with metadata `project_id`, `project_code`, `record_type`, `date`,
`activity_code`, `source_id` (the database row):

| `record_type` | One per | Text |
|---|---|---|
| `project` | project | name, code, location and site coordinates, dates, status, number of activities and total planned cost (sum of the PERT-CPM amounts; no contract amount is stored) |
| `activity` | PERT-CPM activity | code, work group, description, planned dates, No. of Days, amount, predecessors, critical path / float |
| `logbook` | **verified** logbook | activity lines, weather per hour, manpower, equipment |
| `logbook_manpower`, `logbook_equipment`, `logbook_weather`, `logbook_concerns` | **verified** logbook that has that section | the section's rows (the rows are also in the metadata, with `cl_no`, so a memo computes totals and rain hours from the retrieved record); same date metadata and sync triggers as `logbook` |
| `line_match` | **approved or changed** link of a line to an activity | date, the line, the activity, completion when approved |
| `project_progress` | project | as of a date: planned %, actual %, slippage, status, work days, late critical and behind activities |
| `activity_progress` | activity | as of a date: planned %, actual %, slippage, status, work days, dates, days late; remaining work days `ceil(No. of Days × (100 − actual %) / 100)` and amount `amount × (100 − actual %) / 100` (estimates) |

Unverified logbooks and pending or rejected matches (and older "not a PERT-CPM activity"
decisions) are never indexed. Before the first approved logbook match, progress records give the planned % only
and mark nothing as behind (as the progress page shows "—").

**Keeping it up to date** (`services/project_index.py`). A sync builds all of a project's
records from the database, compares them with the index by fixed point ID and text hash,
embeds (Gemini) and writes only the new or changed ones and deletes the ones that no longer
exist. It runs in the background after: project created, baseline uploaded or created with a
PERT-CPM (schedule read), schedule imported on Schedule setup, location changed, logbook
verified, line approved / changed / approved in bulk / rejected / undone, and project deleted
(all its records removed). A failure is logged and never reaches the user. Progress records
depend on the date, so the two retrievals first sync a project again when its progress records
are of an earlier date than today (Manila).

Records are embedded in batches of 100, and each batch is written as soon as it is embedded,
with a pause of `PROJECT_INDEX_BATCH_PAUSE_SECONDS` (default 60) between batches: the Gemini
free tier allows 100 embedded texts per minute, and a project's first sync has about 200
records (25PlU02: 207). A failed batch (for example 429 quota exceeded) is not retried; the
batches already written stay, and the next sync embeds only the rest. Records that no longer
exist (an undone or rejected line match, a deleted activity) are deleted before anything is
embedded, so a removal never waits for embedding quota. Normal changes embed far fewer than 100
records and never pause.

**Rebuild:** `python -m rag_backend.reindex_projects [--project CODE] [--full]` syncs every
project (or one), removes the records of deleted projects and prints the records per type.
`--full` embeds every record again (only needed after changing the embedding model). When a
batch fails it prints how many records were saved and how many are left (exit code 1); run it
again to continue.

**Retriever** (`services/project_retriever.py`, `ProjectRecordRetriever` on
`langchain_core`'s `BaseRetriever`; no extra packages). The access scope is fixed when it is
made and is inside every Qdrant call (never applied afterwards):

| Role | Records |
|---|---|
| Site engineer | projects they are a member of, all types |
| Contractor | projects they are a member of, no `logbook*` / `line_match` (they see no logbooks) |
| Manager | every project (as everywhere in the app), all types |
| Admin, pending | nothing; an empty scope never searches |

`invoke(query)`: Gemini embedding, Qdrant search with the scope filter, Cohere rerank. The two
fixed retrievals return LangChain Documents with `metadata["retrieval"]`:

- `for_daily_memorandum(project, date)`, **required** (exact filters): the verified logbook of
  that date and its approved matches, the project's progress, the progress of the activities
  worked on that day and of the behind / late critical ones, and the activities planned in the
  next 7 days (date + 1 to date + 7).
- `for_catch_up_plan(project)`, **required**: the project's progress, the behind / late
  critical activities (activity and progress records, with remaining days and amounts), the
  latest 5 approved logbook lines of each, and their direct successors (`successor_of`).
- Both, **similar**: for each behind or late-critical activity (late critical first, then the
  largest slippage), the most similar past approved `line_match` / `logbook` records of the
  projects in scope, through `invoke()`: 3 per activity, at most 10 in total, at most 10
  activities queried (for the memorandum: dated up to its date). Required records are never
  repeated. If Gemini or Cohere fails, the similar part stops; the required records are kept.

"Behind" is the memoranda's rule (the same in both stages): late critical-path, days late, or slippage
at or below −5 percentage points.

**Report:** `python -m rag_backend.retrieval_report --project CODE [--date YYYY-MM-DD] [--as USERNAME]`
prints both groups for both retrievals (record type, date, activity code, text). `--date`
defaults to the latest verified logbook; `--as` uses that account's scope (default: a
manager's).

**Quota.** Indexing: one Gemini embedding request per 100 changed records (a project with 85
activities is about 200 records the first time; afterwards only changes). Each retrieval:
no request for the required records; the similar part uses one Gemini embedding and one
Cohere rerank request per activity it queries (up to 10 each). A trial Cohere key allows
10 rerank requests per minute: run the report's two retrievals a minute apart if the similar
part stops.

### Testing with real data (after the Docker rebuild)

Run from the project folder; `25PlU02` is stored with a lowercase L.

1. **Rebuild the index:** `docker compose exec backend python -m rag_backend.reindex_projects`.
   One line per project, for example `25PlU02: N records (project 1, activity 85, logbook 3,
   line_match …, project_progress 1, activity_progress 85); N embedded, 0 removed`, then the
   deleted projects' line.
2. **Check the counts against the database.** `activity` = the activities on the Schedule page;
   `logbook` = the verified logbooks; `line_match` = the approved lines (links of type `activity`;
   older "Not a PERT-CPM activity" links are not counted). For example:
   `docker exec rag_postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT p.project_code, (SELECT count(*) FROM daily_logbooks l WHERE l.project_id = p.id AND l.status = '"'"'verified'"'"') AS verified, (SELECT count(*) FROM logbook_line_links k WHERE k.project_id = p.id AND k.link_type = '"'"'activity'"'"') AS approved FROM projects p"'`
3. **Run it again:** every line ends with `0 embedded, 0 removed` (nothing changed, no quota used).
4. **Report for 25PlU02:**
   `docker compose exec backend python -m rag_backend.retrieval_report --project 25PlU02 --date 2026-03-28`.
   Daily Memorandum, required: the logbook of 2026-03-28, its approved lines, the project
   progress, the progress of the activities worked that day and of the behind ones, and the
   activities planned 2026-03-29 to 2026-04-04. Similar: dated 2026-03-28 or earlier, at most 3
   per activity and 10 in total, none repeated from the required group. Catch-up Plan, required:
   the behind activities with "Remaining (estimated from the actual %)", at most 5 recent lines
   each, and the successors.
5. **Report for TEST-S2:** `… retrieval_report --project TEST-S2` (the date defaults to its
   latest verified logbook).
6. **Scopes:** add `--as <a contractor member>`: no `[logbook]` or `[line_match]` lines; `--as
   <a site engineer who is not a member>` and `--as <the admin>`: both groups empty.
7. **Updates:** on a 25PlU02 logbook page approve a line (or undo an approval), then
   `docker logs rag_backend 2>&1 | findstr "Project records"` shows `Project records of <id>
   synced: …, 1 embedded …` (plus the changed progress records), and
   `reindex_projects --project 25PlU02` shows `line_match` one higher (or lower) and
   `0 embedded, 0 removed`. Verifying a new logbook raises `logbook` by one the same way.

## Daily Memo and Catch-up Plan Memorandum (Stage 4)

The outputs of the DSS, generated only when a **manager** clicks **Generate** in the project
page's **Memoranda** section (`services/dss_documents.py`, `services/daily_memos.py`, table
`dss_documents`, migrations `0018` and `0019`). They replace the former AI recommendations; their
safeguards are kept: numbered facts, the `basis` citations, the number check and decision-support
wording ("consider", "review"). The flow (facts, one AI call, the silent check, the letter, draft,
send) is the same for every kind, so Stage 5 adds its alerts as kinds.

**Two choices for the manager.**

- **Daily Memo:** one of nine types, for the date of a **verified** Daily Logbook.
- **Catch-up Plan Memorandum:** offered when an activity is behind schedule.

| # | Daily Memo type | Facts (verified data only) | Sections (code / AI) | Notes |
|---|---|---|---|---|
| 1 | Daily Site Report / Daily Accomplishment Report | the retriever's records of the date + progress as of the date | work accomplished, progress status, late or critical activities / instructions and recommendations | none |
| 2 | Daily Manpower Report | the logbook's manpower (roles, numbers, Others); total computed | manpower table with total / remarks | none |
| 3 | Daily Equipment Report | the logbook's equipment (units, status, Others) | equipment table and status count / remarks | none |
| 4 | Daily Materials Report / Delivery Memo | the manager's notes only (no data in the system) | / details, only from the notes | **required** |
| 5 | Daily Safety Report / Toolbox Meeting Memo | the logbook's Project Concerns + notes | concerns recorded / safety instructions | optional |
| 6 | Daily Weather Report | the logbook's weather clock (hour ranges, rain hours computed); the project forecast only when the date is today | weather on site (and forecast) / remarks | none |
| 7 | Site Instruction Memo | the retriever's records + progress as of the date | progress status, late or critical activities, activities planned for the next 7 days / site instructions | none |
| 8 | Daily Quality / Inspection Memo | the manager's notes only | / details, only from the notes | **required** |
| 9 | Incident / Non-Conformance Memo | the logbook's Project Concerns + notes | incident / non-conformance recorded / required actions | optional |

Every type gets its facts through the Stage 3 retriever (`ProjectRecordRetriever`), never from
the database. Types 1, 7 and the Catch-up Plan use `for_daily_memorandum` / `for_catch_up_plan`;
types 2, 3, 5, 6 and 9 use `for_manpower_report`, `for_equipment_report`, `for_safety_memo`,
`for_weather_report` and `for_incident_memo` (exact filters: the date's `logbook` header record and
the type's section record; no embedding search, no rerank); types 4 and 8 use `for_materials_memo`
and `for_quality_memo` (the header record only) plus the manager's notes. Totals and rain hours
are computed in code from the records' rows. Before any AI call, a Daily Memo is refused (422)
in these cases:
- no type, or no verified logbook for the date (no `logbook` record in the index);
- type 4 or 8 without notes ("Write the notes for this memo first.");
- type 5 or 9 with no concerns and no notes;
- type 2, 3 or 6 with an empty section ("This logbook has no manpower / equipment / weather recorded.").

Notes are kept with the document (`notes`, up to 2,000 characters); the other types take none. For
types 4 and 8, every AI item must cite the notes (`N1`), and every number must be in them.

**Progress.** The retrieved progress records are left out (they are always as of today). The
progress is computed with the Stage 2 progress code (`load_project_progress`) and given as `P`
facts:
- **Types 1 and 7:** as of the **memo date**.
- **Catch-up Plan:** as of today, with `C1…` for each behind or late-critical activity. Every
  value is computed in code:
  - planned %, actual % and slippage;
  - remaining work days and amount, from the unrounded actual %;
  - calendar days to the planned finish;
  - the required rate and the current rate;
  - the forecast finish.

**The AI** (one structured-output call, the single-attempt client: no hidden retries) writes only
the one section of its type (at most 6 items) or the catch-up measures for the **10 most urgent**
behind activities, plus limitations, citing fact IDs. The model is `GEMINI_DSS_MODEL` (empty:
`GEMINI_CHAT_MODEL`) with `GEMINI_DSS_THINKING_BUDGET` (empty: the model's default thinking); each
document stores the model that wrote it. The answer schema is bound as the one function the model
**must** call (`tool_choice` = its name), because langchain-google-genai 2.1.2 forces it only for
"gemini-1.5" and "gemini-2" names. After changing these settings in `.env`, apply them with
`docker compose up -d` (a restart does not re-read `.env`).

**The silent check.** The check runs on every answer; the reason for a refusal is logged:
- what it refuses: an item that cites no fact or an unknown one, uses a number that is not in the
  facts it cites (whole numbers 0–10 aside), is a notes-only item that does not cite the notes, or
  is a catch-up measure off target; and a limitation that contains a value;
- what the manager sees: only **"The letter could not be created. Try again."**; an answer that
  is not in the schema shows the same;
- what the log shows for an answer that is not in the schema: the finish reason, the tool calls,
  and the reply's length and first 300 characters.

Nothing of the check is ever shown: no fact IDs, no facts, no "Based on". The text with its fact IDs
(`cited_body`), the facts and the structured result are kept in `dss_documents` **for audit only**.
The API returns the letter only: `body` (the clean text) and `letter` (header and text). A fact ID
typed into an edit is removed before sending.

**The letter.** It starts with the standard memorandum header:
- MEMORANDUM;
- Project and code, and Location;
- To: the contractor;
- From: the manager;
- Date: the issue date, or the sending date once sent;
- Subject: the type and the date, for example "Daily Manpower Report for 31 March 2026".

Then come the type's short sections, numbered, and a **Notes** section only when something could not
be considered. The Catch-up Plan keeps its five sections: current status, the table of behind
activities, proposed measures, target recovery, limitations.

**Flow.**
1. **Generate** answers at once ("Generating…"); the page asks again every 3 s.
2. The letter itself appears as the **preview**, with **Edit** (subject, contractor, text),
   **Send** and **Discard**.
3. A letter that could not be created shows its reason, with **Try again** (the same type, date,
   notes and recipient) and Discard. A draft is not regenerated: it is edited or discarded.
4. **Send** delivers the letter to an active contractor **member** as a project letter (category
   `daily_memorandum` or `catch_up_plan`, at most 20,000 characters).
5. In their **Notifications**, the contractor clicks it and the full letter opens in a **reading
   view**: the header fields, then the text with its tables aligned.
6. Below the drafts, **Sent letters** keeps the history: date, type, recipient, read or unread.
   A row opens the letter as sent.

Error messages:
- **504 or our 120 s timeout:** "The AI service was too slow. Try again."
- **429:** "Today's usage limit has been reached. Try again tomorrow."
- **503 and other errors:** "The AI service is unavailable right now. Try again later."
- **No result for 5 minutes:** the run counts as stopped and can be tried again.

**Roles.**
- **Manager:** the only one who sees the memoranda; generates, edits, sends and sees the history.
- **Contractor:** reads only the letters sent to them.
- **Site engineer:** no Memoranda section; every memoranda endpoint answers 403 (members too).
- **Admin:** no access.

Deleting a project deletes its memoranda.

**Letters are sent only as memoranda.** The manual "Letters to the contractor" form and
`POST /projects/{id}/letters` were removed in Stage 4. The letters already sent (categories
`plan_change`, `project_concern`, `other`) stay valid in the database and still appear in the
contractor's Notifications; managers can list a project's letters with `GET /projects/{id}/letters`.
The automatic notices (progress status changes, confirmed PERT-CPM plan changes) are unchanged.

**Requests per generation** (Try again costs the same again):

| | Gemini (`GEMINI_DSS_MODEL`) | Gemini embeddings | Cohere rerank |
|---|---|---|---|
| Site Report (1), Site Instruction (7), Catch-up Plan | 1 | up to 10 query embeddings, plus the daily progress refresh of the project records once a day (86 for 25PlU02) | up to 10 |
| Types 2–6, 8, 9 | 1 | 0 | 0 |

**Tests:**
- `python -m pytest tests/test_dss_documents.py`:
  - the facts and sections of each type, and the notes rules;
  - the empty-section refusals, and the forecast only for today;
  - progress as of the memo date, and the computed catch-up values;
  - the silent check, and that nothing hidden is returned while the audit copy is kept;
  - the errors;
  - preview, edit, send, discard, and Try again;
  - the roles (only the manager).
- `tests/test_dashboard_feeds.py`: no manual letters; the old ones still load.
- `npm test` (`tests/frontend/memoranda.test.mjs`): the nine types and notes, the manager's screen
  without fact IDs, the sent history, and the contractor's reading view.

**Real-data test plan (25PlU02, stored with a lowercase L).** The four verified logbooks (Mar 28,
30, 31, Apr 1) have manpower and the weather clock; Mar 30 has no equipment; none has Project
Concerns.

1. Rebuild (`docker compose up --build -d`) and check that migration `0019` ran.
2. As `erica.delcarmen` (manager), on **Memoranda**:
   - **Daily Manpower Report**, 31 March 2026, to `olofernesdaniel`. The table matches the
     logbook (Mason 7 and the others, with the total).
   - **Daily Weather Report** for the same date. The hour ranges match the clock.
3. Daily Equipment Report for 30 March 2026: refused, "This logbook has no equipment recorded."
4. Safety memo without notes: refused (no concerns). With notes: the notes appear in section 1.
5. Materials memo: Generate stays disabled until notes are typed; the letter uses only the notes.
6. **Daily Site Report** for 31 March 2026: the progress is as of that date.
7. **Edit** one sentence, **Send**. Then **Catch-up Plan**: spot-check 1046-B (31 of 32 work days)
   in the table, then send it.
8. As `olofernesdaniel`: click each letter in **Notifications**. The reading view shows the header
   and the text, with no `[M1]`-style IDs. The manager's **Sent letters** then shows "Read".
9. As `erdv123` (site engineer): no Memoranda section, and the endpoints answer 403. As `erica`
   (admin): no project page.
10. Watch the backend log. The Gemini requests are 1 per generation, on `GEMINI_DSS_MODEL`. Only
    the Site Report, Site Instruction and Catch-up Plan use embeddings and Cohere.

## Weekly Accomplishment Report (Stage 6)

The official Weekly Accomplishment Report (form SD-ECO-ECO-009, Rev. 00) for one Monday–Sunday
week. It is in the project page's **Weekly Accomplishment Reports** section
(`services/weekly_reports.py`, `services/boq.py`, table `weekly_reports`, migration `0020`).

**No AI.** Every value is built by code from verified data:
- The week's verified logbooks, approved line matches and logbook concerns come from the project
  records through `ProjectRecordRetriever.for_weekly_report` (exact filters only). There is no
  progress refresh, embedding or rerank call, so a report uses no Gemini or Cohere request.
- Before building, the backend checks that the records match the database: the week's verified
  logbooks, those with concerns, and the approved lines. If they differ (a re-index not finished
  or failed), it answers 409 and asks to try again later. Nothing is saved.

**Fields:**
- **WAR No.:** the project week. Week 1 is the Monday–Sunday week that contains the start date.
- **Reporting period:** the Monday and the Sunday.
- **Project ID, title, location, dates, duration, status:** from the project.
- **Project Cost:** the sum of the amounts from `boq_items()`. **Temporary:** the items are the
  PERT-CPM item table (`project_activities`). When the official BOQ is added, only `boq_items()`
  changes; the Monthly Progress Report and the SWA must use the same helper.
- **Contractor/ Builder:** the full name of the active contractor member added first.
- **Contract ID:** blank for now.
- **Major accomplishments:** the week's approved line matches grouped by activity, one line each:
  "description (code)". Ordered by the number of logbook days with an approved line on the
  activity (most frequent first), then schedule order.
- **Project concerns** (Issues/ Risk, Personnel/ Equipment Constraints, Mitigation/
  Contingency): the week's logbook concerns, exact repeats merged (spaces and letter case
  ignored), most frequent first. The logbook's "Comments" has no row on this form. Empty when the
  week has none.
- **Look ahead:** the PERT-CPM activities whose planned dates overlap the next Monday–Sunday week.
- **Photo page:** left blank for printing.
- **Signatory names:** typed on the report page, not saved.

**Page 1 layout** (`src/lib/forms/weekly.ts`): the page opens below the accomplishments box and
each concern row when they need more lines. The opening is filled with that row's border
pattern, and the rest moves down into the blank space above the footer (up to 200 pt).
- First, the form's own size and spacing are tried.
- If that does not fit, a slightly smaller size is used.
- Only if that still does not fit do the remaining items go to a continuation sheet. The pages
  are then numbered "of 3".

**Roles and history:**
- Only a manager generates.
- Each generation is saved as a new row, so the reports of a week are its history.
- The manager and the project's site engineer and contractor members open and print the saved
  reports (read-only). Admins get 403.

| Method and path (under `/api/v1`) | Who | Purpose |
|---|---|---|
| `GET /projects/{id}/weekly-reports/weeks` | manager | Weeks with verified logbooks (WAR No., logbook days) |
| `POST /projects/{id}/weekly-reports` `{week_start}` | manager | Build and save the week's report. 422 if the date is not a Monday, is before week 1, or the week has no verified logbook; 409 if the records are not up to date |
| `GET /projects/{id}/weekly-reports` | manager, member site engineer and contractor | The saved reports (no content) |
| `GET /projects/{id}/weekly-reports/{report_id}` | same | One report with every value on the form |
| `DELETE /projects/{id}/weekly-reports/{report_id}` | manager | Delete one saved report (any generation) |

The report page is `/dashboard/projects/{id}/weekly-reports/{report_id}` (Print / Save as PDF).

**Tests:**
- `python -m pytest tests/test_weekly_reports.py tests/test_migrations.py`:
  - the week and WAR No., and the values counted from the records (grouping, merging, look-ahead);
  - the exact-filter retrieval, with no embedding or rerank call;
  - the stale-records refusal, and the BOQ total;
  - the history, the roles, and the refusals.
- `npm test` (`tests/frontend/weekly-reports.test.mjs`): the page 1 layout (opening, compact size,
  continuation), the roles, the answers, and the values placed on the form.

**Real-data test (25PlU02):**
1. Rebuild and check that migration `0020` ran.
2. As the manager, generate **Mar 23–29, 2026**. Expected:
   - WAR No. 1, 1 logbook day;
   - 10 accomplishments, "description (code)" each;
   - 6 look-ahead activities, no concerns;
   - Project Cost 98,064,906.95.
3. Generate **Mar 30–Apr 5, 2026**. Expected:
   - WAR No. 2, 3 logbook days;
   - 16 accomplishments, the 7 recorded on 2 days first (SPL-1, 100227, 10183, 10462a2, 1100,
     1101, 1027-c);
   - all on page 1 at the smaller size.
4. Print both and check the layout.
5. As the site engineer and the contractor members: view and print only; no Generate.
6. As the admin: no access.

## Monthly Progress Report and contract changes (Stage 6)

The Monthly Progress Report for one calendar month: page 1 (project details, Statement of Time
Elapsed and Work Accomplished, project concerns), the Statement of Work Accomplished (SWA) pages,
and the photo page. It is in the project page's **Monthly Progress Reports** section
(`services/monthly_reports.py`, tables `monthly_reports` and `contract_changes`, migration `0021`).

**No AI.** Every number is computed by the backend and saved with the report; the browser only
formats it (the former browser-side `computeTimeElapsed` was removed).
- The month's verified logbooks, approved lines and concerns come from
  `ProjectRecordRetriever.for_monthly_report` (exact filters only). The same records check as the
  weekly report applies (409 when the records are not up to date).
- Planned %, actual % and slippage come from the progress code (`services/progress.py`) as of the
  report's date.

**Month and number:**
- **MPR No.:** the project month. Month 1 is the calendar month that contains the start date.
- **Reporting period as of:** the month's last day, or today while the month is not over.

**Contract changes** (on the report, manager only):
- The manager edits Revised Contract Amount (blank = the original amount, no change order),
  Shutdown Time due to Suspension and Approved Contract Time Extensions (days; 0 = "None")
  directly in the report's Statement of Time Elapsed, then **Save**. The cells are read-only for
  the site engineer and contractor, and only the saved values print.
- Save stores a new `contract_changes` row (history) and computes that report's Revised Contract
  Time, Revised Expiry Date, Contract Time Elapsed and Percent Time Elapsed again
  (`revise_contract`, same as-of date); the saved report is updated. The rest of the report does
  not change.
- New reports start from the latest saved values (they carry forward).

**Statement of Time Elapsed and Work Accomplished:**
- **Original Contract Amount:** `project_cost()` from `services/boq.py`.
- **Revised Contract Amount:** the contract change's amount, or the original when there is none.
- **Contract Effectivity Date:** the project start date.
- **Shutdown Time due to Suspension / Approved Contract Time Extensions:** from the contract
  changes; "None" when 0.
- **Revised Contract Time:** original duration + extensions + suspension days.
- **Original Expiry Date:** the project end date.
- **Revised Expiry Date:** the original expiry + extensions + suspension days.
- **Total Number of Calendar Days Elapsed to Date:** as-of date − start date + 1.
- **Total Number of Contract Time Elapsed:** calendar days elapsed − suspension days.
- **Percent Time Elapsed:** contract time elapsed / revised contract time.
- **Planned Accomplishment:** the PERT-CPM's planned % (the progress code).
- **Actual Accomplishment:** the encoded total accomplishment to date of the SWA uploaded for
  the report's month (the latest one dated in that month).
- **Slippage:** actual − planned.
- **Remarks:** the status from the slippage, with the same thresholds as the progress page:
  Critically behind / Behind / On schedule / Ahead / Far ahead of schedule. A month without an
  uploaded SWA cannot be reported: 422 "Upload the SWA for this month first."

**Project concerns:** the month's logbook concerns, merged as on the weekly report. The fourth
row ("Remarks") stays blank. The rows do not grow: text that does not fit uses a smaller size,
and anything still left over goes to a continuation sheet after page 1.

**SWA:** the SWA the Manager uploaded for the month, exactly as encoded (its rows, printed totals
and figures; `monthly_reports.swa_page`). Nothing is generated from the site logs, and no blank
cell is filled in.

**Note on the planned %:** the progress code spreads each activity evenly over its imported
planned dates (first to last bar). The contractor's Excel instead counts each bar's typed days ÷
No. of Days. For an activity whose bar is split (for example 25PlU02's B.9 Mobilization/
Demobilization: 8 days, 4 at the start and 4 at the end), the two methods differ. That is why
25PlU02's planned % as of Apr 30, 2026 is 2.10%, while the Excel's row 119 shows 2.24%.

**Roles and history:**
- Only a manager generates reports and enters contract changes.
- Each generation is a new row.
- The manager and the project's site engineer and contractor members view and print the
  reports. Admins get 403.

| Method and path (under `/api/v1`) | Who | Purpose |
|---|---|---|
| `GET /projects/{id}/monthly-reports/months` | manager | Months with verified logbooks (MPR No., as-of date, logbook days) |
| `POST /projects/{id}/monthly-reports` `{month_start}` | manager | Build and save the month's report. 422 if the date is not the 1st, the month is in the future or before month 1, the month has no verified logbook, there is no schedule, or no SWA was uploaded for the month ("Upload the SWA for this month first."); 409 if the records are not up to date |
| `GET /projects/{id}/monthly-reports` | manager, member site engineer and contractor | The saved reports (no content) |
| `GET /projects/{id}/monthly-reports/{report_id}` | same | One report with every value on the form |
| `DELETE /projects/{id}/monthly-reports/{report_id}` | manager | Delete one saved report (any generation); the contract changes stay |
| `PUT /projects/{id}/monthly-reports/{report_id}/contract` `{revised_contract_amount, suspension_days, extension_days}` | manager | Save the contract values entered on the report (a new contract change) and return the report with its statement computed again |

The report page is `/dashboard/projects/{id}/monthly-reports/{report_id}` (Print / Save as PDF).

**Tests:**
- `python -m pytest tests/test_monthly_reports.py tests/test_migrations.py`:
  - the month, MPR No. and as-of date (including a month not yet over);
  - the statement with and without contract changes;
  - a saved report revised with the contract values entered on it;
  - the SWA page as encoded, and a month without an SWA refused;
  - the contract values saved on a report (history, carried forward), the saved reports, the
    roles, and the refusals.
- `npm test` (`tests/frontend/monthly-reports.test.mjs`): the statement texts ("None", the slippage
  sign), the SWA values as drawn, the fitting of the concern rows, the contract value check and
  the editable cells, and the roles.

**Real-data test (25PlU02, no contract changes):**
1. Rebuild and check that migration `0021` ran.
2. As the manager, generate **March 2026**. Expected:
   - MPR No. 1, as of Mar 31; 4 C.D. elapsed, 1.33%;
   - planned 0.09%, slippage +0.99, On schedule;
   - SWA total to date 1.07%.
3. Generate **April 2026**. Expected:
   - MPR No. 2, as of Apr 30; 34 C.D., 11.33%;
   - planned 2.10%, slippage −0.70, On schedule;
   - SWA previous 1.07% + this period 0.33% = 1.40%.
4. Both months: revised amount = original (98,064,906.95), suspension and extensions "None", no
   concerns. Print and check the SWA pages.
5. As the manager, on April: enter 5 days' suspension and 10 days' extension, Save. Expected:
   Revised Contract Time 315 C.D., Revised Expiry Feb 5, 2027, contract time elapsed 29 C.D.,
   9.21%. Generate May: it starts from those values.
6. As the site engineer and the contractor members: view and print only; no Generate, and the
   contract cells are not editable.
7. As the admin: no access.

## Deleting a project (managers only)

A manager can delete a project with **all** its data: **Delete project** on the project page
and in the selected project's panel of the project list (Projects). The confirmation dialog
lists what will be removed (members, PERT-CPM and logbook files, revisions, activities and
schedule periods, daily logbooks, the AI's line matches, logbook links and their history, the
stored progress status, alerts, letters and contractor notifications, memoranda, Weekly
Accomplishment Reports, Monthly Progress Reports and contract changes) and enables **Delete** only when the exact project code is typed.
Afterwards the manager is sent to the project list with "Project <code> was deleted." User
accounts are never deleted.

| Method and path | Who | Purpose |
|-----------------|-----|---------|
| `GET /projects/{id}/deletion-summary` | manager | How many rows of each kind deleting the project removes |
| `DELETE /projects/{id}` | manager | Delete the project and all its data; other roles 403, unknown project 404 |

- **One transaction.** Several foreign keys are `ON DELETE RESTRICT`, so the children are
  deleted explicitly, children before their parents (logbook link history, logbook links, line
  matches, daily logbooks, notifications, alerts, letters, PERT-CPM revisions, activities,
  schedule periods, progress status, members, document rows, the project). Any failure rolls everything back and nothing is
  removed. `PROJECT_DELETER_ROLES = (MANAGER,)` in `roles.py`.
- **Files after the commit.** The stored files (`DocumentStorage`) and the documents' Qdrant
  vectors, if any, are removed only after the database commit; a file that cannot be removed
  is logged and does not fail the request.
- **Logged.** Who deleted which project, when and the counts are written to the backend log
  (`logger.info`); a proper audit log follows in a later stage.
- **Tests:** `python -m pytest tests/test_project_deletion.py` (a project with members,
  activities and periods, baseline, revision, a verified logbook with matches and links, letters and notices is fully
  removed with its files; another project is untouched; site engineers, contractors, admins
  and pending users get 403; unknown is 404; a failure in the middle rolls back; the deletion
  order is checked against every foreign key) and `npm test`
  (`tests/frontend/project-deletion.test.mjs`).

## Running the tests

```bash
# Backend (Python 3.12). External services are replaced by fakes: SQLite instead of
# PostgreSQL, in-memory Qdrant, and stand-ins for Gemini and Cohere.
py -3.12 -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest

# Frontend
npm test
npm run typecheck
npm run lint
```

## Security considerations

- Intended for a **trusted internal network**, not the public internet. To expose it
  beyond the local network, put it behind HTTPS (the session cookie is marked `Secure`
  automatically when the site is served over HTTPS).
- Keep `.env` private. It is ignored by Git and excluded from the Docker image.
- Use `APP_ENV=production` for the deployed system so missing or placeholder secrets
  stop the backend from starting.
- CORS is disabled by default because browsers never call the backend directly. The
  Next.js server calls it server-to-server, where CORS does not apply. Only set
  `CORS_ORIGINS` if a browser application must call the backend API itself.
- Server errors are logged on the backend. Users only see a generic message, never
  stack traces, connection details or keys.
- Google sign-in uses state, nonce and PKCE, a fixed redirect URI (no user-supplied
  redirect targets) and validates the ID token claims server-side. The client secret
  never leaves the backend.
- There is no limit on repeated sign-in attempts. This is acceptable on a trusted
  internal network; add rate limiting before exposing the system more widely.
- Signing out deletes the session cookie in the browser. A copied token stays valid until
  it expires, unless the user's password is changed or the account is deactivated.

## Google Cloud configuration

1. Open https://console.cloud.google.com/ and select (or create) a project.
2. **APIs & Services → OAuth consent screen** (shown as "Google Auth Platform" in newer
   consoles): choose **External** (or Internal for a Google Workspace organization), fill in
   the app name and support email, and add only the scopes `openid`, `.../auth/userinfo.email`
   and `.../auth/userinfo.profile`. While the app is in **Testing**, add each person's
   Google account under **Test users**.
3. **APIs & Services → Credentials → Create credentials → OAuth client ID**:
   - Application type: **Web application**
   - Authorized JavaScript origins: `http://localhost:3000`
   - Authorized redirect URIs: `http://localhost:3000/api/auth/google/callback`
4. Copy the client ID and client secret into `.env`:

   ```
   GOOGLE_CLIENT_ID=<client id>.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=<client secret>
   GOOGLE_REDIRECT_URI=http://localhost:3000/api/auth/google/callback
   ```

5. Restart the backend (`docker compose up -d backend`) and the frontend (`npm run dev`).
   "Continue with Google" appears on the sign-in panel.

If the system is opened from another address (for example `http://192.168.1.20:3000`),
add that origin and its `/api/auth/google/callback` redirect URI in Google Cloud and set
`GOOGLE_REDIRECT_URI` to match. Google accepts plain `http` only for `localhost`; other
addresses need HTTPS.

## Qdrant payload indexes

The project records collection (`QDRANT_PROJECT_COLLECTION`) gets its own payload indexes
(`project_id`, `record_type`, `activity_code`, `predecessors`, `day`, `finish_day`, `behind`,
`late_critical`) when its first records are written. After changing the embedding model, use a
new `QDRANT_PROJECT_COLLECTION` name and run `python -m rag_backend.reindex_projects --full`.
