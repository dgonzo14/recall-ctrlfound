# Security and data handling

Recall is intended for trusted local use. The current build does not authenticate users or isolate their documents. Do not expose it publicly or upload private, copyrighted, or identifiable material to a shared instance. Use the synthetic sample PDFs for demonstrations.

- Leave Compose's API, UI, database, and broker bound to loopback. Keep Minikube Services internal and use a local port-forward.
- Do not commit `.env` files, private PDFs, credentials, cloud exports, volume contents, or infrastructure identifiers. `.env.example` contains non-secret local settings. The default local setup needs no cloud credentials.
- Treat a committed credential as exposed. Revoke or rotate it first, then follow [GitHub’s sensitive-data removal guidance](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository). Removing a file from the latest commit alone does not remove historical copies.
- Before operating Recall as a shared service, add authentication, authorization for each document, HTTPS, request limits, and policies for storage, deletion, and backups.
