FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Production dependencies only (test tools are in requirements-dev.txt).
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
	 pip install --no-input --progress-bar off --timeout 300 --retries 10 \
	 -i https://pypi.org/simple -r requirements.txt

COPY . .

# Run as an unprivileged user. The code stays root-owned (read-only for the app);
# temporary upload files go to /tmp, which every user can write to. Original project
# files (PERT-CPM uploads) go to /app/storage, the only directory the app may write to
# (the document_files volume in docker-compose.yml).
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/storage/documents \
    && chown -R appuser /app/storage
USER appuser

EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && uvicorn rag_backend.main:app --host 0.0.0.0 --port 8000"]
