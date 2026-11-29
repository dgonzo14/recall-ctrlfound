"""HTTP boundary shared by the CLI and a future Streamlit interface."""

from pathlib import Path
import time
from urllib.parse import urlsplit

import httpx


class RecallError(Exception):
    """An actionable error that can be shown without a traceback."""


class ApiClient:
    def __init__(self, api_url: str, *, http_client=None):
        try:
            parsed = urlsplit(api_url)
        except ValueError as exc:
            raise RecallError("API URL is invalid. Use an address such as http://localhost:8000.") from exc
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise RecallError("API URL must start with http:// or https:// and include a host.")
        self.api_url = api_url.rstrip("/")
        self._owns_client = http_client is None
        self._http = http_client if http_client is not None else httpx.Client(
            base_url=self.api_url, timeout=httpx.Timeout(240, connect=3), trust_env=False
        )

    def __enter__(self):
        return self

    def __exit__(self, *args):
        if self._owns_client:
            self._http.close()

    def _request(self, method: str, path: str, *, timeout: float = 240, **kwargs) -> dict:
        try:
            response = self._http.request(method, path, timeout=httpx.Timeout(timeout, connect=min(3, timeout)), **kwargs)
        except httpx.TimeoutException as exc:
            detail = "PDF processing may still be running; check 'documents' before uploading again." if path == "/documents" and method == "POST" else "Check that the API and Qdrant are running."
            raise RecallError(f"Request to {self.api_url} timed out. {detail}") from exc
        except httpx.RequestError as exc:
            raise RecallError(
                f"Cannot reach Recall at {self.api_url}. Start Docker Desktop and run 'docker compose up -d'."
            ) from exc
        try:
            body = response.json()
        except ValueError as exc:
            raise RecallError("The API returned an unreadable response. Check the API URL and logs.") from exc
        if not isinstance(body, dict):
            raise RecallError("The API returned an unexpected response. Check the API URL.")
        # Health intentionally returns 503 while the API is alive but search is unavailable.
        if path == "/health" and response.status_code in {200, 503}:
            if not isinstance(body.get("ready"), bool):
                raise RecallError("The health response is missing a readiness status.")
            return body
        if not response.is_success:
            detail = body.get("detail", f"Request failed with HTTP {response.status_code}.")
            if isinstance(detail, list):
                detail = "; ".join(str(item.get("msg", "Invalid input")) for item in detail)
            raise RecallError(str(detail))
        return body

    def health(self, *, timeout: float = 5) -> dict:
        return self._request("GET", "/health", timeout=timeout)

    def wait_until_ready(self, seconds: float, *, progress=None) -> dict:
        deadline = time.monotonic() + seconds
        last_detail = ""
        while True:
            try:
                health = self.health(timeout=min(5, max(.1, deadline - time.monotonic())) if seconds else 5)
                if health["ready"]:
                    return health
                detail = health.get("detail", "Search is not ready.")
                if health.get("phase") == "error":
                    raise RecallError(f"API initialization failed: {detail} Restart the API after fixing the cause.")
            except RecallError as exc:
                detail = str(exc)
                if detail.startswith("API initialization failed:"):
                    raise
            if seconds == 0:
                raise RecallError(f"{detail} Use '--wait 600' before the command to wait for startup.")
            if detail != last_detail and progress is not None:
                progress(f"Waiting for Recall: {detail}")
            last_detail = detail
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RecallError(f"Recall was not ready within {seconds:g}s. Last state: {detail}")
            time.sleep(min(1, remaining))

    def ingest(self, pdf: Path, *, progress=None) -> dict:
        try:
            with pdf.open("rb") as stream:
                result = self._request("POST", "/documents", files={
                    "file": (pdf.name, stream, "application/pdf")
                })
        except OSError as exc:
            raise RecallError(f"Cannot read PDF: {pdf}. {exc.strerror or exc}") from exc
        if result.get("status") == "queued" and result.get("document_id"):
            document_id = result["document_id"]
            if progress is not None:
                progress(f"Queued {pdf.name} in Kafka. Waiting for the indexing worker...")
            result = self._wait_for_indexing(document_id)
        document = result.get("document", {})
        if document.get("status") != "ready" or not document.get("document_id"):
            raise RecallError("The API did not confirm completed indexing. Check 'documents' before retrying.")
        return result

    def _wait_for_indexing(self, document_id: str) -> dict:
        deadline = time.monotonic() + 240
        while (remaining := deadline - time.monotonic()) > 0:
            result = self._request("GET", f"/documents/{document_id}", timeout=min(5, remaining))
            if result.get("status") == "ready":
                return {"document": result.get("document") or {}, "duplicate": False,
                        "message": "Ready. All passages have been indexed."}
            if result.get("status") == "failed":
                raise RecallError(result.get("message") or "The worker could not index this PDF.")
            if result.get("status") != "pending":
                raise RecallError("The API returned an unexpected indexing status.")
            time.sleep(min(1, max(0, deadline - time.monotonic())))
        raise RecallError(f"Document {document_id} is still pending. Check the worker logs before reuploading.")

    def documents(self) -> dict:
        return self._request("GET", "/documents", timeout=15)

    def search(
        self, question: str, *, top_k: int = 3, document_id: str | None = None, rerank: bool = False
    ) -> dict:
        payload = {"question": question, "top_k": top_k}
        if document_id is not None:
            payload["document_id"] = document_id
        if rerank:
            payload["rerank"] = True
        return self._request("POST", "/search", timeout=60, json=payload)
