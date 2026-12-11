# Recall architecture

Recall answers a question with original PDF passages. The React UI and Python CLI share a FastAPI service. The browser reaches it through nginx and can open the source PDF. The CLI sends HTTP requests and never loads a model or connects to Qdrant directly.

## Two paths through the system

```mermaid
flowchart LR
    R["React / nginx"] --> A["FastAPI"]
    C["Python CLI"] --> A
    A -->|"save upload"| F[("PDFs and catalog")]
    A -->|"enqueue job in Kafka mode"| K[("Kafka")]
    K -->|"consume job"| W["Indexing worker"]
    F -->|"read saved PDF"| W
    W -->|"publish passage vectors"| Q[("Qdrant")]
    W -->|"write indexing status"| F
    A -->|"search existing passages"| Q
    A -.->|"direct indexing in plain Compose"| Q
```

**An upload:** Recall saves the PDF and records its progress. In Kafka mode, the API returns HTTP 202 after Kafka acknowledges the job; the broker carries a reference to the saved file, not the PDF bytes. A worker reads that file, extracts text by page, and embeds the chunks. Plain Compose does the indexing in the API instead. Each chunk stays on one page, normally with 220 source tokens and 40 tokens of overlap, subject to the model’s token limit.

**A search:** The API embeds the question with the same CPU-based MiniLM model used for passages. Qdrant compares the normalized 384-dimensional vectors by cosine similarity. Searches can cover the full library or a selected document. If enabled, MiniLM-L2 reranks the initial shortlist (five candidates or the requested count if higher); scores shown still represent cosine similarity. The browser can open the original PDF from the result.

## Restart and retry behavior

- The PDF’s SHA-256 digest identifies it even if renamed. Deterministic passage IDs allow a replay to upsert the same records.
- Unfinished passages are filtered out. The worker commits a Kafka offset after successful indexing or after recording a permanent failure; a transient outage can leave the offset uncommitted for a retry.
- In Minikube, the API and worker share claims for PDFs, the document catalog, and the model cache. Kafka and Qdrant each use their own claim. Keeping state out of the API container lets it be replaced without discarding indexed notes.
- API search readiness and Kafka ingestion readiness are separate. A ready API can still search previously indexed notes even if new Kafka uploads cannot be accepted.

## Finding the code

| Area | Files |
| --- | --- |
| Browser and reverse proxy | [frontend](frontend), [nginx template](frontend/nginx.conf.template) |
| CLI and HTTP client | [recall](recall) |
| API, upload coordination, PDF extraction, worker, and vector storage | [backend/app](backend/app) |
| Runtime definitions | [Compose](compose.yaml), [Kafka overlay](compose.kafka.yaml), [Kubernetes](k8s) |

## API

For live request and response schemas, visit <http://localhost:8000/docs> with the default Compose stack running. The Minikube browser reaches the same API under `/api`.

| Route | Purpose |
| --- | --- |
| `GET /health` | Search and ingestion readiness |
| `POST /documents` | Upload a multipart PDF; receive a completed result or a queued ID |
| `GET /documents` and `GET /documents/{document_id}` | List documents and read indexing status |
| `GET /documents/{document_id}/file` | Retrieve the original file once indexed |
| `POST /search` | Search by question, with optional `document_id`, `top_k` (1–10), and `rerank` |
