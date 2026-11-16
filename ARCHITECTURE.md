# Recall architecture and remaining milestones

## Current milestone: CLI semantic search

**Implemented:** a user gives the CLI a PDF and a question, then receives relevant
original passages with filename, one-based PDF page number, and cosine similarity.
Ingestion is synchronous and the model runs locally on the API's CPU.

```mermaid
flowchart LR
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
| Compose | Run API/Qdrant; provide one-shot CLI/test/tool containers | `compose.yaml` |

### Upload and search flow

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
| `GET /health` | None | API/model/Qdrant readiness and startup detail |
| `POST /documents` | Multipart field `file` | Completed document, duplicate flag, message |
| `GET /documents` | None | Documents, readiness, searchable passage count |
| `POST /search` | `question`, optional `top_k` (1–10, default 3), optional SHA-256 `document_id` | Original text, filename, page, score, document/passage IDs |

The CLI has only an HTTP dependency; it never imports backend internals, loads the
model, or reaches Qdrant directly. The backend has one worker and serializes ingestion.
Original PDFs, per-collection catalogs, vectors, and the model cache persist in volumes.

### Kafka today

```mermaid
flowchart LR
    Producer[Test producer] --> Broker[Optional Kafka KRaft broker]
    Broker --> Consumer[Test consumer]
    Consumer --> Check[Verify exact event and print PASS]
```

This is an independent infrastructure test. The upload endpoint publishes no events,
and no indexing consumer exists. Kafka is not needed to run the CLI demo.
No Streamlit code, service, or dependency is included in the current milestone.

## Planned architecture

Everything in this diagram describes **remaining work**, not functionality claimed
by the current demo.

```mermaid
flowchart LR
    CLI[CLI client] --> API[FastAPI]
    Web[Future Streamlit client] --> API
    API --> PDFs[(Shared persistent PDF storage)]
    API --> Jobs[(Durable job status)]
    API --> Kafka[Kafka document events]
    Kafka --> Workers[Indexing worker consumers]
    Workers --> PDFs
    Workers --> Extract[Extract and chunk pages]
    Extract --> Embed[Local embeddings]
    Embed --> Q[(Qdrant)]
    Workers --> Jobs
    API --> Search[Question embedding and search]
    Search --> Q
    API --> Poll[Job status endpoint]
```

### Remaining milestones

| Milestone | Remaining work | Acceptance demonstration |
| --- | --- | --- |
| Streamlit | Upload/search UI using the shared HTTP client or the same API endpoints | The same PDFs/questions work in a browser, with honest readiness and errors |
| Kafka ingestion | Publish document ID/location; return a job ID; add consumer and queued/processing/ready/failed states | A separate worker processes an accepted upload before its passages become searchable |
| Recovery | Commit offsets after indexing; add bounded retries and failed-job handling; reuse deterministic IDs | Kill a worker mid-job and show recovery without duplicate passages |
| Scaling | Choose partitions, add consumers, collect timings/resource use | Report repeatable ingestion throughput and search latency; explain CPU/partition limits |
| Minikube | Deployments, Services, configuration, probes, volumes, worker orchestration | Run upload, processing, retrieval, and persistence tests inside the cluster |
| Final evidence | Record implemented behavior and document experiments/limits | Teammates can reproduce results and identify what remains planned |

The team can schedule UI and background-processing work independently. Streamlit
changes the presentation layer; extraction, embeddings, and Qdrant remain behind
FastAPI. When Kafka changes uploads from a completed document to an accepted job,
update the HTTP client and add job polling rather than duplicating indexing logic.

Worker recovery requires a durable file location, job status, an offset/acknowledgment
policy, and duplicate-safe writes. Repeated delivery after a crash must be tolerated;
the existing deterministic upserts provide a foundation. A single local Kafka broker
does not provide broker redundancy.

The shared PDF storage backend and durable job-state store remain design decisions.
Today's JSON catalogs describe finished synchronous ingestion; they are not a
completed asynchronous job store.

## Boundaries for future changes

- Keep model and Qdrant access in backend/worker code with one shared indexing path.
- Preserve original text, filenames, page references, deterministic IDs, and volumes.
- Keep CLI commands usable while adding the web interface.
- Verify each new milestone before marking planned behavior as implemented.
