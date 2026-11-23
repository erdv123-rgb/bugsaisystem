# Thesis facts for Chapter 3 (taken from the code)

These facts come from the ConstructionMain repository (`main`, commit `6851613`, 2026-11-24).
Every value is taken from the code, and the file reference is given beside it. Where
`rag_backend/README.md` says something different from the code, the code is followed and the
difference is listed in section 9.

---

## 1. Models and providers

### 1.1 Gemini models in use (default configuration)

| Task | Model ID (default) | Setting | How it is called | Fallback order |
|---|---|---|---|---|
| Logbook reading: OCR and structuring in **one** call (Gemini reads the image itself) | `gemini-flash-latest` | `GEMINI_CHAT_MODEL` (`rag_backend/config/settings.py:39`), `LOGBOOK_READER=gemini` (`settings.py:52`) | LangChain `ChatGoogleGenerativeAI`, one forced-schema call (`LlmLogbook`), temperature 0.1, no retries (`rag_backend/services/llm_service.py:120-124`, `rag_backend/api/routes.py:386-400`) | 1. `gemini-flash-latest`, with a 90 s limit (`logbook_extraction.py:295`). 2. If it answers 503 (overloaded) or times out, **`gemini-4-hydrogen`** is tried **once** through the REST API with thinking level `low` (`settings.py:55-58`, `logbook_extraction.py:308-390`). The fallback gets up to 150 s, inside a 280 s budget, and only if at least 20 s are left (`logbook_extraction.py:295-298`). 3. If that also fails, the upload fails with `LogbookReaderBusyError` and nothing is saved. |
| Line matching (logbook line → PERT-CPM activity) | `gemini-flash-latest` | `GEMINI_CHAT_MODEL`, `GEMINI_MATCHING_THINKING_BUDGET=0` (`settings.py:41`) | Single-attempt client, forced schema `LlmLineMatches`, no thinking, 120 s limit (Google's deadline is 115 s) (`routes.py:405-414`, `logbook_matching.py:51-52`) | No model fallback. A failed batch is marked `match_failed`, and **Match again** redoes only the failed batches (`logbook_matching.py`). |
| Memoranda (Daily Memo, 9 types; Catch-up Plan) | `GEMINI_DSS_MODEL`; if that is empty, `GEMINI_CHAT_MODEL` = `gemini-flash-latest` | `settings.py:44-45`, `settings.py:140-143` (`dss_model`) | Single-attempt client, forced schema, 120 s limit (`routes.py:2030-2033`, `dss_documents.py:74-75, 546-579`) | No model fallback. On failure the manager sees a plain-language message and can **Try again** (`dss_documents.py:102-111`). |
| Embeddings (project records and queries) | `models/gemini-embedding-001` | `GEMINI_EMBEDDING_MODEL` (`settings.py:36-38`) | LangChain `GoogleGenerativeAIEmbeddings` (`rag_backend/services/embedding_service.py:10-37`) | None. A failed batch is not retried, and the next sync embeds only what is left (`project_index.py`). |

The `.env.example` file sets the same defaults (`.env.example:10-22, 46-53`).

Note: the memory file says the memoranda model was set to `gemini-3.6-flash` in the local
`.env`. The code default is empty, which means `gemini-flash-latest`. Check your own `.env`
for the value used in testing.

### 1.2 The alternative OCR path (in the code, off by default)

With `LOGBOOK_READER=ocr`, the system uses `rag_backend/services/logbook_ocr.py`:

1. **OCR step:** the engines listed in `LOGBOOK_OCR_ENGINES` (default `gemini`) are tried in
   order (`settings.py:60`, `logbook_ocr.py:216-229`). Gemini OCR tries
   `gemini-3.8-flash`, then `gemini-3.5-flash` when one is overloaded, refuses or is too slow
   (`settings.py:62`, `settings.py:136-138`). It uses temperature 0 and transcription only
   (`logbook_ocr.py:49-55, 107-147`).
2. **Structuring step:** the LLM set by `LOGBOOK_LLM_PROVIDER` (default `gemini`) gets the text
   through the OpenAI-compatible Gemini endpoint, with model `gemini-3.5-flash`, reasoning
   `low` and temperature 0.1 (`settings.py:64-65`, `logbook_ocr.py:259-263`).
3. OCR text carries no colours, so the weather clock is always left empty for the site engineer
   to fill in (`logbook_ocr.py:239-240`).

### 1.3 Non-Gemini providers still in the code

| Provider | Status | Where |
|---|---|---|
| **Cohere** | **Active.** Model `rerank-v3.5` reranks the similar-records search (`top_n` default 5 in the service; the retriever asks for 3 per activity) | `rag_backend/services/rerank_service.py:9-44`, `settings.py:34` |
| **Mistral** | In the code, **not used by default.** `mistral-ocr-latest` is an optional OCR engine (`LOGBOOK_READER=ocr` and `LOGBOOK_OCR_ENGINES=…,mistral`) | `settings.py:70-71`, `logbook_ocr.py:68-104, 251` |
| **Groq** | In the code, **not used by default.** `openai/gpt-oss-120b` is an optional structurer (`LOGBOOK_LLM_PROVIDER=groq`) | `settings.py:72-75`, `logbook_ocr.py:155-202, 264-265` |
| **OpenAI** | In the code, **not used by default.** `gpt-5.4-mini` is an optional structurer (`LOGBOOK_LLM_PROVIDER=openai`) | `settings.py:66-69`, `logbook_ocr.py:254-258` |
| **DeepSeek** | **Not in the code.** It was removed; no file mentions it | (a search of the repo finds nothing) |
| **LlamaParse** | **Not in the code.** Only a column and comments remain: `daily_logbooks.ocr_text` holds the LlamaParse text of logbooks read before migration 0009 | `models.py:619, 644-645`, `migrations/versions/0009_logbook_read_from_scan.py` |

The README says: "The system uses Gemini for every AI task … DeepSeek and Groq are no longer
used" (`rag_backend/README.md:483-484`).

### 1.4 Non-AI external services

- **Open-Meteo**, for the 7-day forecast (no API key): `weather_service.py:21-35`
- **Nominatim** (OpenStreetMap), for address search: `geocoding_service.py:17`
- **OpenStreetMap tiles**, for the map: `src/lib/project-location.ts:7`
- **Google OAuth/OpenID Connect**, optional sign-in: `settings.py:93-97`

---

## 2. Database (PostgreSQL) for the ERD

Source: `rag_backend/database/models.py` (SQLAlchemy 2.0). The Alembic head is
`0025_security_monitoring`. There is no migration 0024; 0025 follows 0023. All IDs are UUID
unless stated otherwise. "→" marks a foreign key, with its `ON DELETE` rule.

Several columns store a **username string**, not a foreign key:
`uploaded_by`, `verified_by`, `entered_by`, `created_by`, `submitted_by`, `decided_by`, and
`document_metadata.user_id`. Draw these as logical links, not as FKs.

### 2.1 Tables

**users** (`models.py:88-124`)
- `id` PK; `username` (unique); `password_hash`; `email` (unique); `google_subject_id` (unique); `name`
- `role`: one of `pending`, `admin`, `site_engineer`, `contractor`, `manager` (check constraint; default `pending`)
- `is_active`, `created_at`, `updated_at`, `failed_login_count`, `locked_until`

**user_sessions** (`models.py:127-144`)
- `id` (string(32)) PK; `user_id` → users (RESTRICT); `username`
- `created_at`, `last_seen_at`, `expires_at`, `ip_address`, `user_agent`, `revoked_at`, `revoked_by`

**audit_log** (`models.py:147-162`): no foreign keys
- `id` PK; `created_at`, `actor`, `actor_role`, `ip_address`, `action`, `target_type`, `target_id`, `details` (JSON)

**projects** (`models.py:165-205`)
- `id` PK; `project_code` (unique); `name`, `location`, `latitude`, `longitude`, `start_date`, `end_date`
- `status`: `planning`, `ongoing`, `on_hold`, `completed` or `cancelled`
- `created_at`, `updated_at`

**project_members** (`models.py:208-242`): links users and projects (many-to-many)
- `id` PK; `project_id` → projects (CASCADE); `user_id` → users (CASCADE); `assigned_at`
- UNIQUE(`project_id`, `user_id`)

**document_metadata** (`models.py:63-85`): stored files (PERT-CPM baselines and revisions, logbook scans)
- `file_id` PK; `filename`; `user_id` (uploader username); `upload_date`
- `project_id` → projects (RESTRICT, nullable)
- `document_type`: `pert_cpm` or `daily_logbook`; `storage_key`; `size_bytes`

**project_activities** (`models.py:251-305`): the PERT-CPM schedule
- `id` PK; `project_id` → projects (RESTRICT); `code` (UNIQUE per project)
- `item_no`, `work_group`, `description`, `duration_days` (≥ 0), `predecessors` (JSON list of codes)
- `unit`, `quantity`, `unit_cost`, `amount`
- `work_setting`: `outdoor`, `indoor`, `mixed` or null
- `planned_start`, `planned_finish`, `bar_segments` (JSON), `total_float`, `is_critical`, `sort_order`
- `source`: `manual`, `import_cpm`, `import_dates` or `import_bars`
- `entered_by`, `created_at`, `updated_at`

**project_schedule_periods** (`models.py:308-328`)
- `id` PK; `project_id` → projects (RESTRICT); `sort_order` (UNIQUE per project); `label`, `start_date`, `end_date`

**pert_cpm_revisions** (`models.py:340-374`)
- `id` PK; `project_id` → projects (RESTRICT); `document_id` → document_metadata (CASCADE, unique)
- `revision_number` (UNIQUE per project); `change_summary`, `submitted_by`, `submitted_at`
- `review_status`: `pending_review`, `confirmed_significant` or `not_significant`
- `reviewed_by`, `reviewed_at`, `review_note`

**manager_alerts** (`models.py:377-399`)
- `id` PK; `project_id` → projects (RESTRICT)
- `kind`: `pert_cpm_uploaded` or `plan_change_confirmed`
- `document_id` → document_metadata (CASCADE); `revision_id` → pert_cpm_revisions (CASCADE)
- `dedupe_key` (unique); `created_at`

**project_letters** (`models.py:402-426`)
- `id` PK; `project_id` → projects (RESTRICT); `sender_username`
- `recipient_id` → users (SET NULL); `recipient_username`
- `category`: `plan_change`, `project_concern`, `other`, `daily_memorandum` or `catch_up_plan`
- `subject`, `body` (≤ 20,000 characters)
- `revision_id` → pert_cpm_revisions (SET NULL); `sent_at`

**dss_documents** (`models.py:429-480`): the memoranda
- `id` PK; `project_id` → projects (RESTRICT)
- `kind`: `daily_memorandum` or `catch_up_plan`; `memo_type` (one of 9); `notes` (≤ 2,000 characters)
- `status`: `generating`, `failed`, `draft` or `sent`
- `memo_date`, `as_of`; `recipient_id` → users (SET NULL); `recipient_username`
- `subject`, `body`, `cited_body`, `facts` (JSON), `content` (JSON), `model`, `error`
- `started_at`, `generated_at`, `created_by/at`, `updated_by/at`, `sent_by/at`
- `letter_id` → project_letters (SET NULL)

**contractor_notifications** (`models.py:556-591`)
- `id` PK; `recipient_id` → users (CASCADE)
- `kind`: `letter`, `progress_status` or `plan_change`
- `letter_id` → project_letters (CASCADE, unique); `project_id` → projects (RESTRICT)
- `revision_id` → pert_cpm_revisions (CASCADE); UNIQUE(`revision_id`, `recipient_id`)
- `progress_status`, `message`, `created_at`, `read_at`

**project_progress_status** (`models.py:594-611`): the last status of each project (1:1 with projects)
- `project_id` PK and → projects (CASCADE)
- `status`, `as_of`, `planned_percent`, `actual_percent`, `slippage`, `updated_at`

**daily_logbooks** (`models.py:614-671`)
- `id` PK; `project_id` → projects (RESTRICT); `log_date` (UNIQUE per project); `cl_no`
- `document_id` → document_metadata (RESTRICT, unique)
- `ocr_text` (legacy); `extracted_data` (JSON, the machine reading); `reviewed_data` (JSON); `extraction_issues` (JSON); `extraction_model`
- `status`: `needs_review` or `verified`
- `uploaded_by`, `reviewed_by`, `verified_by`, `verified_at`, `created_at`, `updated_at`
- `matching_status`: `idle`, `running`, `done` or `failed`
- `matching_error`, `matching_started_at`, `matching_finished_at`, `matching_failed_lines`, `matching_heartbeat_at`

**logbook_line_matches** (`models.py:762-799`): the AI's proposal and the site engineer's decision
- `id` PK; `project_id` → projects (RESTRICT); `logbook_id` → daily_logbooks (RESTRICT)
- `category`, `line_index` (UNIQUE(`logbook_id`, `category`, `line_index`)), `line_text`
- `activity_code`, `confidence` (0–1), `reason`
- `status_hint`: `started`, `ongoing` or `completed`
- `model`, `created_at`
- `decision`: `pending`, `approved`, `changed`, `rejected` or `not_activity` (legacy)
- `decided_by`, `decided_at`

**logbook_line_links** (`models.py:691-735`): approved links (the only rows that count for progress)
- `id` PK; `project_id` → projects (RESTRICT); `logbook_id` → daily_logbooks (RESTRICT)
- `category`, `line_index` (UNIQUE per logbook line), `line_text`
- `link_type`: `activity` or `not_activity` (legacy)
- `activity_code` (the code, **not an FK**, because a schedule save replaces the activity rows); `log_date`
- `quantity`, `unit`, `percent` (legacy, not counted); `completed`
- `entered_by/at`, `updated_by/at`

**logbook_line_link_history** (`models.py:738-759`)
- `id` PK; `project_id` → projects; `logbook_id` → daily_logbooks; `link_id` (no FK, so the history survives a removal)
- `category`, `line_index`
- `action`: `created`, `updated` or `removed`
- `before` and `after` (JSON); `changed_by`, `changed_at`

**weekly_reports** (`models.py:483-502`)
- `id` PK; `project_id` → projects (RESTRICT); `week_start`, `week_end`, `war_no` (≥ 1), `content` (JSON), `created_by/at`

**contract_changes** (`models.py:505-524`)
- `id` PK; `project_id` → projects (RESTRICT); `revised_contract_amount`, `suspension_days`, `extension_days`, `created_by/at`

**monthly_reports** (`models.py:527-544`)
- `id` PK; `project_id` → projects (RESTRICT); `month_start`, `as_of`, `mpr_no` (≥ 1), `content` (JSON), `created_by/at`

### 2.2 Relationships summary

- users M:N projects, through project_members
- projects 1:N project_activities, project_schedule_periods, document_metadata, pert_cpm_revisions, manager_alerts, project_letters, dss_documents, daily_logbooks, logbook_line_matches, logbook_line_links, logbook_line_link_history, weekly_reports, monthly_reports, contract_changes
- projects 1:1 project_progress_status
- document_metadata 1:1 daily_logbooks; document_metadata 1:1 pert_cpm_revisions
- daily_logbooks 1:N logbook_line_matches, logbook_line_links, logbook_line_link_history
- users 1:N user_sessions, contractor_notifications (recipient), project_letters (recipient), dss_documents (recipient)
- project_letters 1:1 contractor_notifications (kind `letter`); dss_documents N:1 project_letters (the sent letter)
- pert_cpm_revisions 1:N manager_alerts, contractor_notifications, project_letters
- Logical link (no FK): logbook_line_links.activity_code and logbook_line_matches.activity_code → project_activities.code of the same project

### 2.3 Vector store (Qdrant, not relational)

- One collection, `project_records`, with cosine distance (`settings.py:29`, `project_index.py:84-95`).
- Record types: `project`, `activity`, `logbook`, `logbook_manpower`, `logbook_equipment`, `logbook_weather`, `logbook_concerns`, `line_match`, `project_progress`, `activity_progress` (`project_records.py:44-53`).
- Payload: `project_id`, `project_code`, `record_type`, `date`/`day`, `activity_code`, `source_id`, `text`, `text_hash`.
- Only **verified** logbooks and **approved or changed** matches are indexed (`rag_backend/README.md:840-842`).

---

## 3. Progress formula

Source: `rag_backend/services/progress.py` (docstring at lines 10-40). All of it is computed on
the backend.

- **Planned % of an activity on day *d*** (`progress.py:209-226`):
  - 0 before `planned_start`, 100 from `planned_finish` on.
  - Otherwise: days planned up to *d* ÷ divisor × 100.
  - The divisor is No. of Days when it is within ±1 day of the planned span; otherwise it is the span (`planned_divisor`, `progress.py:202-206`).
  - With bar-chart segments, only the days that have a bar count.
  - A milestone (D = 0) is 0, then 100 from its date.
- **Work day:** a verified logbook date with **approved** match(es) to the activity. Several lines on one date count once (`progress.py:256-280`).
- **Rain adjustment (weather factor)** (`progress.py:68-71, 246-253`):
  - Working hours are 7:00–17:00, which is 10 clock slots (`am-7` … `am-11`, `pm-0` … `pm-4`).
  - factor = (10 − hours marked `heavy_rain`) ÷ 10.
  - No weather data counts as 1.0. Other conditions (fair, cloudy, rainy shower) do not reduce the day.
- **Day credit** = weather factor ÷ D × 100 percentage points (D = No. of Days). A milestone earns 0 (`progress.py:275`).
- **Actual % of an activity:** the sum of its day credits up to the date, capped at 100. An approved "completed" hint sets it to 100 from that date (`progress.py:283-293`).
- **Weighting** (`progress.py:229-240`):
  - weight = amount ÷ total amount, when **every** non-milestone activity has amount > 0;
  - otherwise weight = duration ÷ total duration;
  - milestones always weigh 0.
- **Project planned % and actual %** = Σ (weight × activity %), computed for every day. The actual line stops at the latest verified logbook (`progress.py:362-409`).
- **Slippage** = actual % − planned %. A negative value means behind (`progress.py:397`).
- **Status bands** (`progress.py:50-54, 176-185`), checked from the extremes inwards:

  | Status | Slippage (percentage points) |
  |---|---|
  | far ahead | ≥ +15 |
  | ahead | ≥ +5 |
  | on track | between −5 and +5 (exclusive) |
  | behind | ≤ −5 |
  | critical | ≤ −15 |

- **Delay days** = max(0, finish − planned_finish) (`progress.py:311-320`).
  - Finish is the actual finish, or else a forecast.
  - The forecast uses the current rate (actual % ÷ days from actual start to the last work day), and is never earlier than today.
  - An activity that has not started after its planned start is assumed to start today.
- **Late critical activity:** `is_critical` and (delay > 0 or activity slippage ≤ −5) (`progress.py:322`).
- **"Behind" (memoranda and index):** late critical, or delay > 0, or slippage ≤ −5 (`project_records.py:301-304`).
- **Contractor notification:** sent only when the status **changes** to far ahead, ahead, behind or critical (`progress.py:56`, `rag_backend/README.md:742-761`).
- **Dates:** "today" is the Manila date (Asia/Manila, UTC+8) (`rag_backend/services/local_time.py`).
- **Critical path:** comes from the CPM forward and backward pass (total float = 0) when the file has predecessors (`pert_cpm.py:36-37, 166-169`, `schedule_build.py:204-224`). Without predecessors, float and the critical path are not available.

---

## 4. Weather thresholds and flagged activities

### 4.1 Weather notes (project page, for the manager and site engineer)

Source: `rag_backend/services/weather_advisory.py` (thresholds at the top, `_heavy_rain`, `weather_advisories`). Each day of the 7-day Open-Meteo
forecast is checked. A day gets at most one rain/storm note, plus wind and heat notes.

| Note | Rule |
|---|---|
| Thunderstorm | weather code 95, 96 or 99 |
| Heavy rain | PAGASA hourly rule: any forecast hour in 07:00–17:00 Asia/Manila with ≥ 7.5 mm (Open-Meteo hourly `precipitation`, `weather_service.py` `_work_hours_rain`); daily rain ≥ 20 mm only when some working hour has no hourly value |
| Rain likely | precipitation probability ≥ 70 % |
| Strong wind | max wind ≥ 40 km/h |
| Hot day | max temperature ≥ 35 °C |

### 4.2 Severe-weather dashboard alerts (PAGASA-style)

Source: `rag_backend/services/project_alerts.py:31-37`.

- **Storm** (`weather_storm`), any of:
  - sustained wind ≥ 62 km/h;
  - gusts ≥ 89 km/h;
  - rain ≥ 50 mm in the day;
  - a thunderstorm code with rain ≥ 20 mm or gusts ≥ 62 km/h.
- **Heat** (`weather_heat`): feels-like high ≥ 42 °C, or high ≥ 38 °C when the forecast has no feels-like value.

### 4.3 How activities are flagged

Source: `activities_at_risk`, `weather_advisory.py:125-165`.

- For each day with a note, the system lists the activities planned that day (planned start ≤ day ≤ planned finish) that are not complete and are either:
  - **outdoor or mixed**, from the file's `work_setting`;
  - **likely outdoor**, inferred from the description when the file gives no setting; or
  - **on the critical path** (`is_critical`).
- Critical activities are listed first.
- **Outdoor keywords** (regex `OUTDOOR_WORDS`, `weather_advisory.py:87-95`): clearing, grubbing, excavat\*, earthwork(s), embankment, backfill\*, gravel, aggregate, grading, compaction, concret\*, formwork(s), reinforc\*, rebar(s), footing(s), foundation(s), column(s), beam(s), slab(s), roof\*, gutter(s), fascia(e), flashing, fenc\*, gate(s), paving, pavement(s), road\*, sidewalk(s), curb(s), drainage, canal(s), culvert(s), catch basin(s), septic, cistern(s), water tank(s), landscap\*, trees, softscape, hardscape, demoli\*, removal of structures, scaffold\*, exterior, facade, cladding, site development, steel/metal structure(s), structural steel, waterproof\*, perimeter, billboard, transformer(s), power house, pump house.
- **Excluded words** (`NOT_SITE_WORK`, `weather_advisory.py:98`): rental, permit(s), licence/license(s), insurance, mobilisation/mobilization. A description with any of these is never "likely outdoor".
- Wording is decision support only ("Consider …"). Nothing stops or reschedules work (`weather_advisory.py:3-4`).

---

## 5. Confidence thresholds and approval roles

| Threshold | Value | Effect | File |
|---|---|---|---|
| Extraction review threshold | **0.80** | Values below it are highlighted and **block verification** until they are corrected or confirmed | `logbook_extraction.py:85`, `src/lib/forms/extracted.ts:9`, `values_needing_review` at `logbook_extraction.py:832-867` |
| Flagged confidence | **0.30** | Cap given to a value that failed a check (date mismatch, not a whole number, read twice, …) | `logbook_extraction.py:87` |
| Line-match threshold | **0.75** | ≥ 0.75: **proposed**; < 0.75: **needs review**; no code: **unmatched** | `logbook_matching.py:38, 128-132` |

- Both confidences are the **model's self-rated confidence**, not a measured accuracy (`logbook_extraction.py:81-84`, `logbook_matching.py:36-37`).
- Matching settings (`logbook_matching.py:46-48`):
  - batches of **4 lines** per call;
  - each line is sent with a word-overlap **shortlist of 10** activities.
- Matching checks (`validate_matches`, `logbook_matching.py:262-300`):
  - codes not in the schedule are dropped;
  - a status hint is kept only if the line's own words state it.
- **Who approves line matches:** the **site engineer** who is a member of the project.
  - `PROGRESS_EDITOR_ROLES = (SITE_ENGINEER,)` (`roles.py:133`, enforced at `routes.py:3392`).
  - The site engineer approves, changes or rejects each line; **Approve all proposed** approves the proposed lines in one commit.
  - Only approved links count toward progress.
- **Who uploads and verifies logbooks:** the site engineer (`LOGBOOK_UPLOADER_ROLES`, `LOGBOOK_EDITOR_ROLES`, `roles.py:123-125`).
- Managers can view logbooks (`LOGBOOK_VIEWER_ROLES`, `roles.py:128`). Contractors cannot see logbooks.

---

## 6. Memoranda, grounding and retrieval

### 6.1 Memo types

Sources: `roles.py:79-94`, `dss_documents.py:90-101`. Only the **manager** generates, edits and
sends memoranda (`DSS_EDITOR_ROLES`, `roles.py:77-78`).

**Daily Memo** (for the date of a verified logbook), nine types:

1. Daily Site Report / Daily Accomplishment Report
2. Daily Manpower Report
3. Daily Equipment Report
4. Daily Materials Report / Delivery Memo (manager's notes **required**)
5. Daily Safety Report / Toolbox Meeting Memo (notes optional)
6. Daily Weather Report
7. Site Instruction Memo
8. Daily Quality / Inspection Memo (notes **required**)
9. Incident / Non-Conformance Memo (notes optional)

**Catch-up Plan Memorandum:** offered when an activity is behind.

### 6.2 Grounding rules (the prompt)

- Facts are numbered (`P`, `C`, `L`, `M`, `A`, `J`, `N1`, …), and the prompt states which data is **not** available (`facts_prompt`, `dss_documents.py:582-588`).
- Prompt rules (`_RULES`, `dss_documents.py:114-121`):
  - use only the numbered facts and no general knowledge;
  - never invent values;
  - every item lists its `basis` fact IDs;
  - copy numbers exactly;
  - use decision-support wording ("consider", "review");
  - never say work is stopped, cancelled or rescheduled;
  - put missing data in `limitations`, without numbers.
- The AI writes only **one section** per Daily Memo type, at most **6 items** (`dss_documents.py:78`). The backend writes the other sections from the facts.
- **Catch-up Plan** (`dss_documents.py:80-85, 186-193`):
  - measures for the **5 most urgent** behind activities only (late critical first, then the largest slippage);
  - one sentence of at most 30 words each;
  - at most 2 limitations;
  - output capped at **1,024 tokens**.
  - All rates, remaining days and amounts are computed in code (`catch_up_row`, `dss_documents.py:460-475`).
  - The remaining (non-target) behind activities still appear in the table.
- Types 4 and 8 must be written **only** from the notes, and every item must cite `N1` (`daily_memos.py:248-249`).

### 6.3 Refusals and rejection (the "silent check")

**Before any AI call**, the request is refused with 422 when (`daily_memos.py:122-137`):
- there is no verified logbook for the date;
- type 4 or 8 has no notes;
- type 5 or 9 has neither concerns nor notes;
- type 2, 3 or 6 has an empty manpower, equipment or weather section.

**After the AI call**, the whole letter is rejected if any item (`check_text`, `dss_documents.py:514-528`):
- is empty;
- cites no fact;
- cites an unknown fact ID;
- uses a number that is not in its cited facts. Whole numbers 0–10 are allowed (`_FREE_NUMBERS`, line 87).

The letter is also rejected if:
- a limitation contains a value (`check_limitation`, `dss_documents.py:531-536`);
- a catch-up measure is for a non-target activity, or does not cite that activity's `C` fact (`dss_documents.py:833-843`);
- a notes-only item does not cite `N1`.

How a rejection is handled (`dss_documents.py:677-678, 845-846`):
- The manager sees only "The letter could not be created. Try again." (`dss_documents.py:105`).
- The reason is logged.
- Fact IDs are removed from the letter, and `cited_body`, `facts` and `content` are kept in `dss_documents` for audit only.

### 6.4 RAG retrieval steps

Source: `rag_backend/services/project_retriever.py`, a LangChain `BaseRetriever`.

1. **Indexing** (`project_index.py:213-257`):
   - Project data is turned into short text records (`project_records.py`).
   - Only new or changed records (compared by text hash) are embedded with `gemini-embedding-001`, in batches of 100, with a 60 s pause between batches (`project_index.py:64`, `settings.py:31`).
   - Records are upserted into Qdrant.
   - Indexing runs in the background after each data change. Progress records are refreshed once a day before a retrieval.
2. **Access scope** is applied **inside** every Qdrant query (`RecordScope.for_user`, `project_retriever.py:94-124`):
   - manager: every project;
   - site engineer: member projects;
   - contractor: member projects, with no logbook or line_match records;
   - admin and pending: nothing.
3. **Required records**, by exact metadata filters (scroll, no embedding):
   - Daily Site Report and Site Instruction (`for_daily_memorandum`, `project_retriever.py:260-282`): that date's logbook and approved matches, project progress, progress of the activities worked on that day and of the behind ones, and the activities planned for the next **7** days.
   - Catch-up Plan (`for_catch_up_plan`, lines 284-): project progress, behind and late-critical activities with their progress, the latest **5** approved lines each, and their successors.
   - Types 2–6, 8 and 9: the date's logbook header record plus that type's section record (`project_retriever.py:334-358`).
4. **Similar records** (Daily Site Report and Site Instruction only; the Catch-up Plan calls `with_similar=False`, `routes.py:2184`). For each behind activity, at most 10 queried (`project_retriever.py:232-256`):
   1. Gemini embeds the query "code + description".
   2. Qdrant returns the top `search_k = 20` within the scope filter, dated up to the memo date (`project_retriever.py:176, 190-197`).
   3. Cohere `rerank-v3.5` reranks them.
   4. The top **3** per activity are kept, **10** at most in total. Records already in the required set are excluded (`project_retriever.py:71-73`).
   5. If Gemini or Cohere fails, the similar part stops and the required records are still used.
5. **Facts are built** from the documents, and progress is **recomputed in code** as of the memo date (P facts) (`dss_documents.py:617-630`, `routes.py:2169-2191`).
6. **One forced-schema Gemini call**, then the silent check (6.3), then the letter is rendered.

---

## 7. Features that do and do not exist

| Feature | Exists? | Evidence |
|---|---|---|
| Image preprocessing (deskew, grayscale, thresholding, OpenCV/Pillow) | **No.** The scan is sent to Gemini unchanged ("Images are sent as they are; a PDF as a PDF") | `logbook_extraction.py:359`; no image library in `requirements.txt` |
| RAG Q&A / chat | **No.** No ask/chat/query endpoint exists. `GeminiChatService.answer_question` is still defined, but nothing calls it (dead code); `get_llm_service()` is never used as a dependency. The document Q&A workspace was removed (migration 0023) | `llm_service.py:194-240`, `routes.py:361-363`; endpoint list in `routes.py` |
| SMS notifications | **No** | no SMS library or endpoint |
| Push notifications (web push / FCM) | **No.** Notifications are in-app only: the contractor's Notifications list (`contractor_notifications`) and the dashboard Alerts, both loaded when a page opens | `routes.py` `/notifications`, `/alerts` |
| Email sending | **No.** `ECO_OFFICIAL_EMAIL` is only printed in the letter signature | `settings.py:47`, `dss_documents.py:350` |
| Mobile app | **No.** It is a web app only (Next.js); there is no React Native, Capacitor or PWA manifest | `package.json` |

---

## 8. Tech stack

### Frontend (`package.json`)
- **Next.js 16.3.5** (App Router; the installed version is 16.3.5 in `node_modules/next/package.json`; the range is `^16.3.5`), with Turbopack (`next.config.ts`)
- **React 19.2.6**, React DOM 19.2.6
- **TypeScript 5.9.3**
- **Tailwind CSS 4.1.17** (`@tailwindcss/postcss` 4.1.17), PostCSS 8.5.8
- **Leaflet 1.9.4** and **react-leaflet 5.0.0**, with OpenStreetMap tiles
- **pdfjs-dist 6.4.299** (PERT-CPM PDF viewer)
- **ExcelJS 4.4.0** and **JSZip 3.10.2** (PERT-CPM Excel view, server side only)
- ESLint 9.39.4, eslint-config-next 16.2.6
- Node.js ≥ 22.18; tests use the built-in `node --test`

### Backend (`requirements.txt`, `.python-version`, `Dockerfile`)
- **Python 3.12** (`python:3.12-slim` image)
- **FastAPI 0.116.1**, Uvicorn 0.34.0, python-multipart 0.0.20
- Pydantic 2.9.2, pydantic-settings 2.5.2
- **SQLAlchemy 2.0.35** (async), asyncpg 0.30.0, **Alembic 1.14.1**
- **LangChain**: langchain-core 0.3.49, langchain-google-genai 2.1.2
- **qdrant-client 1.12.1**, **cohere 5.11.4**, httpx 0.28.1, openpyxl 3.1.5
- Tests: pytest 8.3.5, pytest-asyncio 0.25.3, aiosqlite 0.20.0 (in-memory SQLite)

### Databases and storage (`docker-compose.yml`)
- **PostgreSQL 16** (`postgres:16-alpine`), volume `postgres_data`
- **Qdrant v1.12.5** (`qdrant/qdrant:v1.12.5`), volume `qdrant_data`
- **File storage:** the local filesystem at `DOCUMENT_STORAGE_DIR` (`/app/storage/documents` in Docker, volume `document_files`). Original PERT-CPM files and logbook scans are stored unchanged (`settings.py:106-107`, `document_storage.py`).
- Upload limits: 50 MB by default (`MAX_UPLOAD_SIZE_MB`); logbook scans ≤ 18 MB (`logbook_extraction.py:286`).

### Docker and hosting
- `docker-compose.yml` runs three services: `postgres`, `qdrant` and `backend`. The **Next.js frontend is not in Docker**; it runs on the host with `next dev` / `next build && next start`, and calls the backend through `BACKEND_API_URL` (`.env.example:108`).
- All published ports are bound to **127.0.0.1 only** (8000, 5432, 6333). The comment in the file describes it as a "Local / internal deployment".
- The backend container runs `alembic upgrade head` and then Uvicorn on port 8000, as the non-root user `appuser` (uid 10001) (`Dockerfile`).
- **No cloud hosting configuration** exists: no Vercel, Netlify, Render, Fly, Procfile or CI workflow files.
- Security settings: an `X-API-Key` shared between Next.js and the backend; signed sessions of 12 h; lockout after 5 wrong passwords for 30 s; rate limits of 10 sign-ins per minute per IP and 300 API calls per minute per user; audit log kept 365 days (`settings.py:78-91`).

---

## 9. Where the README and the code disagree (the code is followed above)

1. **Catch-up Plan retrieval:** the README's quota table (`README.md:1066-1069`) says the Catch-up Plan uses up to 10 embeddings and 10 reranks. The code calls `for_catch_up_plan(..., with_similar=False)` (`routes.py:2184`), so it uses **no** embedding or rerank calls. Only the Daily Site Report and the Site Instruction Memo use the similar search.
2. **Number of catch-up activities:** the README (`README.md:997`) says "the **10 most urgent** behind activities". The code says `MAX_MEASURE_ACTIVITIES = 5` (`dss_documents.py:82`).
3. **Logbook reading timeout:** the README (`README.md:500`) says 180 s. The code gives the primary model 90 s and the fallback up to 150 s, within a 280 s total budget (`logbook_extraction.py:295-298`).
4. **Old docstring in `logbook_ocr.py:1-13`:** it describes the structuring LLM as Groq. The default provider is now Gemini (`settings.py:64`).
