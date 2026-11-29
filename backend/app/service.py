"""One synchronous ingestion at a time, with durable files and idempotent points."""

from datetime import datetime, timezone
from hashlib import sha256
import logging
import os
from pathlib import Path
import re
import threading
from uuid import UUID, uuid4

from .config import Settings
from .pdf_processing import chunk_pages, extract_pages, PDFInputError
from .reranking import PassageReranker
from .schemas import Document, DocumentList, DocumentStatus, IngestResponse, SearchRequest, SearchResponse
from .vector_store import VectorStore

logger = logging.getLogger("recall.service")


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
        self.reranker = PassageReranker(settings.model_cache)
        self._ingestion_lock = threading.Lock()
        settings.upload_dir.mkdir(parents=True, exist_ok=True)
        # Collections have independent document catalogs, while original PDF bytes
        # can be shared. Switching to a new demo collection must show a fresh library.
        catalog_id = sha256(settings.collection.encode()).hexdigest()[:20]
        self.metadata_dir = settings.upload_dir / "indexes" / catalog_id
        self.metadata_dir.mkdir(parents=True, exist_ok=True)
        self.failure_dir = self.metadata_dir / "failures" / settings.pipeline_id
        self.queued_dir = self.metadata_dir / "queued" / settings.pipeline_id
        self.unconfirmed_dir = self.metadata_dir / "unconfirmed" / settings.pipeline_id

    def _is_ready(self, document: Document) -> bool:
        return (document.pipeline_id == self.settings.pipeline_id
                and self.store.count(document.document_id) == document.passage_count)

    def _failure_path(self, document_id: str, job_id: UUID | None) -> Path:
        suffix = f"-{job_id.hex}" if job_id is not None else ""
        return self.failure_dir / f"{document_id}{suffix}.txt"

    @staticmethod
    def _read_job_receipt(path: Path) -> str | None:
        try:
            return path.read_text(encoding="ascii")
        except FileNotFoundError:
            return None

    def record_unconfirmed_job(self, document_id: str, job_id: UUID) -> None:
        self.unconfirmed_dir.mkdir(parents=True, exist_ok=True)
        atomic_write(self.unconfirmed_dir / f"{document_id}.txt", job_id.hex.encode("ascii"))

    def record_queued_job(self, document_id: str, job_id: UUID) -> None:
        path = self.queued_dir / f"{document_id}.txt"
        previous = self._read_job_receipt(path)
        self.queued_dir.mkdir(parents=True, exist_ok=True)
        atomic_write(path, job_id.hex.encode("ascii"))
        if previous != job_id.hex:
            try:
                self._failure_path(document_id, UUID(previous) if previous else None).unlink(missing_ok=True)
            except OSError:
                logger.warning("Could not remove a superseded failure for %s", document_id, exc_info=True)

    def record_indexing_failure(self, document_id: str, message: str, *, job_id: UUID | None = None) -> None:
        self.failure_dir.mkdir(parents=True, exist_ok=True)
        atomic_write(self._failure_path(document_id, job_id), message.encode("utf-8"))

    def _clear_job_status(self, document_id: str) -> None:
        try:
            (self.queued_dir / f"{document_id}.txt").unlink(missing_ok=True)
            (self.unconfirmed_dir / f"{document_id}.txt").unlink(missing_ok=True)
            self._failure_path(document_id, None).unlink(missing_ok=True)
            for failure in self.failure_dir.glob(f"{document_id}-*.txt"):
                failure.unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not clear completed job status for %s", document_id, exc_info=True)

    def document_status(self, document_id: str, *, include_jobs: bool = True) -> DocumentStatus | None:
        # Read receipts before checking readiness so cleanup cannot hide a just-completed job.
        queued = None
        receipt = None
        if include_jobs:
            filename = f"{document_id}.txt"
            unconfirmed = self._read_job_receipt(self.unconfirmed_dir / filename)
            # Read the acknowledged receipt last so it keeps priority during concurrent uploads.
            queued = self._read_job_receipt(self.queued_dir / filename)
            receipt = unconfirmed if not queued and unconfirmed is not None else queued
        manifest_path = self.metadata_dir / f"{document_id}.json"
        if manifest_path.exists():
            document = Document.model_validate_json(manifest_path.read_bytes())
            if self._is_ready(document):
                if receipt is not None:
                    self._clear_job_status(document_id)
                return DocumentStatus(status="ready", document=document)
        if not include_jobs:
            return None
        if receipt != "":  # Legacy empty receipts have no job ID to match.
            job_id = UUID(receipt) if receipt else None
            try:
                message = self._failure_path(document_id, job_id).read_text(encoding="utf-8")
            except FileNotFoundError:
                pass
            else:
                return DocumentStatus(status="failed", message=message)
        if queued:
            return DocumentStatus(status="pending")
        if receipt is not None:
            return DocumentStatus(status="unconfirmed", message="PDF saved. Kafka delivery has not been confirmed.")
        return None

    def ingest(self, content: bytes, filename: str, *, pdf_already_saved: bool = False) -> IngestResponse:
        if len(content) > self.settings.max_upload_bytes:
            raise PDFInputError("The PDF exceeds the 25 MiB upload limit.", 413)
        document_id = sha256(content).hexdigest()
        with self._ingestion_lock:
            manifest_path = self.metadata_dir / f"{document_id}.json"
            if manifest_path.exists():
                existing = Document.model_validate_json(manifest_path.read_text(encoding="utf-8"))
                if self._is_ready(existing):
                    self._clear_job_status(document_id)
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
            if not pdf_already_saved:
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
            self._clear_job_status(document_id)
            return IngestResponse(document=document, duplicate=False, message="Ready. All passages have been indexed.")

    def documents(self) -> DocumentList:
        documents = []
        for path in self.metadata_dir.glob("*.json"):
            document = Document.model_validate_json(path.read_text(encoding="utf-8"))
            if document.pipeline_id != self.settings.pipeline_id:
                continue
            if not self._is_ready(document):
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
        limit = max(5, request.top_k) if request.rerank else request.top_k
        results = self.store.search(vector, limit, request.document_id)
        message = "Retrieved source passages, ordered by cosine similarity."
        if request.rerank:
            results = self.reranker.rank(request.question, results)[:request.top_k]
            message = "Retrieved source passages, ordered by MiniLM-L2 reranker relevance."
        return SearchResponse(question=request.question, results=results, message=message)
