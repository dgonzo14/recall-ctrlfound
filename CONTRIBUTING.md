# Contributing to Recall

Start with [teammate setup](docs/TEAM_SETUP.md) and [architecture](ARCHITECTURE.md).

1. Pull `main` and create a branch for one change.
2. Keep presentation in `recall/cli.py`, HTTP behavior in `recall/api_client.py`,
   and extraction/model/Qdrant logic in the backend modules.
3. Run `docker compose run --rm --build tests`. For pipeline/API changes, also
   start services and run the real integration command in the README.
4. Update architecture/status docs when a planned milestone becomes implemented.
5. Open a pull request describing behavior, verification, and remaining limitations.

The sample notes are original demo material. Keep private PDFs, volumes, model
weights, local environments, and credentials out of Git. Add focused tests for
changed behavior; use real integration tests to assess semantic retrieval quality.

Streamlit, Kafka indexing workers, recovery/scaling experiments, and Minikube remain
future milestones. Give each separate acceptance evidence before claiming it works.
