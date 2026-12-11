# Deploy and verify Recall

| Setup | What runs | Use it for |
| --- | --- | --- |
| Plain Docker Compose | React/nginx, API, Qdrant. The API indexes uploads directly. | Fastest way to try the app |
| Compose with the Kafka overlay | Adds a broker and a separate indexing worker | Verify queuing and worker recovery without Kubernetes |
| Single-node Minikube | UI, API, broker, worker, Qdrant, and persistent storage | Reproduce the course project’s deployment and recovery checks |

Run this project locally on a trusted machine. The current app has no sign-in. A historical EC2 run tested direct indexing only; it is not a prerequisite and is not part of the public setup.

## Kafka with Docker Compose

Start from the repository root. If the plain Compose stack is running, stop it with `docker compose down` first to free its ports without deleting its data. The separate project below has its own volumes.

```sh
docker compose -p recall-kafka -f compose.yaml -f compose.kafka.yaml up --build -d --wait --wait-timeout 600
docker compose -p recall-kafka -f compose.yaml -f compose.kafka.yaml run --rm --build cli demo --top-k 1
```

The first run against a fresh index should queue the sample, wait for indexing, and return the expected page 1 passage. A repeat run should say **Already indexed**. Open <http://localhost:3000> for the browser workflow. See [How to verify recovery](#how-to-verify-recovery) below for the Kubernetes version of these checks.

## Minikube

Use Git, Docker in Linux container mode, Minikube, and `kubectl`. Start with 4 CPUs and 6 GiB of memory. The manifests request 22 GiB total across four volume claims; allow additional space for images, dependencies, and the model cache. The first run needs internet access.

```sh
docker build -f Dockerfile.api -t recall-api:local .
docker build -f Dockerfile.ui -t recall-ui:local .
minikube start --driver=docker --cpus=4 --memory=6144
minikube image load recall-api:local
minikube image load recall-ui:local
kubectl --context minikube apply -k k8s
kubectl --context minikube rollout status statefulset/recall-kafka --timeout=300s
kubectl --context minikube rollout status deployment/recall-api --timeout=600s
kubectl --context minikube rollout status deployment/recall-worker --timeout=600s
kubectl --context minikube rollout status deployment/recall-ui --timeout=180s
kubectl --context minikube get pods,pvc
kubectl --context minikube port-forward service/recall-ui 3001:80
```

Keep the forward running. At <http://localhost:3001/api/health>, confirm `ready: true`, `ingestion_ready: true`, and `ingestion: "kafka"`. Then open <http://localhost:3001> and follow the [GIS search walkthrough](../README.md#try-it-locally) using this port instead. The expected top match is page 11. If an upload stays queued, inspect `kubectl --context minikube logs deployment/recall-worker`.

### How to verify recovery

Use an isolated local Minikube cluster with the bundled sample PDFs.

**API replacement:** First index the GIS PDF and verify page 11 opens. Then record the API pod name, replace the pod, and wait for the new one to be ready:

```sh
kubectl --context minikube get pods -l app=recall-api
kubectl --context minikube delete pod -l app=recall-api --wait=false
kubectl --context minikube get pods -l app=recall-api --watch
```

Stop watching once the new pod is `1/1` ready. Leave the UI port-forward open. Repeat the search and reopen the same PDF without uploading it again. This tests whether indexed data and the source file survive a pod replacement, not whether a single replica serves traffic without interruption.

**Worker recovery:** Use a sample whose bytes are not already indexed. Pause the worker and wait for it to exit:

```sh
kubectl --context minikube scale deployment/recall-worker --replicas=0
kubectl --context minikube wait --for=delete pod -l app=recall-worker --timeout=90s
```

Upload the file through the UI. Once it shows **Queued**, restore the worker:

```sh
kubectl --context minikube scale deployment/recall-worker --replicas=1
```

The original upload should reach **Ready** without repeating it. Reuploading a PDF that is already indexed tests duplicate handling instead.

### Optional CLI smoke job

```sh
docker build -f Dockerfile.cli -t recall-cli:local .
minikube image load recall-cli:local
kubectl --context minikube delete job recall-smoke --ignore-not-found
kubectl --context minikube apply -f k8s/04-smoke-job.yaml
kubectl --context minikube wait --for=condition=complete job/recall-smoke --timeout=700s
kubectl --context minikube logs job/recall-smoke
```

This job uses the four-page cloud sample. Its **Already indexed** message alone does not verify the GIS PDF. Use `minikube stop` to pause the deployment and keep its state.

## Repository checks

```sh
docker compose run --rm --build tests
docker compose run --rm --build tools python scripts/integration_smoke.py --api-url http://api:8000
```

Start plain Compose before the second command. The first runs Python tests and lint; the second uses the real API to check retrieval, citations, duplicate handling, and scoping. See [Evaluation](EVALUATION.md) for the search benchmark.

## Using your own notes from the CLI

Put a text-based PDF in the ignored `my-notes/` folder and mount it read-only:

```sh
docker compose run --rm --volume "./my-notes:/files:ro" cli search "What are the main tradeoffs?" --file "/files/lecture notes.pdf"
```

`--file` uploads or reuses that PDF and scopes the search to it. Use `docker compose run --rm cli --help` for more commands. To change local ports, copy the non-secret `.env.example` to `.env` and adjust the values there.
