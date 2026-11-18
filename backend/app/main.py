"""FastAPI starts immediately; /health reports whether search is actually usable."""

import asyncio
from contextlib import asynccontextmanager
import logging
from uuid import uuid4

from confluent_kafka import Producer
from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse

from .config import Settings
from .pdf_processing import PDFInputError
from .schemas import DocumentList, IngestResponse, SearchRequest, SearchResponse
from .service import atomic_write, RecallService
from .vector_store import VectorStore

logger = logging.getLogger("recall")


def create_app(settings: Settings | None = None, *, service: RecallService | None = None) -> FastAPI:
    settings = settings or Settings()
    producer = None
    if settings.kafka_bootstrap_servers:
        producer = Producer({"bootstrap.servers": settings.kafka_bootstrap_servers})
    state = {"service": service, "phase": "ready" if service else "starting", "detail": "Starting Recall."}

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

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = None if service is not None else asyncio.create_task(initialize())
        yield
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
                  "model": settings.model_name, "ingestion": "synchronous", "kafka_ingestion": False}
        if state["service"] is not None:
            try:
                state["service"].store.ping()
                result.update(ready=True, phase="ready", detail="Search and PDF indexing are ready.", qdrant="ready", embeddings="ready")
            except Exception:
                result.update(phase="degraded", detail="The API is running, but Qdrant is unavailable.", qdrant="unavailable", embeddings="ready")
        return JSONResponse(status_code=200 if result["ready"] else 503, content=result)

    @app.post("/documents", response_model=IngestResponse)
    def upload_document(file: UploadFile = File(...), recall: RecallService = Depends(require_service)):
        try:
            if not (file.filename or "").lower().endswith(".pdf"):
                raise PDFInputError("Choose a PDF file with a .pdf extension.", 400)
            # Bound memory even if the caller omits Content-Length or lies about it.
            content = file.file.read(settings.max_upload_bytes + 1)
            return recall.ingest(content, file.filename)
        finally:
            file.file.close()

    @app.get("/documents", response_model=DocumentList)
    def list_documents(recall: RecallService = Depends(require_service)):
        return recall.documents()

    @app.post("/search", response_model=SearchResponse)
    def search(request: SearchRequest, recall: RecallService = Depends(require_service)):
        try:
            return recall.search(request)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    return app


app = create_app()
