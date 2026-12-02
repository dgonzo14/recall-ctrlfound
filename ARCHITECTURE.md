# Recall architecture and remaining milestones

## Current architecture

The React UI and Python CLI use the same FastAPI endpoints. Both return original
passages with a filename, PDF page number, and cosine similarity. The browser
also opens the PDF at the source page. Minikube runs the complete Kafka workflow;
Compose runs the same workflow with its Kafka overlay. Plain Compose and the
documented EC2 installation index directly inside the API.

```mermaid
flowchart LR
    Browser[React UI] --> API
    Person[Teammate in terminal] --> CLI[Python CLI]
    CLI --> HTTP[Reusable API client]
    HTTP --> API[FastAPI]
    API --> PDF[Extract text page by page]
    PDF --> Chunks[Overlapping token-bounded passages]
    Chunks --> Model[Local MiniLM embeddings]
    Model --> Q[(Qdrant)]
    API --> Files[(PDFs and document catalogs)]
    API --> Cache[(Persistent model cache)]
    API --> Query[Embed question]
    Query --> Q
    Q --> Results[Original passages and source references]
    Results --> HTTP
```

| Component | Responsibility | Location |
| --- | --- | --- |
| CLI | Parse arguments, report processing/results, choose file or library scope | `recall/cli.py` |
| HTTP client | Upload PDFs, wait for readiness, query search, format transport errors | `recall/api_client.py` |
| API | Validate requests; expose health, documents, and search endpoints | `backend/app/main.py`, `schemas.py` |
| PDF processor | Extract page text, preserve references, reject unreadable PDFs | `backend/app/pdf_processing.py` |
| Embedder | Load pinned MiniLM; generate normalized 384-dimensional vectors | `backend/app/embeddings.py` |
| Vector store | Idempotent upserts, publication filtering, document-scoped cosine search | `backend/app/vector_store.py` |
| Ingestion service | Coordinate durable files, indexing, duplicates, and catalogs | `backend/app/service.py` |
| Kafka worker | Read saved-PDF jobs, index them, and commit offsets | `backend/app/worker.py` |
| Compose | Run API/Qdrant plus Kafka and its worker when enabled | `compose.yaml`, `compose.kafka.yaml` |

### Direct indexing and search flow

1. `search QUESTION --file PDF` validates arguments and checks API readiness.
2. The client streams the PDF to `POST /documents`; the API extracts each page.
3. Passages stay on one page, normally using 220 source tokens with 40-token overlap.
   Actual tokenized substrings, including special tokens, are checked against the
   model's supported length. Blank/image-only PDFs return an OCR explanation.
4. The API generates embeddings, stores the PDF, and upserts Qdrant points.
   SHA-256 document hashes and UUIDv5 passage IDs make retries idempotent.
5. New points remain unpublished until indexing and the durable manifest complete.
   Only then does the client report Ready. A duplicate returns Already indexed.
6. The client sends the question and document ID to `POST /search`.
   Qdrant filters to that document and returns the nearest source passages.
7. Searching without `--file` or `--document-id` searches the whole ready library.

`GET /health` returns HTTP 200 only when the model is loaded and Qdrant responds.
Otherwise HTTP 503 distinguishes API liveness from search readiness. There is no
LLM-generated answer; cosine similarity is a ranking measure, not confidence.

### Current API contract

| Endpoint | Request | Response |
| --- | --- | --- |
| `GET /health` | None | Search readiness, startup detail, and Kafka connectivity in Kafka mode |
| `POST /documents` | Multipart field `file` | Completed document or `202` with the queued document ID |
| `GET /documents` | None | Documents, readiness, searchable passage count |
| `GET /documents/{document_id}` | SHA-256 document ID | `unconfirmed`, `pending`, `ready` with document details, or `failed` with the indexing error |
| `GET /documents/{document_id}/file` | SHA-256 document ID | Original PDF for a ready document |
| `POST /search` | `question`, optional `top_k` (1–10, default 3), `document_id`, and `rerank` | Original text, filename, page, score, document/passage IDs |

The CLI has only an HTTP dependency; it never imports backend internals, loads the
model, or reaches Qdrant directly. The indexing service serializes ingestion.
Original PDFs, per-collection catalogs, vectors, and the model cache persist in volumes.
In Kafka mode, a background probe updates broker connectivity about every five
seconds. On `/health`, `ready` describes search readiness, while `ingestion_ready`
also checks whether the configured broker is reachable.

### Kafka upload flow

```mermaid
flowchart LR
    API[FastAPI] --> Volume[(Shared PDF volume)]
    API --> Broker[Kafka topic recall-index-jobs]
    Broker --> Worker[Indexing worker]
    Volume --> Worker
    Worker --> Q[(Qdrant)]
    Worker --> Status[(Document catalog and errors)]
    Status --> API
```

FastAPI saves the PDF before publishing its ID, filename, and target collection to
Kafka. It records which attempt Kafka acknowledged before returning
`202 Accepted`. This keeps a previous attempt's failure from shadowing a new
upload. A publish error records `unconfirmed` in the active collection when
there is no acknowledged job. The CLI checks document status until the passages
are ready, then searches them.

The worker retries Qdrant connection errors and server errors after waits of 5,
10, and 20 seconds. A continued outage or unexpected error exits with the offset
uncommitted, so the restarted worker can retry the same PDF. The worker advances
the offset after the passages are searchable or it has saved a permanent PDF
failure. Stable IDs make replay safe. Completed documents clear their queue
receipt and failure files. A newly acknowledged attempt removes the prior
attempt's failure file.

On SIGTERM, the worker stops taking new jobs and has up to 60 seconds to finish
its current job and close the consumer. The API and worker share the uploads
volume, model cache, and Qdrant collection. The broker keeps its log and offsets
on persistent storage.

### Kubernetes deployment

The Minikube bundle runs React/nginx, FastAPI, the indexing worker, Kafka, and
Qdrant. nginx proxies browser requests through the API Service. A port-forward
to the UI stays attached when Kubernetes replaces only the API pod. The API and
worker share the uploads and model claims; Kafka and Qdrant each have their
own claim. The CLI smoke job can be run separately.

This is a single-node demo with one replica per workload. The API and worker
can share the ReadWriteOnce claims on that node. A multi-node setup would need
shared storage across nodes and separate validation of replication and failover.

## Planned architecture

### Remaining milestones

| Milestone | Remaining work | Acceptance demonstration |
| --- | --- | --- |
| Scaling | Choose partitions, add consumers, collect timings/resource use | Report repeatable ingestion throughput and search latency; explain CPU/partition limits |
| Shared deployment | Multi-node storage, access control, TLS and backups | Users can access private notes without public upload or search |

## Boundaries for future changes

- Keep model and Qdrant access in backend/worker code with one shared indexing path.
- Preserve original text, filenames, page references, deterministic IDs, and volumes.
- Keep the CLI and web interface on the same API.
- Verify each new milestone before marking planned behavior as implemented.
