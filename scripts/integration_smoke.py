"""Black-box verification against a running API, real embeddings, and Qdrant."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import time

import httpx


ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = [
    ("How can an application keep working when a machine fails?", 1, ("replica", "fault")),
    ("What automatically replaces software instances after a cluster node goes offline?", 2, ("orchestrat", "Kubernetes")),
    ("How do services share a stream of work without all handling the same item?", 3, ("consumer group", "partition")),
    ("How can my database keep its data when its container is replaced?", 4, ("volume", "persistent")),
]


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def run_cli(api_url: str, *arguments: str) -> dict:
    completed = subprocess.run(
        [sys.executable, "-m", "recall", "--api-url", api_url, "--json", *arguments],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=300,
    )
    require(completed.returncode == 0, f"CLI failed: {completed.stderr.strip()}")
    return json.loads(completed.stdout)


def wait_for_api(client: httpx.Client, timeout: float) -> dict:
    deadline = time.monotonic() + timeout
    detail = "No response yet."
    while time.monotonic() < deadline:
        try:
            response = client.get("/health", timeout=min(5.0, max(.1, deadline - time.monotonic())))
            health = response.json()
            if response.is_success and health.get("ready"):
                return health
            detail = health.get("detail", str(response.status_code))
        except (httpx.HTTPError, ValueError) as exc:
            detail = str(exc)
        time.sleep(min(1.0, max(0, deadline - time.monotonic())))
    raise RuntimeError(f"API did not become ready within {timeout:g}s. Last state: {detail}")


def verify(args) -> dict:
    content = args.pdf.read_bytes()
    document_id = sha256(content).hexdigest()
    with httpx.Client(base_url=args.api_url.rstrip("/"), timeout=240, trust_env=False) as client:
        health = wait_for_api(client, args.wait)
        print("PASS readiness: API, Qdrant, and embedding model are ready.")
        if not args.search_only:
            uploaded = run_cli(args.api_url, "ingest", str(args.pdf.resolve()))
            require(uploaded["document"]["document_id"] == document_id, "The document ID must match the file hash.")
            require(uploaded["document"]["passage_count"] > 0, "No passages were indexed.")
            require(uploaded["document"]["status"] == "ready", "Upload did not complete indexing.")
            print(f"PASS upload: {uploaded['document']['passage_count']} passages, {uploaded['document']['page_count']} pages.")

        library = run_cli(args.api_url, "documents")
        matching = [d for d in library["documents"] if d["document_id"] == document_id]
        require(len(matching) == 1 and matching[0]["status"] == "ready", "Expected exactly one ready sample document.")
        document = matching[0]
        require(document["page_count"] == 4, "The sample PDF must preserve its four source pages.")
        results = []
        for question, page, terms in QUESTIONS:
            retrieved = run_cli(args.api_url, "search", question, "--document-id", document_id)["results"]
            relevant = [r for r in retrieved if r["document_id"] == document_id and r["page_number"] == page
                        and any(term.lower() in r["text"].lower() for term in terms)]
            require(bool(relevant), f"No relevant sample passage from page {page} in top three for: {question}")
            require(all(r["filename"] == document["filename"] and r["text"].strip() and isinstance(r["score"], (int, float)) for r in relevant), "Missing source text, filename, or similarity score.")
            rank = next(i for i, result in enumerate(retrieved, start=1) if result == relevant[0])
            results.append({"question": question, "expected_page": page, "rank": rank, "score": relevant[0]["score"], "filename": relevant[0]["filename"]})
            print(f"PASS semantic retrieval: page {page}, rank {rank}, cosine {relevant[0]['score']:.4f}.")

        if not args.search_only:
            with tempfile.TemporaryDirectory(prefix="recall-smoke-") as temporary:
                renamed = Path(temporary) / "same-notes-renamed.pdf"
                renamed.write_bytes(content)
                duplicate = run_cli(args.api_url, "ingest", str(renamed))
            require(duplicate["duplicate"], "Reupload must be detected as a duplicate.")
            after = client.get("/documents")
            after.raise_for_status()
            require(after.json()["passage_count"] == library["passage_count"], "Duplicate upload increased the index size.")
            require(duplicate["document"]["filename"] == document["filename"], "Duplicate renamed the canonical source.")
            require(len([d for d in after.json()["documents"] if d["document_id"] == document_id]) == 1, "Duplicate document metadata was created.")
            for payload in ({"question": "   "}, {"question": "test", "top_k": 0}, {"question": "test", "top_k": 11}):
                require(client.post("/search", json=payload).status_code == 422, "Invalid search input was accepted.")
            require(client.post("/documents", files={"file": ("empty.pdf", b"", "application/pdf")}).status_code == 400, "Empty PDF was accepted.")
            require(client.post("/documents", files={"file": ("invalid.pdf", b"not a pdf", "application/pdf")}).status_code == 400, "Invalid PDF was accepted.")
            print("PASS duplicate ingestion and invalid-input checks.")
            single_command = run_cli(args.api_url, "search", QUESTIONS[0][0], "--file", str(args.pdf.resolve()))
            require(single_command["document"]["document_id"] == document_id and single_command["duplicate"], "Single-command file search must reuse its indexed PDF.")
            require(bool(single_command["results"]) and all(r["document_id"] == document_id for r in single_command["results"]), "File-scoped CLI search returned another document.")
            print("PASS single-command PDF search and strict document scope.")
        else:
            print("PASS existing index: searched without uploading or recreating data.")
        return {"passed": True, "interface": "cli", "mode": "search-only" if args.search_only else "full", "document_id": document_id,
                "passage_count": document["passage_count"], "health": health, "queries": results}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default=os.getenv("API_URL", "http://localhost:8000"))
    parser.add_argument("--pdf", type=Path, default=ROOT / "samples" / "cloud-computing-demo.pdf")
    parser.add_argument("--wait", type=float, default=600)
    parser.add_argument("--search-only", action="store_true", help="Never upload: check persistence after restarting services.")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        report = verify(args)
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print("PASS Recall integration smoke test.")
        return 0
    except Exception as exc:
        print(f"FAIL Recall integration smoke test: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
