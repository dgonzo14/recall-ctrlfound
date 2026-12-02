"""FastAPI starts immediately; /health reports whether search is actually usable."""

import asyncio
from concurrent.futures import Future
from contextlib import asynccontextmanager, suppress
from hashlib import sha256
import logging
from time import monotonic
from typing import Annotated
from uuid import uuid4

from confluent_kafka import KafkaException, Producer
from fastapi import Depends, FastAPI, File, HTTPException, Path, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from .config import DOCUMENT_ID_PATTERN, INDEX_TOPIC, Settings
from .pdf_processing import PDFInputError, validate_pdf_header
from .reranking import RerankingError
from .schemas import DocumentList, DocumentStatus, IndexJob, IngestResponse, SearchRequest, SearchResponse
from .service import atomic_write, RecallService, safe_filename
from .vector_store import VectorStore

logger = logging.getLogger("recall")


def create_app(settings: Settings | None = None, *, service: RecallService | None = None) -> FastAPI:
    settings = settings or Settings()
    producer = None
    if settings.kafka_bootstrap_servers:
        producer = Producer({
            "bootstrap.servers": settings.kafka_bootstrap_servers,
            "acks": "all",
            "message.timeout.ms": 5000,
        })
    state = {"service": service, "phase": "ready" if service else "starting", "detail": "Starting Recall.",
             "kafka": "checking"}

    async def initialize() -> None:
        store = None
        try:
            settings.upload_dir.mkdir(parents=True, exist_ok=True)
            settings.model_cache.mkdir(parents=True, exist_ok=True)
            probe = settings.upload_dir / f".write-check-{uuid4().hex}"
            atomic_write(probe, b"ready")
            probe.unlink()
            store = VectorStore(settings)
            state.update(phase="waiting_for_qdrant", detail="Waiting for Qdrant.")
            for attempt in range(settings.startup_attempts):
                try:
                    await asyncio.to_thread(store.client.get_collections)
                    break
                except Exception:
                    if attempt + 1 == settings.startup_attempts:
                        raise RuntimeError("Qdrant is unavailable. Check QDRANT_URL and restart the API.")
                    await asyncio.sleep(settings.startup_retry_seconds)
            state.update(phase="loading_model", detail="Loading the local embedding model. The first run downloads model files.")
            # Import lazily so liveness and readiness are visible during the expensive load.
            def load_model():
                from .embeddings import Embedder
                return Embedder(settings)
            embedder = await asyncio.to_thread(load_model)
            await asyncio.to_thread(store.initialize, embedder.dimensions)
            state.update(service=RecallService(settings, embedder, store), phase="ready", detail="Search and PDF indexing are ready.")
        except Exception as exc:
            logger.exception("Recall initialization failed")
            detail = str(exc) if isinstance(exc, RuntimeError) else "Initialization failed. Check API logs, model download access, and writable data volumes; then restart the API."
            state.update(phase="error", detail=detail)
            if store is not None:
                store.client.close()

    async def monitor_kafka(client: Producer) -> None:
        while True:
            try:
                metadata = await asyncio.to_thread(client.list_topics, timeout=1)
                state["kafka"] = "ready" if metadata.brokers else "unavailable"
            except KafkaException:
                state["kafka"] = "unavailable"
            await asyncio.sleep(5)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = None if service is not None else asyncio.create_task(initialize())
        kafka_probe = asyncio.create_task(monitor_kafka(producer)) if producer is not None else None
        try:
            yield
        finally:
            if kafka_probe is not None:
                kafka_probe.cancel()
                with suppress(asyncio.CancelledError):
                    await kafka_probe
            if task is not None:
                # Finish any in-flight initialization before closing its client.
                await task
            if state["service"] is not None:
                state["service"].store.client.close()
            if producer is not None:
                # Give pending Kafka messages time to reach the broker before the API exits.
                await asyncio.to_thread(producer.flush, 5)

    app = FastAPI(title="Recall", description="Search your course notes by meaning.", version="0.1.0", lifespan=lifespan)

    def require_service() -> RecallService:
        if state["service"] is None:
            raise HTTPException(503, state["detail"])
        return state["service"]

    @app.exception_handler(PDFInputError)
    async def pdf_error(request, exc: PDFInputError):
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})

    @app.exception_handler(Exception)
    async def service_error(request, exc: Exception):
        logger.exception("Request failed: %s", request.url.path, exc_info=exc)
        return JSONResponse(status_code=503, content={"detail": "Processing could not complete. Check the API and Qdrant logs, then retry. No success was recorded."})

    @app.get("/health")
    def health():
        result = {"api": "running", "ready": False, "phase": state["phase"], "detail": state["detail"],
                  "model": settings.model_name, "ingestion": "kafka" if producer is not None else "synchronous",
                  "kafka_ingestion": producer is not None}
        if state["service"] is not None:
            try:
                state["service"].store.ping()
                detail = "Search is ready." if producer is not None else "Search and PDF indexing are ready."
                result.update(ready=True, phase="ready", detail=detail, qdrant="ready", embeddings="ready")
            except Exception:
                result.update(phase="degraded", detail="The API is running, but Qdrant is unavailable.", qdrant="unavailable", embeddings="ready")
        if producer is not None:
            result["kafka"] = state["kafka"]
            if result["ready"] and result["kafka"] == "unavailable":
                result["detail"] = "Search is ready. Kafka is unavailable for uploads."
        result["ingestion_ready"] = result["ready"] and (producer is None or result["kafka"] == "ready")
        return JSONResponse(status_code=200 if result["ready"] else 503, content=result)

    @app.post("/documents", response_model=IngestResponse, responses={202: {"description": "Indexing job queued"}})
    def upload_document(file: UploadFile = File(...), recall: RecallService = Depends(require_service)):
        try:
            if not (file.filename or "").lower().endswith(".pdf"):
                raise PDFInputError("Choose a PDF file with a .pdf extension.", 400)
            # Bound memory even if the caller omits Content-Length or lies about it.
            content = file.file.read(settings.max_upload_bytes + 1)
            if producer is None:
                return recall.ingest(content, file.filename)

            if len(content) > settings.max_upload_bytes:
                raise PDFInputError("The PDF exceeds the 25 MiB upload limit.", 413)
            validate_pdf_header(content)
            document_id = sha256(content).hexdigest()
            existing = recall.document_status(document_id)
            if existing is not None and existing.document is not None:
                return IngestResponse(document=existing.document, duplicate=True, message="Already indexed.")
            filename = safe_filename(file.filename)
            atomic_write(settings.upload_dir / f"{document_id}.pdf", content)

            job_id = uuid4()
            job = IndexJob(document_id=document_id, filename=filename, job_id=job_id, collection=settings.collection)
            delivery = Future()
            try:
                producer.produce(INDEX_TOPIC, key=document_id, value=job.model_dump_json(),
                                 on_delivery=lambda error, _: delivery.set_result(error))
                # produce() buffers locally. Poll for the acknowledgment for this upload.
                deadline = monotonic() + 6
                while not delivery.done():
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        raise TimeoutError("Kafka delivery was not confirmed.")
                    producer.poll(min(0.1, remaining))
                error = delivery.result()
                if error is not None:
                    raise KafkaException(error)
            except (KafkaException, BufferError, TimeoutError) as exc:
                logger.warning("Kafka delivery failed for %s: %s", document_id, exc)
                recall.record_unconfirmed_job(document_id, job_id)
                raise HTTPException(503, "The PDF was saved, but Kafka delivery could not be confirmed. Retry the upload.") from exc

            # Promote this attempt only after Kafka acknowledges it. Older failures belong to older attempts.
            recall.record_queued_job(document_id, job_id)
            return JSONResponse(status_code=202, content={"document_id": document_id, "filename": filename, "status": "queued"})
        finally:
            file.file.close()

    @app.get("/documents", response_model=DocumentList)
    def list_documents(recall: RecallService = Depends(require_service)):
        return recall.documents()

    @app.get("/documents/{document_id}", response_model=DocumentStatus)
    def get_document_status(document_id: Annotated[str, Path(pattern=DOCUMENT_ID_PATTERN)],
                            recall: RecallService = Depends(require_service)):
        status = recall.document_status(document_id, include_jobs=producer is not None)
        if status is None:
            raise HTTPException(404, "No indexing record matches this document ID in the current collection.")
        return status

    @app.get("/documents/{document_id}/file")
    def get_document_file(document_id: Annotated[str, Path(pattern=DOCUMENT_ID_PATTERN)],
                          recall: RecallService = Depends(require_service)):
        status = recall.document_status(document_id, include_jobs=False)
        if status is None or status.document is None:
            raise HTTPException(404, "No document matches this document ID in the current collection.")
        pdf_path = recall.settings.upload_dir / f"{document_id}.pdf"
        if not pdf_path.is_file():
            raise HTTPException(404, "The stored PDF file is missing.")
        return FileResponse(pdf_path, media_type="application/pdf")

    @app.post("/search", response_model=SearchResponse)
    def search(request: SearchRequest, recall: RecallService = Depends(require_service)):
        try:
            return recall.search(request)
        except RerankingError as exc:
            logger.exception("Reranking failed")
            raise HTTPException(503, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    return app


app = create_app()
