import logging
from pathlib import Path
from pydantic import BaseModel

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from typing import List

from .config import settings
from .gemini_client import build_client


logging.basicConfig(level=logging.INFO)
log = logging.getLogger("file-search-app")

app = FastAPI(title="Gemini File Search UI", version="0.1.0")
app.mount("/static", StaticFiles(directory="static"), name="static")

client = build_client()


class AskRequest(BaseModel):
    collection: str
    question: str


@app.get("/", response_class=HTMLResponse)
def serve_index() -> HTMLResponse:
    index_path = Path("static/index.html")
    return HTMLResponse(index_path.read_text(encoding="utf-8"))


@app.get("/api/collections")
def get_collections():
    return {"collections": client.list_collections()}


@app.post("/api/collections")
def create_collection(name: str = Form(...)):
    created = client.ensure_collection(name)
    return {"collection": created}

@app.delete("/api/collections/{collection_id:path}")
def delete_collection(collection_id: str):
    deleted = client.delete_collection(collection_id)
    return {"deleted": deleted}


@app.get("/api/collections/{collection_id:path}/documents")
def get_collection_documents(collection_id: str):
    """Get list of documents in a collection."""
    try:
        documents = client.list_documents_in_collection(collection_id)
        return {"documents": documents, "collection": collection_id}
    except Exception as exc:  # noqa: BLE001
        log.exception("Failed to list documents")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/upload")
async def upload_document(collection: str = Form(...), files: List[UploadFile] = File(...)):
    try:
        if not files:
            raise ValueError("No files provided")
        client.ensure_collection(collection)
        ingested = []
        for file in files:
            safe_name = client.sanitize_filename(Path(file.filename).name)
            dest = Path(settings.ingest_dir) / safe_name
            dest.parent.mkdir(parents=True, exist_ok=True)
            content = await file.read()
            dest.write_bytes(content)
            uploaded = client.upload_file_to_collection(str(dest), collection)
            ingested.append(uploaded)

        return {"message": "uploaded", "files": ingested, "collection": collection}
    except Exception as exc:  # noqa: BLE001
        log.exception("Upload failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/ask")
async def ask_question(payload: AskRequest):
    try:
        result = client.ask(payload.question, payload.collection)
        return {"answer": result.get("text"), "references": result.get("references", [])}
    except Exception as exc:  # noqa: BLE001
        log.exception("Question failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.exception_handler(ValueError)
def value_error_handler(_, exc: ValueError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})
