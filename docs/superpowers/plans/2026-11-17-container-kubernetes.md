# Container and Kubernetes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a tested Kubernetes deployment for the existing Recall API and Qdrant containers, plus a one-shot CLI smoke Job and local Minikube instructions.

**Architecture:** Docker Compose remains the working container baseline. Kubernetes maps the API to a single-replica Deployment, Qdrant to a single-replica StatefulSet, persistent data to three PersistentVolumeClaims, internal networking to Services, and the CLI demo to a Job. Public cloud exposure and registry configuration remain deferred.

**Tech Stack:** Docker, Docker Compose, Kubernetes YAML, Kustomize, Minikube, FastAPI, Qdrant, pytest, PyYAML

**Spec:** `cloud-design.md`

## Global Constraints

- Follow the approved order: Docker images, running containers, then Kubernetes orchestration.
- Keep `qdrant/qdrant:v1.15.1`; do not introduce an unpinned upstream image.
- Keep PDF uploads, Qdrant vectors, and model files on separate persistent volumes.
- Keep Qdrant cluster-internal and do not add public exposure, Ingress, LoadBalancer, domain, or TLS resources.
- Keep one API replica and one Qdrant replica because ingestion is synchronous and storage is not yet designed for multiple writers.
- Keep Kafka out of this Kubernetes milestone; asynchronous ingestion is not implemented.
- Put no AWS credentials or other secrets in images or manifests.
- Do not create Git commits without the user's explicit approval. At each checkpoint, show the diff and verification result instead.

## Review Focus

- A slow first model download must not make Kubernetes kill the API; Task 3 tests a ten-minute startup allowance and a TCP-only liveness probe.
- A Qdrant name or port mismatch must not leave the API permanently unready; Tasks 1 and 2 test the exact `http://qdrant:6333` contract.
- Pod replacement must not discard uploads, model files, or vectors; Tasks 1-3 test all PVC declarations and mount paths.
- Qdrant must not become public accidentally; Task 2 tests that its Service is headless/internal and has no NodePort or LoadBalancer type.
- Locally built images must not trigger a remote registry pull; Tasks 3 and 4 test local image names and `IfNotPresent` pull policy.

---

### Task 1: Manifest test harness, configuration, and storage

**Files:**
- Modify: `requirements/dev.txt`
- Create: `tests/test_k8s_manifests.py`
- Create: `k8s/00-config.yaml`
- Create: `k8s/01-storage.yaml`

**Interfaces:**
- Consumes: Current Compose settings from `compose.yaml`.
- Produces: `load_resources() -> list[dict]` in the test module; ConfigMap `recall-config`; PVCs `recall-uploads`, `recall-model-cache`, and `qdrant-data` for later workloads.

- [ ] **Step 1: Add the manifest parser dependency**

Add `PyYAML==6.0.2` to `requirements/dev.txt` so manifest tests do not rely on an indirect dependency.

- [ ] **Step 2: Write failing configuration and storage tests**

Create `tests/test_k8s_manifests.py` with `load_resources()` using `yaml.safe_load_all()` over `k8s/*.yaml`. Add tests asserting:

```python
assert config["data"] == {
    "QDRANT_URL": "http://qdrant:6333",
    "QDRANT_COLLECTION": "recall_course_notes_v1",
    "UPLOAD_DIR": "/data/uploads",
    "MODEL_CACHE": "/models",
    "HF_HOME": "/models",
}
assert set(pvcs) == {"recall-uploads", "recall-model-cache", "qdrant-data"}
assert all(pvc["spec"]["accessModes"] == ["ReadWriteOnce"] for pvc in pvcs.values())
assert not any("AWS_" in key for resource in resources for key in resource.get("data", {}))
```

- [ ] **Step 3: Run the focused tests and verify they fail**

Run: `docker compose run --rm --build tests sh -c 'pip install --no-cache-dir -r requirements/dev.txt && pytest tests/test_k8s_manifests.py -q'`

Expected: FAIL because `k8s/00-config.yaml` and `k8s/01-storage.yaml` do not exist.

- [ ] **Step 4: Add the ConfigMap and PVC manifests**

Create `recall-config` with the five exact values above. Create three `ReadWriteOnce` claims without a cloud-specific `storageClassName`: `recall-uploads` at `5Gi`, `recall-model-cache` at `5Gi`, and `qdrant-data` at `10Gi`.

- [ ] **Step 5: Run the focused tests and verify they pass**

Run: `docker compose run --rm --build tests sh -c 'pip install --no-cache-dir -r requirements/dev.txt && pytest tests/test_k8s_manifests.py -q'`

Expected: PASS for configuration, storage, and credential-safety assertions.

- [ ] **Step 6: Stop at an uncommitted checkpoint**

Run: `git diff --check && git status --short`

Expected: no whitespace errors; all Task 1 files remain uncommitted.

---

### Task 2: Internal Qdrant StatefulSet

**Files:**
- Modify: `tests/test_k8s_manifests.py`
- Create: `k8s/02-qdrant.yaml`

**Interfaces:**
- Consumes: PVC `qdrant-data` from Task 1.
- Produces: internal headless Service `qdrant` on TCP `6333`; StatefulSet `qdrant` using `qdrant/qdrant:v1.15.1` and mounting `/qdrant/storage`.

- [ ] **Step 1: Write failing Qdrant tests**

Add assertions that the Service is named `qdrant`, uses `clusterIP: None`, selects `app: qdrant`, exposes only port `6333`, and has neither `nodePort` nor `type: LoadBalancer`. Assert the StatefulSet has one replica, `serviceName: qdrant`, the pinned image, PVC `qdrant-data`, mount path `/qdrant/storage`, and TCP readiness/liveness probes on port `6333`.

- [ ] **Step 2: Run the focused test and verify it fails**

Run: `docker compose run --rm --build tests sh -c 'pip install --no-cache-dir -r requirements/dev.txt && pytest tests/test_k8s_manifests.py -q'`

Expected: FAIL because no Qdrant Service or StatefulSet exists.

- [ ] **Step 3: Implement the Qdrant manifest**

Create the Service and StatefulSet in `k8s/02-qdrant.yaml`. Use matching `app: qdrant` labels, one replica, the existing claim, and TCP probes that verify the Qdrant port without exposing it externally.

- [ ] **Step 4: Run the focused test and client-side manifest validation**

Run: `docker compose run --rm --build tests sh -c 'pip install --no-cache-dir -r requirements/dev.txt && pytest tests/test_k8s_manifests.py -q'`

Expected: PASS.

Run: `kubectl apply --dry-run=client --validate=false -f k8s/02-qdrant.yaml`

Expected: the Service and StatefulSet report `created (dry run)`.

- [ ] **Step 5: Stop at an uncommitted checkpoint**

Run: `git diff --check && git status --short`

Expected: no whitespace errors; Task 2 remains uncommitted.

---

### Task 3: Recall API Deployment and internal Service

**Files:**
- Modify: `tests/test_k8s_manifests.py`
- Create: `k8s/03-api.yaml`

**Interfaces:**
- Consumes: ConfigMap `recall-config`; PVCs `recall-uploads` and `recall-model-cache`; Service DNS name `qdrant` from Task 2; local image `recall-api:local`.
- Produces: Deployment `recall-api` and internal ClusterIP Service `recall-api` on TCP `8000`.

- [ ] **Step 1: Write failing API workload tests**

Assert the Deployment has one replica, image `recall-api:local`, `imagePullPolicy: IfNotPresent`, port `8000`, and `envFrom.configMapRef.name: recall-config`. Assert exact PVC mounts: `recall-uploads` at `/data/uploads` and `recall-model-cache` at `/models`.

Assert the probes have these contracts:

```python
assert startup["httpGet"] == {"path": "/health", "port": 8000}
assert startup["failureThreshold"] * startup["periodSeconds"] >= 600
assert readiness["httpGet"] == {"path": "/health", "port": 8000}
assert liveness["tcpSocket"] == {"port": 8000}
```

Assert the Service selects `app: recall-api`, maps port `8000` to target port `8000`, and is not a NodePort or LoadBalancer.

- [ ] **Step 2: Run the focused test and verify it fails**

Run: `docker compose run --rm --build tests sh -c 'pip install --no-cache-dir -r requirements/dev.txt && pytest tests/test_k8s_manifests.py -q'`

Expected: FAIL because the API Deployment and Service do not exist.

- [ ] **Step 3: Implement the API manifest**

Create `k8s/03-api.yaml` with the exact image, configuration, volumes, ports, and probe contracts above. Keep the Service internal; public access is deferred.

- [ ] **Step 4: Run the focused test and client-side manifest validation**

Run: `docker compose run --rm --build tests sh -c 'pip install --no-cache-dir -r requirements/dev.txt && pytest tests/test_k8s_manifests.py -q'`

Expected: PASS.

Run: `kubectl apply --dry-run=client --validate=false -f k8s/03-api.yaml`

Expected: the Deployment and Service report `created (dry run)`.

- [ ] **Step 5: Run the existing unit suite and lint**

Run: `docker compose run --rm --build tests`

Expected: all tests pass and Ruff reports no errors.

- [ ] **Step 6: Stop at an uncommitted checkpoint**

Run: `git diff --check && git status --short`

Expected: no whitespace errors; Task 3 remains uncommitted.

---

### Task 4: Kustomize bundle, CLI smoke Job, and Minikube verification

**Files:**
- Modify: `tests/test_k8s_manifests.py`
- Create: `k8s/04-smoke-job.yaml`
- Create: `k8s/kustomization.yaml`
- Modify: `README.md`

**Interfaces:**
- Consumes: Service `recall-api`; local images `recall-api:local` and `recall-cli:local`; sample PDF already included by `Dockerfile.cli`.
- Produces: Kustomize bundle for the four manifest files; Job `recall-smoke` running `demo --top-k 1`; reproducible local Minikube commands.

- [ ] **Step 1: Write failing bundle and Job tests**

Assert `k8s/kustomization.yaml` lists `00-config.yaml`, `01-storage.yaml`, `02-qdrant.yaml`, `03-api.yaml`, and `04-smoke-job.yaml` exactly once. Assert the Job uses image `recall-cli:local`, `imagePullPolicy: IfNotPresent`, environment `API_URL=http://recall-api:8000`, and arguments `demo --top-k 1`.

- [ ] **Step 2: Run the focused test and verify it fails**

Run: `docker compose run --rm --build tests sh -c 'pip install --no-cache-dir -r requirements/dev.txt && pytest tests/test_k8s_manifests.py -q'`

Expected: FAIL because the Job and Kustomize bundle do not exist.

- [ ] **Step 3: Add the Job and Kustomize bundle**

Create a `batch/v1` Job with `backoffLimit: 2` and the exact image, environment, and arguments above. Create the Kustomize file with `apiVersion: kustomize.config.k8s.io/v1beta1` and `kind: Kustomization`.

- [ ] **Step 4: Document local Kubernetes execution**

Add a `Kubernetes with Minikube` section to `README.md` containing these operations in order: build the API and CLI images; start Minikube with at least 4 GiB memory; load both images; apply `k8s/` with Kustomize; wait for Qdrant and the API; run and inspect the smoke Job; port-forward the internal API for local use; delete and recreate the API pod; rerun a search to demonstrate persistence; clean up the Kubernetes resources without deleting Minikube storage unintentionally.

Explicitly state that this milestone is local-only, has no public endpoint, and contains no AWS credentials.

- [ ] **Step 5: Validate the complete bundle without mutating a cluster**

Run: `kubectl kustomize k8s >/tmp/recall-k8s.yaml`

Expected: rendered YAML containing one ConfigMap, three PVCs, two Services, one StatefulSet, one Deployment, and one Job.

Run: `kubectl apply --dry-run=client --validate=false -k k8s`

Expected: every resource reports `created (dry run)`.

- [ ] **Step 6: Run all static verification**

Run: `docker compose run --rm --build tests && git diff --check`

Expected: all tests pass, Ruff reports no errors, and the diff has no whitespace errors.

- [ ] **Step 7: Reverify the Docker and Compose baseline**

With the user's authorization to control local Docker, run:

```sh
docker compose build api cli tools tests
docker compose up -d --wait --wait-timeout 600 api qdrant
docker compose run --rm tools python scripts/integration_smoke.py --api-url http://api:8000
```

Expected: every project image builds, the core services become healthy, and the integration script prints `PASS`.

- [ ] **Step 8: Use the user's Minikube session for end-to-end verification**

With the user's authorization to control local Docker/Kubernetes, run the README commands. Expected evidence: both pods become ready, the smoke Job completes, its logs show the sample PDF was indexed and searched, the local port-forward returns a ready `/health`, and search still works after API pod replacement.

- [ ] **Step 9: Present the uncommitted implementation for approval**

Show `git status --short`, summarize test and Minikube evidence, and ask for explicit approval before creating any commit.
