from __future__ import annotations

import logging
import os
import re
import time
from typing import Dict, List, Optional
from urllib.parse import quote

from google import genai
from google.genai import types

from .config import settings


log = logging.getLogger(__name__)


class GeminiFileSearchClient:
    def __init__(self, api_key: str, model_name: str):
        self.model_name = model_name
        self.client = genai.Client(api_key=api_key)
        self.has_store_api = hasattr(self.client, "file_search_stores")

    # File Search "collections" map to file_search_stores
    def list_collections(self) -> List[Dict]:
        if self.has_store_api:
            try:
                stores = self.client.file_search_stores.list()
                if stores:
                    by_short: Dict[str, Dict] = {}
                    for s in stores:
                        info = self._store_to_dict(s)
                        key = info.get("short_name", info["id"]).lower()
                        existing = by_short.get(key)
                        if not existing:
                            by_short[key] = info
                        else:
                            # Always prefer the entry with a friendly label (display_name != short_name)
                            existing_is_raw = existing["label"] == existing["short_name"]
                            incoming_is_friendly = info["label"] != info["short_name"]
                            if incoming_is_friendly and (not incoming_is_friendly == existing_is_raw or existing_is_raw):
                                by_short[key] = info
                    return list(by_short.values())
            except Exception as exc:  # noqa: BLE001
                log.warning("Listing stores failed; falling back to default: %s", exc)
        ensured = self.ensure_collection(settings.default_collection)
        return [self._store_to_dict(ensured)]

    def ensure_collection(self, name: str) -> Dict:
        if self.has_store_api:
            try:
                stores = self.client.file_search_stores.list()
                for store in stores:
                    if store.display_name == name or store.name == name or store.name.endswith(f"/{name}"):
                        return self._store_to_dict(store)
                created = self.client.file_search_stores.create(config={"display_name": name})
                return self._store_to_dict(created)
            except Exception as exc:  # noqa: BLE001
                log.warning("Ensure store failed; falling back to default entry: %s", exc)
        return {"id": name, "label": name}

    def delete_collection(self, name: str) -> Dict:
        if self.has_store_api:
            try:
                stores = self.client.file_search_stores.list()
                for store in stores:
                    short_name = store.name.rsplit("/", 1)[-1]
                    if (
                        store.display_name == name
                        or store.name == name
                        or store.name.endswith(f"/{name}")
                        or short_name == name
                    ):
                        self.client.file_search_stores.delete(name=store.name)
                        return {"deleted": store.name, "display_name": getattr(store, "display_name", store.name)}
            except Exception as exc:  # noqa: BLE001
                log.warning("Delete store failed: %s", exc)
        return {"deleted": name}

    @staticmethod
    def _sanitize_filename_for_header(filename: str) -> str:
        """Sanitize filename for use in HTTP headers/API calls.
        
        Removes or replaces characters that can cause 'Illegal header value' errors.
        The Google API may use display_name in HTTP headers, so we need to ensure
        it's header-safe while keeping it readable.
        """
        # Get just the filename without path
        name = os.path.basename(filename)
        
        # Ensure we're working with a string, not bytes
        if isinstance(name, bytes):
            try:
                name = name.decode('utf-8', errors='replace')
            except Exception:
                name = name.decode('latin-1', errors='replace')
        
        # Remove control characters and other problematic bytes
        # This includes characters that can't be in HTTP headers
        sanitized = re.sub(r'[\x00-\x1f\x7f-\x9f]', '', name)
        
        # Strip leading/trailing whitespace (leading/trailing spaces can cause header issues)
        sanitized = sanitized.strip()
        
        # Remove any remaining problematic characters for HTTP headers
        # Keep alphanumeric, spaces, hyphens, underscores, dots, and parentheses
        # This should handle most filenames while being header-safe
        sanitized = re.sub(r'[^\w\s\-_\.\(\)]', '_', sanitized)
        
        # Collapse multiple spaces/underscores into single ones
        sanitized = re.sub(r'[\s_]+', ' ', sanitized)
        sanitized = sanitized.strip()
        
        # If the name is empty after sanitization, use a default
        if not sanitized:
            _, ext = os.path.splitext(name)
            sanitized = f"uploaded_file{ext}" if ext else "uploaded_file"
        
        # Ensure it's not too long (some systems have header length limits)
        if len(sanitized) > 200:
            name_part, ext = os.path.splitext(sanitized)
            sanitized = name_part[:195] + ext
        
        # Final check: ensure no leading/trailing spaces remain
        sanitized = sanitized.strip()
        
        return sanitized

    def sanitize_filename(self, filename: str) -> str:
        return self._sanitize_filename_for_header(filename)

    def upload_file_to_collection(self, file_path: str, collection_name: str) -> Dict:
        if self.has_store_api:
            store = self.ensure_collection(collection_name)
            try:
                # Sanitize the filename for use in the API
                original_filename = os.path.basename(file_path)
                sanitized_display_name = self._sanitize_filename_for_header(original_filename)
                
                operation = self.client.file_search_stores.upload_to_file_search_store(
                    file=file_path,
                    file_search_store_name=store["id"],
                    config={"display_name": sanitized_display_name},
                )
                operation = self._wait_for_operation(operation)
                if hasattr(operation, "response") and operation.response:
                    return {"name": operation.response.name, "display_name": operation.response.display_name}
            except Exception as exc:  # noqa: BLE001
                log.warning("Upload to store failed; returning local path only: %s", exc)
        return {"name": file_path, "display_name": os.path.basename(file_path)}

    def list_documents_in_collection(self, collection_name: str) -> List[Dict]:
        """List all documents/files in a collection."""
        if not self.has_store_api:
            return []
        
        try:
            store = self.ensure_collection(collection_name)
            store_id = store["id"]
            files: List[Dict] = []

            # Preferred: use the documents API for file search stores
            try:
                if hasattr(self.client.file_search_stores, "documents"):
                    docs = self.client.file_search_stores.documents.list(parent=store_id)
                    for doc in docs or []:
                        files.append(
                            {
                                "name": getattr(doc, "name", ""),
                                "display_name": getattr(doc, "display_name", ""),
                                "state": getattr(doc, "state", ""),
                                "mime_type": getattr(doc, "mime_type", ""),
                            }
                        )
            except Exception as e:
                log.debug(f"documents.list failed: {e}")

            # Fallback: try listing raw files if documents listing isn't available
            if not files and hasattr(self.client, "files"):
                try:
                    all_files = self.client.files.list()
                    for file_obj in all_files or []:
                        file_name = getattr(file_obj, "name", "")
                        display_name = getattr(file_obj, "display_name", "")
                        if display_name or file_name:
                            files.append(
                                {
                                    "name": file_name,
                                    "display_name": display_name or os.path.basename(file_name) if file_name else "Unknown",
                                    "uri": getattr(file_obj, "uri", ""),
                                }
                            )
                except Exception as e:
                    log.debug(f"Listing files via files API failed: {e}")

            for file_info in files:
                if file_info.get("name") and "/" in file_info["name"]:
                    file_info["short_name"] = file_info["name"].rsplit("/", 1)[-1]
                else:
                    file_info["short_name"] = file_info.get("display_name") or file_info.get("name", "Unknown")

            return files
        except Exception as exc:  # noqa: BLE001
            log.warning(f"Failed to list documents in collection {collection_name}: {exc}")
            return []

    def ask(self, prompt: str, collection_name: str) -> str:
        using_fallback = False
        if self.has_store_api:
            store = self.ensure_collection(collection_name)
            try:
                response = self.client.models.generate_content(
                    model=self.model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        tools=[
                            types.Tool(
                                file_search=types.FileSearch(
                                    file_search_store_names=[store["id"]]
                                )
                            )
                        ]
                    ),
                )
                text = getattr(response, "text", None)
                if text:
                    refs = self._extract_refs(response)
                    log.info(f"Extracted {len(refs)} references from response")
                    if not refs:
                        log.debug(f"Response structure: {type(response)}, has candidates: {hasattr(response, 'candidates')}, dir: {[x for x in dir(response) if not x.startswith('_')]}")
                    return {"text": text, "references": refs, "used_retrieval": True}
                return {"text": str(response), "references": [], "used_retrieval": True}
            except Exception as exc:  # noqa: BLE001
                log.warning("File search request failed; falling back to plain generation: %s", exc)
                using_fallback = True

        response = self.client.models.generate_content(
            model=self.model_name,
            contents=prompt,
        )
        text = getattr(response, "text", None)
        if text:
            prefix = "(File search unavailable; answering without retrieval.)\n\n" if using_fallback or not self.has_store_api else ""
            return {"text": f"{prefix}{text}", "references": [], "used_retrieval": False}
        return {"text": str(response), "references": [], "used_retrieval": False}

    def _wait_for_operation(self, operation, timeout: int = 300, interval: int = 5):
        elapsed = 0
        while not operation.done and elapsed < timeout:
            time.sleep(interval)
            elapsed += interval
            operation = self.client.operations.get(operation)
        if not operation.done:
            log.warning("Upload operation timed out after %ss", timeout)
        return operation

    @staticmethod
    def _store_to_dict(store) -> Dict:
        if isinstance(store, dict):
            store_id = store.get("id") or store.get("name") or store.get("display_name") or settings.default_collection
            short_name = (store.get("name") or "").rsplit("/", 1)[-1]
            display_name = store.get("display_name") or short_name
            display_name = display_name.replace("fileSearchStores/", "")
            return {
                "id": store_id,
                "label": display_name,
                "display_name": display_name,
                "short_name": short_name,
            }
        store_id = store.name
        short_name = store_id.rsplit("/", 1)[-1]
        display_name = getattr(store, "display_name", None)
        label = (display_name or short_name).replace("fileSearchStores/", "")
        return {"id": store_id, "label": label, "short_name": short_name, "display_name": label}

    @staticmethod
    def _extract_refs(response) -> List[str]:
        refs: set[str] = set()

        def val(obj, key):
            if obj is None:
                return None
            if isinstance(obj, dict):
                return obj.get(key)
            return getattr(obj, key, None)
        
        def to_dict(obj):
            """Convert various object types to dict"""
            if obj is None:
                return None
            if isinstance(obj, dict):
                return obj
            if hasattr(obj, "model_dump"):
                return obj.model_dump()
            if hasattr(obj, "to_dict"):
                return obj.to_dict()
            if hasattr(obj, "__dict__"):
                return obj.__dict__
            # Try protobuf message
            if hasattr(obj, "SerializeToString"):
                try:
                    import json
                    from google.protobuf.json_format import MessageToDict
                    return MessageToDict(obj)
                except Exception:
                    pass
            return None

        def short_text(text: Optional[str], limit: int = 140) -> Optional[str]:
            if not text:
                return None
            text = str(text).strip()
            if not text:
                return None
            return text if len(text) <= limit else f"{text[:limit].rstrip()}…"

        def add_ref(value: Optional[str]) -> None:
            if not value:
                return
            cleaned = str(value).strip()
            if cleaned:
                refs.add(cleaned)

        def add_citations(citations) -> None:
            for cit in citations or []:
                for key in ("title", "uri", "source", "reference"):
                    add_ref(val(cit, key))

        def chunk_label(chunk) -> Optional[str]:
            rc = val(chunk, "retrieved_context")
            if rc:
                title = val(rc, "title") or val(rc, "uri")
                doc_name = val(rc, "document_name")
                if isinstance(doc_name, str) and "/" in doc_name:
                    doc_name = doc_name.rsplit("/", 1)[-1]
                snippet = short_text(val(rc, "text"))
                label = title or doc_name
                if label and snippet and snippet != label:
                    return f"{label}: {snippet}"
                return label or snippet
            web = val(chunk, "web")
            if web:
                return val(web, "title") or val(web, "uri")
            return None

        # Try to get candidates from response - handle different response types
        candidates = []
        try:
            # Direct attribute access (most common)
            if hasattr(response, "candidates"):
                candidates = getattr(response, "candidates", []) or []
            # Try as dict
            elif isinstance(response, dict):
                candidates = response.get("candidates", []) or []
            else:
                # Try converting to dict first
                response_dict = to_dict(response)
                if response_dict:
                    candidates = response_dict.get("candidates", []) or []
            
            # If still no candidates, try accessing nested response
            if not candidates:
                # Some SDKs nest the response in a 'response' attribute
                nested_response = val(response, "response")
                if nested_response:
                    if hasattr(nested_response, "candidates"):
                        candidates = getattr(nested_response, "candidates", []) or []
                    elif isinstance(nested_response, dict):
                        candidates = nested_response.get("candidates", []) or []
                    else:
                        nested_dict = to_dict(nested_response)
                        if nested_dict:
                            candidates = nested_dict.get("candidates", []) or []
        except Exception as e:
            log.debug(f"Error accessing candidates: {e}")
        
        if not candidates:
            # Try to inspect response structure for debugging
            if hasattr(response, "__dict__"):
                attrs = [k for k in dir(response) if not k.startswith("_")]
                log.debug(f"No candidates found. Response type: {type(response)}, attributes: {attrs[:10]}")
            # Also try accessing response directly if it's iterable
            try:
                if hasattr(response, "__iter__") and not isinstance(response, (str, bytes)):
                    # Some SDKs return the response as an iterable
                    response_list = list(response) if not isinstance(response, list) else response
                    if response_list and len(response_list) > 0:
                        candidates = response_list
            except Exception:
                pass

        # Process candidates
        for candidate in candidates:
            try:
                cm = val(candidate, "citation_metadata")
                if cm:
                    add_citations(val(cm, "citations"))
                
                gm = val(candidate, "grounding_metadata")
                if gm:
                    chunks = val(gm, "grounding_chunks") or []
                    supports = val(gm, "grounding_supports") or []
                    supported_indices = {
                        idx
                        for support in supports or []
                        for idx in (val(support, "grounding_chunk_indices") or [])
                        if isinstance(idx, int)
                    }
                    if supported_indices:
                        for idx in supported_indices:
                            if 0 <= idx < len(chunks):
                                add_ref(chunk_label(chunks[idx]))
                    else:
                        # If no supported indices, add all chunks
                        for chunk in chunks:
                            add_ref(chunk_label(chunk))
            except Exception as e:
                log.debug(f"Error processing candidate: {e}")

        # Try to get top-level citation_metadata
        try:
            cm_top = None
            if hasattr(response, "citation_metadata"):
                cm_top = getattr(response, "citation_metadata", None)
            elif isinstance(response, dict):
                cm_top = response.get("citation_metadata")
            else:
                response_dict = to_dict(response)
                if response_dict:
                    cm_top = response_dict.get("citation_metadata")
            
            if cm_top:
                citations = val(cm_top, "citations")
                if citations:
                    add_citations(citations)
        except Exception as e:
            log.debug(f"Error accessing top-level citation_metadata: {e}")
        
        if not refs:
            log.debug(f"No references extracted. Response type: {type(response)}")

        return sorted(refs)


def build_client() -> GeminiFileSearchClient:
    settings.validate()
    return GeminiFileSearchClient(api_key=settings.api_key, model_name=settings.model)
