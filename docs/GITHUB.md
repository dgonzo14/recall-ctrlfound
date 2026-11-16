# Repository workflow

Repository: [dgonzo14/recall-ctrlfound](https://github.com/dgonzo14/recall-ctrlfound).
The default branch is `main`.

## Repository boundary

The **project is stored at the repository root**. It contains
`README.md`, `compose.yaml`, `ARCHITECTURE.md`, `recall/`, `backend/`, `requirements/`,
`samples/`, `scripts/`, `tests/`, `docs/`, and `.github/`. Neighboring course labs
are outside this milestone.

Git includes source and the original demo PDF/generator. `.gitignore` excludes local
environments, models, `.env`, private notes, caches, scratch files, ZIPs, and data.
`.env.example` contains non-secret defaults. Docker volumes are not in the source tree.

## Working on a change

Clone the repository if needed, then create a focused branch from current `main`:

```sh
git clone https://github.com/dgonzo14/recall-ctrlfound.git
cd recall-ctrlfound
git switch main
git pull --ff-only
git switch -c feat/your-change
```

After implementing and testing the change, review exactly what will be committed:

```sh
git status --short
git add path/to/changed-file
git diff --cached
git diff --cached --check
git commit -m "feat: describe the resulting behavior"
git push -u origin HEAD
```

Replace the example path and message with the actual change. Prefer one coherent
change per commit and a subject that describes its outcome. Use `fix:`, `docs:`, or
`test:` when those fit better. Open a pull request to `main` with verification results.
Do not force-push shared history. Use your own Git identity; a GitHub no-reply email
is suitable when you prefer to keep your personal email out of commit metadata.

## Continuous integration

`.github/workflows/verify.yml` runs on push, pull request, and manual dispatch:

1. Validate Compose and run offline CLI/backend tests plus Ruff.
2. Start FastAPI/Qdrant and wait for usable search readiness.
3. Run the actual CLI demo and integration queries.
4. Verify source references, duplicate reuse, and file-specific search.
5. Restart Qdrant and search without uploading again.

CI needs public Docker/PyPI/Hugging Face downloads, no application secrets, and only
read permission to the repository. It publishes no images or deployments. The remote
run is verified separately from local tests; inspect the repository's
[Actions page](https://github.com/dgonzo14/recall-ctrlfound/actions) for each commit. Kafka's
independent smoke test is optional and is not a dependency of this job.

References: [GitHub Actions](https://docs.github.com/en/actions/tutorials/build-and-test-code/python),
[Compose waiting](https://docs.docker.com/reference/cli/docker/compose/up/), and
[explicit one-shot services with profiles](https://docs.docker.com/compose/how-tos/profiles/).

## Teammate handoff

Give teammates repository access and point them to the README and `docs/TEAM_SETUP.md`.
They use their own local volumes and do not need your environment or model cache.
Use branches and pull requests for changes to the milestone.
