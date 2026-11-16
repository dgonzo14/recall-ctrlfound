"""One synchronous ingestion at a time, with durable files and idempotent points."""

from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
import re
import threading
from uuid import uuid4

from .config import Settings
from .pdf_processing import chunk_pages, extract_pages, PDFInputError
from .schemas import Document, DocumentList, IngestResponse, SearchRequest, SearchResponse
from .vector_store import VectorStore


def atomic_write(path: Path, content: bytes) -> None:
    temporary = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        with temporary.open("wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def safe_filename(filename: str) -> str:
    name = re.split(r"[/\\]", filename)[-1]
    name = "".join(char for char in name if char.isprintable()).strip()
    return (name or "document.pdf")[:255]


class RecallService:
    def __init__(self, settings: Settings, embedder, store: VectorStore):
        self.settings = settings
        self.embedder = embedder
        self.store = store
        self._ingestion_lock = threading.Lock()
        settings.upload_dir.mkdir(parents=True, exist_ok=True)
        # Collections have independent document catalogs, while original PDF bytes
        # can be shared. Switching to a new demo collection must show a fresh library.
        catalog_id = sha256(settings.collection.encode()).hexdigest()[:20]
        self.metadata_dir = settings.upload_dir / "indexes" / catalog_id
        self.metadata_dir.mkdir(parents=True, exist_ok=True)

    def ingest(self, content: bytes, filename: str) -> IngestResponse:
        if len(content) > self.settings.max_upload_bytes:
            raise PDFInputError("The PDF exceeds the 25 MiB upload limit.", 413)
        document_id = sha256(content).hexdigest()
        with self._ingestion_lock:
            manifest_path = self.metadata_dir / f"{document_id}.json"
            if manifest_path.exists():
                existing = Document.model_validate_json(manifest_path.read_text(encoding="utf-8"))
                if existing.pipeline_id == self.settings.pipeline_id and (
                    self.store.count(document_id) == existing.passage_count
                ):
                    return IngestResponse(document=existing, duplicate=True, message="Already indexed. No duplicate passages were created.")
                # Keep the canonical filename on retries or on uploads under another name.
                filename = existing.filename

            pages = extract_pages(content, self.settings.max_pages)
            passages = chunk_pages(
                pages, document_id, self.embedder.tokenizer,
                chunk_tokens=self.settings.chunk_tokens,
                overlap_tokens=self.settings.overlap_tokens,
                max_sequence_length=self.embedder.max_sequence_length,
                max_passages=self.settings.max_passages,
            )
            vectors = self.embedder.encode([passage.text for passage in passages])
            filename = safe_filename(filename)
            # Saving files and the manifest precedes publication. Failed batches stay hidden.
            atomic_write(self.settings.upload_dir / f"{document_id}.pdf", content)
            self.store.upsert(document_id, filename, passages, vectors)
            if self.store.count(document_id, ready=None) != len(passages):
                raise RuntimeError("Qdrant did not store every passage. Upload this PDF again to retry.")
            document = Document(
                document_id=document_id, filename=filename, page_count=len(pages),
                passage_count=len(passages), skipped_pages=[p.page_number for p in pages if not p.text],
                indexed_at=datetime.now(timezone.utc).isoformat(), pipeline_id=self.settings.pipeline_id,
            )
            atomic_write(manifest_path, document.model_dump_json(indent=2).encode("utf-8"))
            self.store.publish(document_id)
            if self.store.count(document_id) != len(passages):
                raise RuntimeError("Index publication was incomplete. Upload this PDF again to retry.")
            return IngestResponse(document=document, duplicate=False, message="Ready. All passages have been indexed.")

    def documents(self) -> DocumentList:
        documents = []
        for path in self.metadata_dir.glob("*.json"):
            document = Document.model_validate_json(path.read_text(encoding="utf-8"))
            if document.pipeline_id != self.settings.pipeline_id:
                continue
            if self.store.count(document.document_id) != document.passage_count:
                document.status = "needs_reupload"
            documents.append(document)
        documents.sort(key=lambda doc: doc.indexed_at, reverse=True)
        return DocumentList(documents=documents, passage_count=self.store.count())

    def search(self, request: SearchRequest) -> SearchResponse:
        self.embedder.validate_question(request.question)
        if not self.store.count(request.document_id):
            message = "No indexed passages were found for this document." if request.document_id else "Your index is empty. Upload a text-based PDF to get started."
            return SearchResponse(question=request.question, results=[], message=message)
        vector = self.embedder.encode([request.question])[0]
        results = self.store.search(vector, request.top_k, request.document_id)
        return SearchResponse(question=request.question, results=results, message="Retrieved source passages, ordered by cosine similarity.")
