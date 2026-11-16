# Run Recall on your own computer

## Prerequisites

- Git, Docker Engine/Desktop, and Docker Compose v2.20+.
- On Windows: Docker Desktop using Linux containers with its WSL2 backend.
- Internet for first downloads and several GB of free disk space.
- No host Python for the Docker route; no GPU, paid service, or API key.

The source, sample PDF, and Compose file are sufficient. Every teammate gets an
independent local index and cache. Existing data or caches from another computer
are not setup prerequisites.

## Clone and start

With access to the team repository, run:

```sh
git clone https://github.com/dgonzo14/recall-ctrlfound.git
cd recall-ctrlfound
docker info
docker compose up --build -d --wait --wait-timeout 600
docker compose run --rm --build cli demo
```

These commands work in PowerShell and Linux/WSL2 terminals. Run them from the
repository root containing `compose.yaml`. If you downloaded the source ZIP,
extract it and enter that root; Git is then only needed for collaboration.

Start Docker Desktop first. The initial build downloads dependencies, and the API
downloads the public pretrained `sentence-transformers/all-MiniLM-L6-v2` model on
first startup. Model files and documents are cached in named volumes. If readiness
takes longer than ten minutes, inspect API logs and resolve download/network issues.

## Expected output

The CLI shows Processing followed by Ready (or Already indexed), four pages, and
eight passages. The default question returns original source text from
`cloud-computing-demo.pdf`, with Page 1 ranked first. Cosine scores are ranking
values, not confidence percentages. Run it twice to demonstrate duplicate reuse.

```sh
docker compose run --rm cli documents
docker compose run --rm cli demo --question "How can my database keep its data when its container is replaced?"
```

The second question should retrieve Page 4. File-specific searches filter by
document ID, so other PDFs in the library cannot replace that file's results.

## Search your own PDF

Put PDFs in a local `my-notes` directory, which Git ignores, and mount it read-only:

```sh
docker compose run --rm --volume ./my-notes:/files:ro cli search "What are the main tradeoffs?" --file /files/lecture.pdf
```

Quote arguments containing spaces:

```sh
docker compose run --rm --volume "./my-notes:/files:ro" cli search "How does failover work?" --file "/files/lecture notes.pdf"
```

`/files/...` is the container path; host files are not automatically visible there.
The included sample is already inside the client image. Uploaded bytes persist in
the API's uploads volume. Without a file argument, `search "QUESTION"` searches the
whole library; `--document-id HASH` selects one previously indexed document.

## Optional native Python CLI

Keep the API and Qdrant in Docker. Only the HTTP client is installed locally;
Python 3.11+ is sufficient and no local embedding model is loaded.

PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements\cli.txt
.\.venv\Scripts\python.exe -m recall demo
.\.venv\Scripts\python.exe -m recall search "How does replication help?" --file "C:\path\to\lecture.pdf"
```

Linux/WSL2/macOS:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements/cli.txt
.venv/bin/python -m recall demo
.venv/bin/python -m recall search "How does replication help?" --file /path/to/lecture.pdf
```

Run from the repository root. Native clients use `http://localhost:8000`; container
clients use `http://api:8000`. For a custom host port:

```sh
python -m recall --api-url http://localhost:8001 --wait 600 demo
```

Global flags `--api-url`, `--wait`, and `--json` go before the subcommand. Exit 0
means success (including an empty search), 1 means a service/processing error or
unready health check, and 2 means invalid arguments. JSON goes to stdout; progress
and errors go to stderr.

## Verify and stop

```sh
docker compose run --rm --build tests
docker compose run --rm --build tools python scripts/integration_smoke.py --api-url http://api:8000
docker compose restart qdrant
docker compose run --rm tools python scripts/integration_smoke.py --api-url http://api:8000 --search-only
docker compose down
```

Do not add `-v` to `down` for routine cleanup: volumes should remain. Stop an enabled
Kafka profile with `docker compose --profile kafka down`. Later,
`docker compose up -d --wait --wait-timeout 600` reuses the index and model cache.

## Optional Kafka test

```sh
docker compose --profile kafka up -d --wait kafka
docker compose run --rm --build tools python scripts/kafka_smoke.py --bootstrap-servers kafka:19092 --timeout 60
```

PASS means a unique JSON test event was published and consumed exactly. No PDF is
processed in this test. Containers use `kafka:19092`; native clients use
`localhost:9092`. Install `requirements/tools.txt` for a native Kafka smoke test.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Docker unavailable | Start Docker Desktop, choose Linux containers, retry `docker info` |
| Port 8000/6333 in use | Copy `.env.example` to `.env`, change `API_PORT` / `QDRANT_PORT`, rerun Compose; internal ports stay unchanged |
| API unreachable | Check `docker compose ps` and `docker compose logs --tail 100 api qdrant`; distinguish host localhost from container service names |
| Model loading | Run `docker compose run --rm cli --wait 600 health` |
| API initialization error | Check Hugging Face connectivity and API logs, fix the cause, then restart API |
| Registry token expired | Renew Docker Desktop/Docker Hub sign-in; images are public |
| File not found | Mount the host directory and pass its container path |
| Invalid/image-only/encrypted PDF | Use an unencrypted text-based PDF; OCR is outside this milestone |
| needs_reupload | Reupload the same PDF to repair incomplete points; retain volumes |
| Empty search | Ingest notes or run `demo`; an unknown document ID returns no passages |
| Upload timeout | Processing may still finish; check `documents` before retrying |

The recorded checks cover Linux AMD64 containers and a Windows native CLI.
Other Docker-supported CPU/host combinations have not been directly tested here.
