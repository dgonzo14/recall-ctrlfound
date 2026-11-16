# CLI milestone verification

Verified on **November 16, 2026 (America/Chicago)**. This record describes the
current CLI milestone. Streamlit is future work and has no current source, service,
dependency, or running application container.

## Checks actually executed

| Check | Result |
| --- | --- |
| Windows native CLI/backend test suite, Python 3.12.14 | **57 passed** |
| Linux container CLI/backend suite, Python 3.11.13 | **57 passed** |
| Ruff | All checks passed |
| Docker build: API, CLI, tools | Passed |
| `docker compose up --build -d --wait --wait-timeout 600` | API and Qdrant ready |
| `docker compose run --rm --build cli demo` | Actual sample retrieval passed |
| Single-command PDF search | Indexed/reused the PDF and returned only that document's passages |
| Four real semantic queries through CLI subprocesses | Correct sample page ranked first for all four |
| Duplicate upload under another filename | No passage-count increase; canonical filename preserved |
| CLI JSON mode | Valid structured stdout, progress/errors on stderr |
| CLI-only dependency audit | Streamlit, PyTorch, Qdrant client, and FastAPI absent from the client image |
| Previous data after refactor | Existing sample and eight passages remained searchable |
| Source-only teammate installation | Exported only staged source; built with a separate Compose project, fresh volumes/model cache, and alternate host ports; first demo reached Ready and retrieved Page 1 |
| Native host CLI and mounted paths | Passed against the real API, including a read-only Docker mount and PDF path containing spaces |
| Unavailable backend | Actionable error without traceback and exit status 1 |
| API, CLI, and tools dependency checks | No broken requirements found |
| Optional Kafka smoke test | Fresh event `894b6d0a-3bb2-46fe-83cd-f64a04e00bd7` published and consumed exactly; exit 0; independent of ingestion |
| Qdrant restart in the clean project | All four source-page queries passed without reuploading |
| API restart in the clean project | All four source-page queries passed without reuploading; model cache reused |
| Git handoff checks | Main branch initialized; only source/demo/docs/CI staged; ignored data/caches excluded; local Markdown links and workflow structure checked |

The clean-install check used only source exported from the Git index, not the
original `.runtime` environment, cache, or application data. A separate project
(`recall-cli-check`) and host ports 18000/16333 kept the test independent of the
normal Recall services. Public base-image layers could be reused by Docker; the
new model cache and index were created from scratch.

The CLI tests exercise actual HTTP calls against an in-process FastAPI test server
with an offline test embedder and local Qdrant. They cover file paths with spaces,
file-specific filtering, duplicates, readable source output, argument validation,
unavailable services, startup waits/timeouts, and processing failures without false
Ready messages. Backend tests cover page boundaries, token limits, original source
metadata, image-only/encrypted/invalid PDFs, incomplete indexing/repair, collection
isolation, and persistence.

The real integration script runs `python -m recall` in subprocesses against the
Docker API and server Qdrant, using actual pretrained MiniLM embeddings. Semantic
rankings are measured rather than supplied by the offline test fixtures.

## Sample retrieval

Sample: `samples/cloud-computing-demo.pdf`, original material written for this demo.
Document hash: `b6eed5f0a051d11ccedfa9f08541d5429ca0d6d80cd453f3a583404b17776f64`.
The sample has four PDF pages and indexes into eight passages.

| Paraphrased topic | Expected page | Rank | Cosine score |
| --- | --- | --- | --- |
| Surviving a machine failure | 1 | 1 | 0.4749892 |
| Replacing instances after a node goes offline | 2 | 1 | 0.5207223 |
| Sharing a stream of work | 3 | 1 | 0.57668424 |
| Retaining data when a container is replaced | 4 | 1 | 0.5559623 |

These are cosine ranking values, not confidence percentages or a general retrieval
benchmark. The generator is tested for byte-identical regeneration and four topic pages.

Evidence files:

- [Actual first-ingestion CLI stdout](verification/cli-demo.txt)
- [CLI JSON output](verification/cli-demo.json)
- [CLI integration result](verification/integration.json)
- [Queries after Qdrant restart](verification/after-qdrant-restart.json)
- [Queries after API restart](verification/after-app-restart.json)

## Repeat the checks

```sh
docker compose run --rm --build tests
docker compose up --build -d --wait --wait-timeout 600
docker compose run --rm --build cli demo
docker compose run --rm --build tools python scripts/integration_smoke.py --api-url http://api:8000
docker compose restart qdrant
docker compose run --rm tools python scripts/integration_smoke.py --api-url http://api:8000 --search-only
```

The GitHub Actions workflow runs the corresponding checks after a push. This record
describes local verification; check the repository's
[Actions page](https://github.com/dgonzo14/recall-ctrlfound/actions) for hosted CI
results associated with a particular commit.

## Warnings and limits

The passing suites report upstream Starlette/AnyIO deprecations, a Starlette
TestClient timeout deprecation, and a Qdrant local-mode warning about payload indexes.
The real integration uses the server implementation. These warnings do not indicate
failed assertions.

Streamlit, Kafka-triggered indexing, worker recovery/scaling, and Minikube remain
planned. Kafka's independent smoke script does not process PDFs. Linux AMD64
containers and the Windows native CLI are tested; other host/CPU combinations are
not directly verified. A recorded presentation video is not included.
