# Context Harbor

A lightweight RAG console for Gemini File Search. Organize collections, upload documents, and ask questions over your private knowledge.

## Requirements
- Python 3.11+
- A Gemini API key
- Docker Desktop (optional, for containerized run)

## Get a Google API Key
- Create a Gemini API key in Google AI Studio: [Get a Gemini API key](https://aistudio.google.com/app/apikey)

## Install Docker Desktop
- Download Docker Desktop: [Docker Desktop downloads](https://www.docker.com/products/docker-desktop/)

## Configuration
1. Copy the example env file and set your key:
   ```bash
   cp .env.example .env
   ```
2. Update `GOOGLE_API_KEY` in `.env`.

Optional env vars in `.env`:
- `GEMINI_MODEL` (default: `gemini-2.5-flash`)
- `DEFAULT_COLLECTION` (default: `general-knowledge`)
- `INGEST_DIR` (default: `ingest`)
- `HOST` (default: `0.0.0.0`)
- `PORT` (default: `8000`)

## Run with Docker (recommended)
```bash
docker compose up --build
```
Open `http://localhost:8000`.

## Run locally (venv)
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn src.app:app --host 0.0.0.0 --port 8000 --reload
```
Open `http://localhost:8000`.

## Notes
- Uploaded files are stored under `INGEST_DIR` (default: `ingest/`).
