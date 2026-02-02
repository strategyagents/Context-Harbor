FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=off \
    PIP_DISABLE_PIP_VERSION_CHECK=on \
    PIP_DEFAULT_TIMEOUT=100

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src
COPY static ./static
COPY .env.example ./.env.example

EXPOSE 8000

CMD ["sh", "-c", "mkdir -p ${INGEST_DIR:-ingest} && uvicorn src.app:app --host ${HOST:-0.0.0.0} --port ${PORT:-8000}"]
