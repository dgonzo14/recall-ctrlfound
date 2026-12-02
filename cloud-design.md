# Recall Cloud Design: Containers and Kubernetes

## Intent

Define how Recall is packaged as Docker images, how those images run as
containers today, and how the same components will map to Kubernetes later.
The original design stopped before choosing or configuring a cloud provider.
The AWS section at the end now records the proposed EC2 deployment and the
differences from the earlier lab environment. It remains a proposal until the
cost and access scope are approved.

## Goals

- Keep the existing FastAPI, Qdrant, CLI, and optional Kafka components
  reproducible in containers.
- Preserve uploaded PDFs, vector data, and the embedding-model cache when
  containers restart.
- Give each container one clear responsibility.
- Describe a Kubernetes target that preserves the current application
  behavior and health checks.

## Non-goals for this design

- AWS accounts, EC2 instances, IAM roles, access keys, or S3 buckets.
- Public IP addresses, domains, TLS, firewalls, or load balancers.
- Image registries, CI/CD, release automation, backups, or monitoring.
- A production deployment procedure or cost estimate.

Those decisions will be added in a later cloud deployment design.

## Approaches considered

### Docker only

Documenting only the current images and Compose services would be the smallest
scope, but it would not establish how the application moves to Kubernetes.

### Kubernetes first

Designing directly around Kubernetes would skip the working Docker and Compose
baseline. It would also make local development and troubleshooting more
complicated than necessary.

### Selected: Docker and Compose first, then Kubernetes

The existing Dockerfiles and Compose services remain the executable baseline.
Kubernetes resources will be a direct mapping of those tested containers,
environment variables, volumes, ports, and health checks. This follows the lab
sequence: build the container image first, verify the running containers, and
then orchestrate them with Kubernetes.

## Differences from the lab procedures

This project keeps the sequence from Labs 3 and 4: define Docker images,
run the containers, create Kubernetes YAML, apply the resources to Minikube,
and demonstrate that Kubernetes recreates a deleted pod. The implementation is
not an exact copy of the movie API labs because Recall has more components and
different storage requirements.

### Differences from Lab 3: Docker

- Lab 3 packages one movie API image. Recall keeps separate API, CLI, and tools
  images so the long-running server does not carry command-line or test-only
  responsibilities.
- Lab 3 runs one container directly with `docker run`. Recall uses Docker
  Compose because the API depends on a separate Qdrant container and persistent
  volumes.
- Lab 3 passes AWS and S3 credentials through an external environment file.
  Recall's current search path does not use S3, so this phase has no AWS access
  keys or `envVariables` file. Non-secret settings remain environment variables.
- Lab 3 pushes an image to Docker Hub and deploys it on EC2. Registry publishing
  and EC2 deployment are deferred until the later AWS design.
- The lab warns about building an image for the EC2 processor architecture.
  Recall will make the same platform decision when its AWS instance type and
  image registry are selected.

### Differences from Lab 4: Kubernetes

- Lab 4 deploys a single stateless movie application. Recall deploys the API as
  a Deployment and Qdrant as a StatefulSet because vector data must retain a
  stable persistent identity.
- Lab 4 demonstrates three interchangeable replicas. Recall keeps one replica
  per workload for the local demo. The API and worker share storage on a
  single node.
- Lab 4 uses a NodePort Service and `minikube service` for local browser access.
  Recall keeps its Services internal and uses `kubectl port-forward`
  for local access; public exposure belongs to the later cloud design.
- Lab 4 requires a Secret for AWS credentials. Recall does not create an empty
  or placeholder runtime Secret because this phase has no sensitive settings.
  A Secret will be added only when a real secret-consuming feature is designed.
- Recall adds PersistentVolumeClaims for uploads, the model cache, and Qdrant
  vectors. The Lab 4 movie API does not need these three durable data stores.
- Recall adds startup, readiness, and liveness probes. The embedding model can
  take several minutes to load, so Kubernetes must distinguish startup from a
  failed process and from a service that is ready for search traffic.
- Recall includes a one-shot CLI Job and a Kustomize bundle in addition to the
  individual YAML resources. These make the existing command-line demo and the
  complete manifest set repeatable in Minikube.

These differences preserve the intent of the lab exercises while adapting the
procedure to Recall's actual containers, state, and readiness behavior.

## 1. Docker images

### API image

`Dockerfile.api` builds the long-running Recall API image. It contains FastAPI,
PDF processing, the local MiniLM embedding model runtime, and the Qdrant client.
The container starts one Uvicorn worker on port `8000`.

The API image must remain independent of the CLI image. It owns ingestion,
embedding generation, document metadata, and semantic search.

### CLI image

`Dockerfile.cli` builds a lightweight command-line client. It communicates with
the API over HTTP and does not load the embedding model or connect directly to
Qdrant. It is a short-lived container that exits after each command.

### Tools image

`Dockerfile.tools` builds a short-lived verification image. It runs integration
checks and optional Kafka smoke tests without adding test dependencies to the
production API image.

### External images

Qdrant and Kafka use versioned upstream images rather than project-specific
Dockerfiles:

- `qdrant/qdrant:v1.15.1`
- `apache/kafka:3.9.1`

The base Compose configuration uses synchronous ingestion. Add
`compose.kafka.yaml` to queue indexing jobs and run the worker.

## 2. Container topology

Docker Compose is the current source of truth for how the containers connect.

```text
One-shot CLI container
        |
        | HTTP
        v
FastAPI container ---- Qdrant container
        |                     |
        |                     +-- qdrant_data volume
        +-- uploads volume
        +-- model_cache volume
```

In Kafka mode the API publishes indexing jobs to the broker. The worker
uses the same uploads and model cache as the API and stores vectors in Qdrant.

### Long-running containers

- `api` serves the HTTP API and restarts unless stopped.
- `qdrant` stores and searches embedding vectors and restarts unless stopped.
- `kafka` and `worker` run when the Kafka Compose file is included. The API
  publishes jobs to Kafka, and the worker reads shared uploads and writes
  vectors to Qdrant.

### Short-lived containers

- `cli` performs a user command and exits.
- `tools` runs an integration or infrastructure check and exits.
- `tests` runs unit tests and lint checks and exits.

### Networking

The API reaches Qdrant at `http://qdrant:6333` on the private Compose network.
The CLI and tools containers reach the API at `http://api:8000`. Qdrant should
not be treated as a user-facing service.

### Persistent data

- `uploads` stores original PDF files and document manifests.
- `qdrant_data` stores vector collections.
- `model_cache` stores downloaded model files so normal restarts do not download
  them again.
- `kafka_data` stores optional broker data.

Routine restarts must retain these volumes. Removing volumes is a destructive
cleanup operation, not a normal stop procedure.

### Health behavior

The API health check calls `GET /health`. Recall is ready only after its storage
is writable, Qdrant responds, and the embedding model has loaded. Kubernetes
must preserve this distinction between a running process and a ready service.

## 3. Kubernetes deployment

The Minikube manifests run the same Kafka upload and search flow as the
Kafka-enabled Compose setup. The browser uploads to the API; the API saves
the PDF and queues a job. The worker reads the saved PDF and writes the
searchable passages to Qdrant.

### Workload mapping

| Container role | Kubernetes resource | Reason |
| --- | --- | --- |
| Recall API | Deployment | Long-running, stateless process with data mounted separately |
| Web UI | Deployment | Serves the browser and forwards requests to the API Service |
| Indexing worker | Deployment | Consumes Kafka jobs and reads PDFs from the shared volume |
| Kafka | StatefulSet | Keeps the broker identity, jobs, and offsets across restarts |
| Qdrant | StatefulSet | Long-running service whose stored vectors must survive pod replacement |
| CLI smoke test | Job | Optional check that runs to completion |

### Services

- A headless ClusterIP Service exposes Qdrant only inside the cluster.
- A ClusterIP Service exposes the Recall API to other cluster workloads.
- The UI proxies through that Service. Forwarding the UI on loopback keeps
  the browser connected to its UI pod when only the API pod is replaced.
- The Kafka Service is internal to the cluster.

### Configuration

A ConfigMap supplies `KAFKA_BOOTSTRAP_SERVERS`, `QDRANT_URL`,
`QDRANT_COLLECTION`, `UPLOAD_DIR`, and `MODEL_CACHE` to the API and worker.
No AWS credentials or other cloud secrets belong in the Kubernetes manifests.

### Persistent storage

PersistentVolumeClaims store the shared PDFs and model cache, the Qdrant
index, and Kafka's log and offsets. The Minikube setup uses local claims.

### Probes

- A startup probe allows enough time for the API to download or load its model.
- A readiness probe uses `GET /health` and prevents traffic until Qdrant and the
  model are ready.
- A liveness probe checks that the API process remains responsive without
  incorrectly restarting it during normal model initialization.
- Qdrant receives its own readiness and liveness checks.

### Scaling constraints

This setup uses one node and one replica per workload. Multiple nodes need
storage that both the API and indexing worker can mount. More API replicas,
Kafka partitions and consumers, and broker replication each need separate
testing before this is suitable for a shared deployment.

## Acceptance criteria for this phase

- All project Docker images build successfully.
- The core Compose services become healthy.
- A CLI container can ingest a sample PDF and retrieve a source passage.
- Stored documents remain searchable after normal API and Qdrant restarts.
- Kubernetes resource definitions can represent the API, Qdrant, configuration,
  persistent storage, internal services, and probes described above.
- No cloud credentials appear in images or committed Kubernetes files.

## Deferred decisions

TLS, a domain name, automated backups, a production image registry, CI/CD, and
a managed Kubernetes service remain deferred.

## 4. Proposed AWS EC2 deployment

### Lab settings found in the existing AWS account

The previous lab deployment in `us-east-1` uses a running EC2 instance named
`4207`, the `4208cloud` key pair, the `updated4207` instance role, and the
`launch-wizard-1` security group. The role has the AWS-managed
`AmazonS3ReadOnlyAccess` policy. The security group allows TCP ports 22, 80,
443, 8000, and 8001 from `0.0.0.0/0`.

### Selected deployment

- Reuse the existing Amazon Linux 2023 x86_64 `4207` EC2 instance in
  `us-east-1`; do not launch a second instance.
- Remove the earlier Lab 1 server and Lab 3 movie container after saving a
  recovery archive on the instance. This frees ports 8000 and 8001 while
  keeping the old coursework recoverable.
- Retain the existing `4208cloud` key pair and `updated4207` instance role.
  The role already has `AmazonS3ReadOnlyAccess`, matching the Lab 2 procedure,
  although Recall currently does not call S3 and will not receive static AWS
  access keys.
- Build the images on the EC2 host so they match its x86_64 processor
  architecture. The lab host's Amazon Linux repositories do not provide the
  Docker Compose plugin, so start the API and Qdrant with explicit
  `docker run` commands, a private Docker network, named volumes, and
  `unless-stopped` restart policies. This follows Lab 3's direct-container
  procedure without installing an unverified privileged plugin.
- Keep Qdrant on the private Docker network. Publish the Recall API on the
  existing application port after verifying the service locally.
- Keep uploads, vectors, and the model cache in named Docker volumes on the EC2
  root volume. The AWS deployment runs the containers directly, and Minikube
  provides a separate local Kubernetes deployment.
- The current instance has only 913 MiB of usable memory, no swap, and an 8 GiB
  root volume. Recall may require a small swap file for installation and could
  still be slow or unstable. Resizing this same instance to `t3.medium` and
  expanding its volume remain fallback actions that require separate approval
  because they increase the ongoing AWS cost.

### Differences from the lab AWS procedures

- Lab 2 attaches account-wide S3 read access because its application reads S3.
  Recall has no S3 code path, so the proposed instance receives no unused S3
  permission and no static AWS access keys.
- The existing lab security group exposes SSH and multiple application ports
  to `0.0.0.0/0`. Reusing the instance also reuses that group initially; Recall
  does not expose Qdrant, and tightening the inherited rules is a separate
  security change rather than silently altering access used by earlier labs.
- Lab 3 deploys a single image from Docker Hub. Recall builds its API and CLI
  images on EC2 and runs the API and Qdrant on a private Docker network with
  persistent volumes.
- Recall first attempts the lab's existing `t3.micro` with swap rather than
  launching another instance. A same-instance resize is the fallback if the
  health and smoke tests show memory pressure.
- Labs 4 and 5 demonstrate Kubernetes locally. Recall keeps that procedure and
  its manifests, but does not pretend that one EC2-hosted Minikube node is a
  production Kubernetes cluster.

### Approval boundary

The existing instance, IAM role, key pair, and security group are retained.
Stopping or resizing the instance, expanding its EBS volume, or changing IAM
or security-group access require explicit approval before those actions.

### Deployed state on the reused instance

- The previous Lab 1 files, virtual environment, Lab 3 movie container, and
  movie image were removed after being archived as
  `/home/ec2-user/previous-labs-backup-20261117.tar.gz`.
- The Recall source is stored at `/home/ec2-user/recall-ctrlfound`.
- `recall-api:ec2` and `recall-cli:ec2` were built on the x86_64 instance.
- `recall-api` and `recall-qdrant` run on the private `recall-net` Docker
  network with persistent `recall-uploads`, `recall-model-cache`, and
  `recall-qdrant-data` volumes.
- The API binds to `0.0.0.0:8000` on EC2, and the inherited security group
  allows TCP port 8000 from `0.0.0.0/0`. Anyone who knows the instance's public
  address can therefore use the API and Swagger interface without an SSH key.
  Qdrant remains private on the Docker network and is not published on the
  host.
- A 1 GiB swap file is active and listed in `/etc/fstab`. Both containers use
  `unless-stopped`, so Docker restarts them after a normal host reboot.
- The live health check reported API, Qdrant, and embeddings ready. The CLI
  indexed the four-page sample PDF, retrieved the expected page-1 passage,
  then repeated the query after both containers restarted and reported the
  document as already indexed.

> **Small-instance warning:** Keep this deployment on the existing
> `t3.micro`; do not resize it to a larger instance for the expected light
> course-notes workload. This choice assumes only a small number of PDFs and
> low request concurrency. The instance has limited memory and disk space, so
> monitor swap usage, free disk space, container restarts, and `/health` before
> uploading additional notes. If uploads or concurrent searches grow enough to
> cause slow responses, repeated restarts, or storage pressure, reassess the
> instance size instead of treating the current capacity as production-ready.

> **Public-access warning:** The Recall API currently has no authentication,
> authorization, upload quota, or TLS. Public visitors can search the existing
> index and upload PDFs that consume the limited `t3.micro` memory and disk.
> This exposure is appropriate only for a short, supervised course demo. Check
> disk and container health regularly, and remove the public binding or add an
> authentication layer before storing private notes or leaving the service
> online for an extended period.
