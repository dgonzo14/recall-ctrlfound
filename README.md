# Recall

**Search your course notes by meaning.** Upload a text-based PDF and ask a question
through the CLI to retrieve original passages with filenames and page numbers.

Recall uses FastAPI, local MiniLM embeddings, and Qdrant. The default setup indexes
uploads in the API. Enable the Kafka demo to index them in a separate worker.
[ARCHITECTURE.md](ARCHITECTURE.md) shows both flows.

## Setup and demo

You need Git, Docker, and Compose v2.20+. Start Docker Desktop using Linux containers
(WSL2 on Windows). No host Python, GPU, Qdrant account, or API key is required.

```sh
git clone https://github.com/dgonzo14/recall-ctrlfound.git
cd recall-ctrlfound
docker compose up --build -d --wait --wait-timeout 600
docker compose run --rm --build cli demo --top-k 1
```

Then open <http://localhost:3000> to use the web UI, or keep using the CLI below.

Repository access is required to clone. The first build downloads dependencies;
first startup downloads the pretrained model, with about 91 MB of weights. Allow
several minutes and several GB of disk space. Subsequent runs reuse the cache.

The demo uses the included original study notes and asks how an application can
keep working when a machine fails. Expect **Ready** or **Already indexed**, **4 pages**,
**8 passages**, and a top result from **Page 1**. Retrieved passages are original
PDF text; cosine similarity is a ranking score, not a confidence percentage.

## Upload a PDF and ask a question

```sh
docker compose run --rm cli search "How does failover work?" --file samples/cloud-computing-demo.pdf
```

For your own notes, create a `my-notes` folder, place a PDF inside it, and mount the
folder read-only. Quote paths containing spaces:

```sh
docker compose run --rm --volume "./my-notes:/files:ro" cli search "What are the main tradeoffs?" --file "/files/lecture notes.pdf"
```

`--file` uploads or reuses that PDF and searches only its passages. Inside the CLI
container, `/files/...` refers to the mounted folder. PDFs in `my-notes` are ignored
by Git. Identical bytes do not create duplicate passages, even under another filename.

To index once and search the whole library later:

```sh
docker compose run --rm cli ingest samples/cloud-computing-demo.pdf
docker compose run --rm cli documents
docker compose run --rm cli search "How do services share a stream of work?" --top-k 3
```

`--top-k` accepts 1–10 results and defaults to 3. Run
`docker compose run --rm cli --help` for all commands.
Global flags such as `--json` and `--wait 600` go before the subcommand.

Use `--rerank` to order results with MiniLM-L2.

```sh
docker compose run --rm --build cli search "How does failover work?" --rerank
```

Reranking is off by default. To enable it through the API, add `"rerank": true`
to the `POST /search` body. Recall asks Qdrant for five candidates, or `top_k`
if it is higher. Recall reranks those passages and returns up to `top_k`.
The `score` field still holds the original cosine similarity. The API
downloads MiniLM-L2 on first use if the model is missing from its cache.

### Sample questions

| Question | Expected sample page |
| --- | --- |
| How can an application keep working when a machine fails? | 1 — Replication |
| What automatically replaces software instances after a cluster node goes offline? | 2 — Orchestration |
| How do services share a stream of work without all handling the same item? | 3 — Consumer groups |
| How can my database keep its data when its container is replaced? | 4 — Persistent storage |

Use `docker compose run --rm cli demo --question "..."` for another sample question. These
notes are original demo material, not official course notes.

### GIS notes demo

The additional sample, [GEOS 210 GIS lecture notes](samples/GEOS210_GIS_Lecture_Notes.pdf),
contains 15 pages of hypothetical course material and a fictional shelter-siting
case study. From the project directory, upload it and ask a question:

```sh
docker compose run --rm --build cli search "How can I find neighborhoods within a ten-minute drive of a hospital?" --file samples/GEOS210_GIS_Lecture_Notes.pdf --top-k 3
```

Expect **Ready** or **Already indexed**, **15 pages**, **60 passages**, and a top
result from **Page 11**. Keep `--file` when changing the question to search only
these notes. Repeated uploads reuse the existing index. Rebuild the CLI after
pulling new samples so its container includes them.

These questions were checked against the running API; each returned the listed
lecture page first. Three results provide neighboring passages for context.

| Question | Expected top result |
| --- | --- |
| How can I find neighborhoods within a ten-minute drive of a hospital? | 11 - Network service areas |
| Why did changing my layer's projection label fail to move its coordinates? | 4 - Defining vs. projecting |
| Why should land-cover categories use nearest-neighbor resampling? | 6 - Raster resampling |
| Why should ZIP codes be stored as text instead of numbers? | 8 - Attribute field types |
| How can nearby wells help estimate groundwater levels at an unsampled location? | 12 - Spatial interpolation |
| Why was County Fairgrounds recommended as the primary emergency shelter? | 14 - Case-study recommendation |

For a follow-up, ask: "What happens to the shelter recommendation when population
receives a higher weight?" The recommendation and sensitivity discussion is on
page 14. Start with the hospital question, then use two or three other topics for
a short demo. Recall returns source passages and page references for you to read.

## Web UI

`docker compose up` also starts a browser interface at <http://localhost:3000>.
It shows whether Recall is ready, uploads PDFs (drag one onto the page or
browse), lists indexed documents, and searches all documents or a single PDF.
Click a PDF in the library to search only that file. Tick **Rerank results**
to reorder matches with the reranker.

Results show the passage text, filename, page number, and similarity score,
with the words from your question highlighted. Click a result to open its page
in a PDF viewer with the passage highlighted. **Copy citation** copies the
filename and page. The page also offers example questions, remembers your last
five searches, and has a light/dark mode button.

The UI is a React app in `frontend/`, served by nginx (`Dockerfile.ui`). nginx
forwards `/api/*` requests to the API. The viewer loads PDFs from
`GET /documents/{document_id}/file`, which serves only fully indexed
documents. Set `UI_PORT` in `.env` to use a port other than 3000.

To work on the UI with live reloading, keep the Compose stack running and start
the Vite dev server (requires Node 22):

```sh
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>. The dev server forwards `/api/*` to `localhost:8000`.

## EC2 deployment

The existing EC2 deployment runs the API and Qdrant with Docker and uses
synchronous indexing. See the [cloud design](cloud-design.md#deployed-state-on-the-reused-instance)
for the running configuration. On a host using Compose, set `API_HOST` to
change which interface publishes the API. Qdrant and Kafka use loopback for
their published ports.

### Adding the web UI on EC2

The EC2 host runs containers with `docker run`, and its API container is named
`recall-api` on the `recall-net` network. The PDF viewer needs the
`/documents/{document_id}/file` route, so first rebuild the API image from this
version (`docker build -f Dockerfile.api -t recall-api:ec2 .`) and recreate the
`recall-api` container with the same `docker run` options it uses now. Then,
from the Recall source directory on the instance, build the UI and point it at
that container:

```sh
docker build -f Dockerfile.ui -t recall-ui:ec2 .
docker run -d --name recall-ui --network recall-net \
  -e API_UPSTREAM=http://recall-api:8000 \
  -p 80:80 --restart unless-stopped recall-ui:ec2
```

The existing security group allows port 80, so the UI is available at
`http://<instance-public-address>`. Like the API on port 8000, it has no login,
so anyone with the address can search and upload. If the build runs out of
memory on the `t3.micro`, build the image on an x86_64 machine, then transfer
it with `docker save` and `docker load`.

## Kubernetes with Minikube

Minikube runs the browser UI, API, Kafka, indexing worker, and Qdrant together.
An upload queues a job in Kafka. The worker reads the saved PDF and indexes it
in Qdrant. Search goes directly from the API to Qdrant. This local deployment
uses one replica per workload and exposes the UI only through a local forward.

Build the images used by the cluster. The CLI is needed only for the optional
smoke job:

```sh
docker build -f Dockerfile.api -t recall-api:local .
docker build -f Dockerfile.ui -t recall-ui:local .
docker build -f Dockerfile.cli -t recall-cli:local .
```

Start a local cluster with enough memory for Qdrant and the embedding model,
then copy the local images into it:

```sh
minikube start --driver=docker --cpus=4 --memory=6144
minikube image load recall-api:local
minikube image load recall-ui:local
minikube image load recall-cli:local
```

Apply the manifests to your local Minikube cluster. Keep the existing volume
claims if upgrading an earlier Recall deployment:

```sh
kubectl --context minikube apply -k k8s
kubectl --context minikube rollout status statefulset/recall-kafka --timeout=300s
kubectl --context minikube rollout status deployment/recall-api --timeout=600s
kubectl --context minikube rollout status deployment/recall-ui --timeout=120s
kubectl --context minikube get pods,pvc
kubectl --context minikube port-forward service/recall-ui 3001:80
```

Open <http://localhost:3001/>. Check that `/api/health` reports
`"ingestion": "kafka"` and `"ingestion_ready": true`. Upload a fresh copy
of the GIS sample and wait for **Ready**, then ask the hospital drive-time
question and open the PDF on page 11. An already indexed file reuses its
existing passages. The first startup downloads the embedding model if it
isn't cached. Check `kubectl --context minikube logs deployment/recall-worker`
if an upload stays queued.

### Demonstrate worker recovery and API replacement

To make the queue visible, scale the worker to zero and upload a PDF that has
not been indexed in this collection. After the UI shows **Queued**, start the
worker again. The same upload should finish without submitting the file again:

```sh
kubectl --context minikube scale deployment/recall-worker --replicas=0
kubectl --context minikube wait --for=delete pod -l app=recall-worker --timeout=90s
# Upload from the UI. Once it shows Queued:
kubectl --context minikube scale deployment/recall-worker --replicas=1
```

After a file is indexed, delete the API pod and wait for its replacement:

```sh
kubectl --context minikube delete pod -l app=recall-api --wait=false
kubectl --context minikube get pods -l app=recall-api --watch
```

The UI forward stays attached to the UI pod. After a new API pod reaches
`1/1`, search again and open the same PDF without uploading it again.

The CLI smoke job is separate and uses the four-page cloud sample:

```sh
kubectl --context minikube delete job recall-smoke --ignore-not-found
kubectl --context minikube apply -f k8s/04-smoke-job.yaml
kubectl --context minikube wait --for=condition=complete job/recall-smoke --timeout=700s
kubectl --context minikube logs job/recall-smoke
```

Use `minikube stop` to pause the cluster without deleting the PDFs, model
cache, Qdrant index, or Kafka data. The API and worker share local claims on one
node. The bundled broker and storage are for a local demo, not a production
cluster.

The [final demo slides](docs/recall-final-demo.pptx) include the Minikube
architecture diagram.

## Kafka upload and search demo

The Kafka Compose file configures the API and worker with the same internal
broker address. Use a fresh collection name if you already indexed the sample.

```sh
QDRANT_COLLECTION=recall_kafka_demo \
  docker compose -f compose.yaml -f compose.kafka.yaml up --build -d --wait --wait-timeout 600
docker compose -f compose.yaml -f compose.kafka.yaml run --rm --build cli demo --top-k 1
docker compose -f compose.yaml -f compose.kafka.yaml logs --tail 20 worker
```

For a fresh PDF, the CLI prints **Queued** and waits for the worker. When indexing
finishes, it prints **Ready** and a passage with its source page. The worker logs
the indexed document ID. A repeat upload prints **Already indexed**.

To show a job surviving worker downtime, stop the worker and run an upload of a
different PDF in one terminal. Start the worker in a second terminal and watch the
upload finish.

```sh
# Terminal 1
docker compose -f compose.yaml -f compose.kafka.yaml stop worker
docker compose -f compose.yaml -f compose.kafka.yaml run --rm cli ingest samples/GEOS210_GIS_Lecture_Notes.pdf

# Terminal 2, after the first terminal prints Queued
docker compose -f compose.yaml -f compose.kafka.yaml start worker
docker compose -f compose.yaml -f compose.kafka.yaml logs --tail 20 worker
```

### Broker smoke test

```sh
docker compose -f compose.yaml -f compose.kafka.yaml up -d --wait kafka
docker compose -f compose.yaml -f compose.kafka.yaml run --rm --build tools \
  python scripts/kafka_smoke.py --bootstrap-servers kafka:19092 --timeout 60
```

This test publishes a unique fixture to a separate topic and verifies that a
consumer reads it back. Containers use `kafka:19092`; native host clients use
`localhost:9092`.

### Search evaluation

Recall and BM25 search the same two sample PDFs. The benchmark asks two
versions of each topic, one in course terms and one in everyday language.

To compare Recall with and without reranking, run `export RECALL_EVAL_RERANK=1`
before the block below. Both API modes request five passages per question.
The warm-up loads MiniLM-L2 before timing begins.

Start Docker and run the block below from the repo root in Bash or Zsh. It starts
a separate Docker Compose project named `recall-eval` and creates a fresh
search index for the run.

```sh
(
  export QDRANT_COLLECTION="recall_eval_$(date +%s)" API_PORT=18080 QDRANT_PORT=16333 KAFKA_PORT=19093
  benchmark_args=()
  if [ "${RECALL_EVAL_RERANK:-0}" = 1 ]; then
    benchmark_args+=(--rerank)
  fi
  compose_eval() { docker compose -p recall-eval -f compose.yaml -f compose.kafka.yaml "$@"; }
  compose_eval up --build -d --wait --wait-timeout 600 &&
  for attempt in $(seq 1 120); do
    if compose_eval logs --no-color worker | grep -Fq "for collection $QDRANT_COLLECTION"; then
      mkdir -p output &&
      compose_eval run --rm --build -v ./output:/app/output tools \
        python -m scripts.evaluate_search --collection "$QDRANT_COLLECTION" "${benchmark_args[@]}"
      exit $?
    fi
    sleep 1
  done
  echo "Evaluation could not start. Check the recall-eval API, Kafka, and worker logs." >&2
  exit 1
)
```

Read the summary in `output/search-evaluation.md`. For individual results and
timings, open `output/search-evaluation.json`.

- The quality table shows how often a labelled answer ranks first, in the top
  three, or in the top five. It also counts matches by page alone.
- The timing tables show how long uploads take to become searchable and how
  long warm searches take. Recall's timing includes the HTTP request, while
  BM25's timing covers a local SQLite lookup.

To check what happens when the worker stops, follow the
[Kafka restart demo](#kafka-upload-and-search-demo). If you use the benchmark
stack for that demo, keep its project name and ports, start with a fresh
collection, and index the cloud sample first.

When you're done, stop the benchmark stack.

```sh
docker compose -p recall-eval -f compose.yaml -f compose.kafka.yaml down
```

## Manual checks

There are no automatic GitHub tests. Run the retained checks when making changes:

```sh
# Unit tests and lint.
docker compose run --rm --build tests

# Real CLI retrieval, source references, duplicate reuse, and file-specific search.
docker compose run --rm --build tools python scripts/integration_smoke.py --api-url http://api:8000

# Persistence: search after a normal restart without uploading again.
docker compose restart qdrant
docker compose run --rm tools python scripts/integration_smoke.py --api-url http://api:8000 --search-only
```

To regenerate the sample PDF from its editable source:

```sh
docker compose run --rm --build --volume ./samples:/app/samples tools python scripts/generate_sample_pdf.py
```

Keep generated reports under `output/`, which Git ignores. Use a feature branch,
run the relevant manual checks, and open a pull request for teammates to review.

## Configuration and troubleshooting

Compose works without a `.env` file. To change ports or the collection, copy
`.env.example` to `.env` (`cp` on Linux/WSL2 or `Copy-Item` in PowerShell).
Container-to-container addresses remain `api:8000` and `qdrant:6333`.

| Issue | What to check |
| --- | --- |
| Docker unavailable | Start Docker Desktop and check `docker info` |
| API or model not ready | Run `docker compose run --rm cli --wait 600 health`; inspect `docker compose logs --tail 100 api qdrant` |
| Model download failed | Check internet access to Hugging Face, then restart the API |
| Port already in use | Change `API_PORT`, `UI_PORT`, `QDRANT_PORT`, or `KAFKA_PORT` in `.env`, then rerun Compose |
| PDF not found | Mount its folder and pass the container path `/files/...` |
| PDF has no extractable text | Use an unencrypted text-based PDF; OCR is not included |
| Upload timed out or index incomplete | Run `docker compose run --rm cli documents` before retrying; reuploading the same PDF repairs incomplete indexing |
| Kafka upload stays pending | Check the worker and broker logs with `docker compose -f compose.yaml -f compose.kafka.yaml logs --tail 100 worker kafka`. If Qdrant is restarting, the worker can resume from the existing Kafka job. |

Local endpoints: [API docs](http://localhost:8000/docs),
[readiness](http://localhost:8000/health), and
[Qdrant dashboard](http://localhost:6333/dashboard). Compose binds these ports
to loopback by default.

Limits: one API process, one Kafka indexing worker in Kafka mode, and at most 25 MiB,
300 pages, or 2,500 passages per PDF. The demo runs a single local Kafka broker.

## Stop and resume

Use `docker compose down` for the default setup. For the Kafka demo, use the
same files you started with:

```sh
docker compose -f compose.yaml -f compose.kafka.yaml down
```

Normal shutdowns preserve PDFs, indexed passages, the Kafka log, and the model
cache in named volumes. Use the original startup command to resume.
