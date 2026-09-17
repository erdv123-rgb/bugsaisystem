# Document-based RAG Backend (Python)

Production-style backend implementation for a document ingestion and query pipeline using:

- LlamaParse (OCR/parsing to Markdown)
- Gemini Embeddings (multilingual-ready vectorization)
- Qdrant (vector storage + payload filtering)
- Cohere Rerank v3.x (context reranking)
- Gemini 1.5 Flash (final grounded answer generation)
- PostgreSQL (document metadata logging)

## Folder Structure

```text
rag_backend/
  api/
    routes.py
    schemas.py
  config/
    settings.py
  database/
    init_db.py
    models.py
    postgres.py
    repositories.py
  services/
    embedding_service.py
    ingestion_service.py
    llm_service.py
    parser_service.py
    rag_service.py
    rerank_service.py
    vector_store_service.py
  main.py
  .env.example
```

## Quick Start

1. Copy and configure env values:

```bash
cp .env.example .env
```

2. Start infrastructure + backend:

```bash
docker compose up --build
```

The backend applies Alembic migrations before starting. PostgreSQL is the single
metadata database; the Next.js frontend communicates with the backend API and
does not open its own database connection.

For local frontend development, install dependencies and run Next.js separately:

```bash
npm install
npm run dev
```

Set `NEXT_PUBLIC_API_URL` to the backend URL and keep `CORS_ORIGINS` limited to
the frontend origins that should be allowed. `NEXT_PUBLIC_API_KEY` must match
`API_KEY` when API-key authentication is enabled.

3. API endpoints:

- `POST /api/v1/documents/ingest` (multipart form)
  - fields: `user_id`, `file`
- `POST /api/v1/query` (json)
  - body: `{ "query": "...", "user_id": "...", "file_id": "optional-uuid" }`

## Multi-tenancy Enforcement

Qdrant retrieval uses strict payload filters with:

- `user_id` (always required)
- `file_id` (optional but enforced when provided)

Only vectors matching those payload values are eligible for retrieval.

## Validation

```bash
py -3 -m pytest
npm run typecheck
npm run lint
```
