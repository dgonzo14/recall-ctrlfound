# Recall — CLI milestone

**Search your course notes by meaning.** Give Recall a text-based PDF and a
natural-language question; get original passages with filenames and PDF page numbers.

This milestone has a **command-line interface**, a FastAPI backend, local MiniLM
embeddings, and Qdrant. PDF ingestion is synchronous. Streamlit is a future milestone.
Kafka has a separate infrastructure smoke test and is not connected to uploads yet.

## Run the demo

Install Git and Docker with Compose v2.20+ (Docker Desktop with Linux containers on
Windows/macOS). Start Docker Desktop first. No host Python, GPU, API key, paid API,
or cloud account is needed for the Docker demo.

Clone the repository and enter the folder containing `compose.yaml`:

```sh
git clone https://github.com/dgonzo14/recall-ctrlfound.git
cd recall-ctrlfound
docker compose up --build -d --wait --wait-timeout 600
docker compose run --rm --build cli demo
```

Repository access is required to clone. The first build downloads Python
dependencies; the API's first startup downloads the public pretrained model
(about 91 MB of weights, plus configuration). Allow several minutes and several GB
of disk space. Downloads and indexed documents persist in Docker named volumes.

The demo indexes the included original four-page study notes and asks:

> How can an application keep working when a machine fails?

Expect **Ready** (or **Already indexed** on later runs), **4 pages**, **8 passages**,
and source results from `cloud-computing-demo.pdf`, with **Page 1** ranked first.
The CLI prints actual retrieved text and cosine similarity, not a generated answer
or confidence percentage. Results are computed with real embeddings and Qdrant.

## CLI commands

```sh
# The CLI container is a short-lived HTTP client.
docker compose run --rm cli --help
docker compose run --rm cli health

# Upload a PDF and search only that file in one command.
docker compose run --rm cli search "How can an application keep working when a machine fails?" --file samples/cloud-computing-demo.pdf

# Index once, list the library, and search all indexed notes.
docker compose run --rm cli ingest samples/cloud-computing-demo.pdf
docker compose run --rm cli documents
docker compose run --rm cli search "How do services share a stream of work without all handling the same item?" --top-k 3

# Global flags go before the command.
docker compose run --rm cli --json search "How can my database keep its data when its container is replaced?" --file samples/cloud-computing-demo.pdf
docker compose run --rm cli --wait 600 health
```

`search` without a file searches the whole library. `--file PDF` indexes/reuses the
PDF and filters retrieval by its content hash, so results cannot come from another
document. Use `--document-id SHA256` instead to search a previously indexed document.
`--top-k` is an integer from 1 to 10 and defaults to 3.

For your own notes, make a `my-notes` folder in the checkout, put a PDF inside it,
and mount it read-only into the client container:

```sh
docker compose run --rm --volume ./my-notes:/files:ro cli search "Your question here" --file /files/lecture.pdf
```

See [teammate setup](docs/TEAM_SETUP.md) for paths with spaces, native Python CLI use,
custom ports, troubleshooting, and stopping services. Personal notes are ignored by Git.

## Demo questions

| Question | Expected sample page |
| --- | --- |
| How can an application keep working when a machine fails? | 1 — Replication and fault tolerance |
| What automatically replaces software instances after a cluster node goes offline? | 2 — Containers and orchestration |
| How do services share a stream of work without all handling the same item? | 3 — Event streaming and consumer groups |
| How can my database keep its data when its container is replaced? | 4 — Persistent storage |

Run `cli demo --question "..."` with any of these questions for sample-scoped search.
The [one-minute presentation outline](docs/demo.md) uses the first question.

## Architecture and project status

```text
CLI -> FastAPI -> PDF page extraction -> overlapping passages -> local MiniLM -> Qdrant
CLI -> FastAPI -> question embedding -> Qdrant -> original text + filename + page

Independent smoke test: producer -> Kafka KRaft broker -> consumer
```

The CLI imports no model or vector database client. `recall/api_client.py` owns the
HTTP interface that a future Streamlit client can also use. See
[ARCHITECTURE.md](ARCHITECTURE.md) for the current components, planned architecture,
remaining milestones, and the boundaries that keep later changes manageable.

Current limits: text-based English PDFs, one API worker, synchronous uploads, up to
25 MiB / 300 pages / 2,500 passages per PDF, no OCR or generated answers. The local
prototype has no authentication, multi-node resilience, or production backup setup.

## Verify the milestone

```sh
# CLI/backend tests and lint, without downloading the embedding model.
docker compose run --rm --build tests

# Real CLI -> API -> MiniLM -> Qdrant checks, including four paraphrased questions,
# source references, duplicate ingestion, and single-command file-scoped search.
docker compose run --rm --build tools python scripts/integration_smoke.py --api-url http://api:8000

# Prove that existing notes remain searchable without reuploading.
docker compose restart qdrant
docker compose run --rm tools python scripts/integration_smoke.py --api-url http://api:8000 --search-only
```

[Verification results](docs/verification.md) distinguish local checks actually run
from the GitHub Actions workflow, which runs after the repository is pushed.

The sample is original demo material, not official course notes. It is included in
the repository. Regenerate identical bytes using the pinned tooling:

```sh
docker compose run --rm --build --volume ./samples:/app/samples tools python scripts/generate_sample_pdf.py
```

## Optional Kafka infrastructure test

```sh
docker compose --profile kafka up -d --wait kafka
docker compose run --rm --build tools python scripts/kafka_smoke.py --bootstrap-servers kafka:19092 --timeout 60
```

The script creates/verifies a topic, sends a unique JSON test event, consumes that
exact event, and exits 0 with `PASS` or 1 with `FAIL`. It does not process a PDF.
Containers use `kafka:19092`; native host clients use `localhost:9092` (or the
configured `KAFKA_PORT`). A single-node broker has no broker redundancy.

## Persistence and local endpoints

| Volume | Persistent contents |
| --- | --- |
| `recall_qdrant_data` | Vectors, passage text, source metadata |
| `recall_uploads` | Original PDFs and per-collection document catalogs |
| `recall_model_cache` | Pretrained model and tokenizer |
| `recall_kafka_data` | Optional Kafka logs and KRaft metadata |

Normal restarts and `docker compose down` retain volumes. Do not use `down -v` for
routine cleanup or testing. Identical PDF bytes reuse a SHA-256 document ID and
deterministic UUID passage IDs; repeating ingestion creates no duplicate passages.
The original filename remains the canonical source name on renamed duplicate uploads.

FastAPI docs: <http://localhost:8000/docs> · Readiness:
<http://localhost:8000/health> · Qdrant dashboard: <http://localhost:6333/dashboard>.
Ports bind only to the local machine. There is no web application in this milestone.

## Team and GitHub handoff

- [Teammate setup and demo instructions](docs/TEAM_SETUP.md)
- [Current and remaining architecture](ARCHITECTURE.md)
- [GitHub upload and verification workflow](docs/GITHUB.md)
- [Contribution workflow](CONTRIBUTING.md)
- [One-minute CLI demo outline](docs/demo.md)

Only source, the sample PDF, documentation, tests, and CI configuration belong in
Git. `.gitignore` excludes local environments, caches, uploaded data, and `.env`;
`.env.example` contains optional non-secret defaults. All direct application dependencies
and container images have pinned versions. No machine-specific paths are needed.
