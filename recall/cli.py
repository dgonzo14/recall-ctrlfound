"""Command-line demo: Python -m recall, or docker compose run --rm cli."""

import argparse
import json
import math
import os
from pathlib import Path
import re
import sys
import textwrap

from .api_client import ApiClient, RecallError


SAMPLE_PDF = Path(__file__).resolve().parents[1] / "samples" / "cloud-computing-demo.pdf"
DEMO_QUESTION = "How can an application keep working when a machine fails?"


def result_count(value: str) -> int:
    try:
        count = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Result count must be an integer from 1 to 10.") from exc
    if not 1 <= count <= 10:
        raise argparse.ArgumentTypeError("Result count must be an integer from 1 to 10.")
    return count


def wait_seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Wait time must be a finite, nonnegative number of seconds.") from exc
    if not math.isfinite(seconds) or seconds < 0:
        raise argparse.ArgumentTypeError("Wait time must be a finite, nonnegative number of seconds.")
    return seconds


def document_hash(value: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise argparse.ArgumentTypeError("Document ID must be a lowercase SHA-256 hash (64 hexadecimal characters).")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="recall", description="Search your course notes by meaning.",
        epilog="Put global options (--api-url, --wait, --json) before the command.",
    )
    parser.add_argument("--api-url", default=os.getenv("API_URL", "http://localhost:8000"), help="FastAPI address (default: API_URL or http://localhost:8000).")
    parser.add_argument("--wait", type=wait_seconds, default=0, metavar="SECONDS", help="Wait for model/Qdrant readiness, with a bounded timeout (default: check immediately).")
    parser.add_argument("--json", action="store_true", help="Write machine-readable JSON to stdout; progress and errors go to stderr.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("health", help="Check API, embedding model, and Qdrant readiness.")
    ingest = commands.add_parser("ingest", help="Index one text-based PDF and wait for it to be ready.")
    ingest.add_argument("file", type=Path, metavar="PDF")
    commands.add_parser("documents", help="List the indexed document library.")
    search = commands.add_parser("search", help="Ask a question; optionally upload and search a specific PDF.")
    search.add_argument("question", metavar="QUESTION")
    search.add_argument("--top-k", type=result_count, default=3, metavar="N")
    search.add_argument("--rerank", action="store_true", help="Order the shortlist by MiniLM-L2 relevance.")
    scope = search.add_mutually_exclusive_group()
    scope.add_argument("--file", type=Path, metavar="PDF", help="Index/reuse this PDF, then search only its passages.")
    scope.add_argument("--document-id", type=document_hash, metavar="SHA256", help="Search only this previously indexed document.")
    demo = commands.add_parser("demo", help="Index the bundled demo notes and run a real semantic query.")
    demo.add_argument("--file", type=Path, default=SAMPLE_PDF, metavar="PDF")
    demo.add_argument("--question", default=DEMO_QUESTION)
    demo.add_argument("--top-k", type=result_count, default=3, metavar="N")
    return parser


def _print_document(upload: dict) -> None:
    doc = upload["document"]
    label = "Already indexed" if upload["duplicate"] else "Ready"
    print(f"{label}: {doc['filename']} | {doc['page_count']} pages | {doc['passage_count']} passages")
    print(f"Document ID: {doc['document_id']}")
    if doc.get("skipped_pages"):
        print("Skipped pages without extractable text: " + ", ".join(map(str, doc["skipped_pages"])))


def _print_search(response: dict, *, reranked: bool) -> None:
    print(f"\nQuestion: {response['question']}")
    if not response["results"]:
        print(response["message"])
        return
    if reranked:
        print("Original source passages, ordered by MiniLM-L2 reranker relevance. "
              "Cosine similarity is not a confidence percentage.")
    else:
        print("Original source passages, ordered by cosine similarity (not a confidence percentage).")
    for rank, result in enumerate(response["results"], start=1):
        print(f"\n[{rank}] {result['filename']} | Page {result['page_number']}")
        print(f"Cosine similarity: {result['score']:.4f}")
        print(textwrap.fill(result["text"], width=96))


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    pdf = getattr(args, "file", None)
    if pdf is not None:
        if not pdf.is_file():
            parser.error(f"PDF file not found: {pdf}. For a host file in Docker, mount its folder with -v.")
        if pdf.suffix.lower() != ".pdf":
            parser.error("Choose a text-based file with a .pdf extension.")
    if hasattr(args, "question"):
        args.question = args.question.strip()
        if not args.question:
            parser.error("Enter a question containing some text.")

    def progress(message: str) -> None:
        print(message, file=sys.stderr, flush=True)

    try:
        with ApiClient(args.api_url) as api:
            if args.command == "health":
                body = api.wait_until_ready(args.wait, progress=progress) if args.wait else api.health()
                if args.json:
                    print(json.dumps(body, indent=2))
                else:
                    print(f"{'Ready' if body['ready'] else 'Not ready'}: {body.get('detail', '')}")
                    print(f"API: {args.api_url} | Phase: {body.get('phase', 'unknown')}")
                return 0 if body["ready"] else 1

            api.wait_until_ready(args.wait, progress=progress)
            if args.command == "documents":
                body = api.documents()
                if args.json:
                    print(json.dumps(body, indent=2))
                else:
                    print(f"Library: {len(body['documents'])} documents | {body['passage_count']} searchable passages")
                    if not body["documents"]:
                        print("Your library is empty. Run 'demo' or 'ingest PDF' to get started.")
                    for document in body["documents"]:
                        print(f"\n{document['filename']} | {document['status']} | {document['page_count']} pages | {document['passage_count']} passages")
                        print(f"Document ID: {document['document_id']}")
                return 0

            upload = None
            if pdf is not None:
                progress(f"Processing {pdf.name}...")
                upload = api.ingest(pdf, progress=progress)
            if args.command == "ingest":
                if args.json:
                    print(json.dumps(upload, indent=2))
                else:
                    _print_document(upload)
                return 0

            scope_id = upload["document"]["document_id"] if upload else args.document_id
            rerank = getattr(args, "rerank", False)
            body = api.search(args.question, top_k=args.top_k, document_id=scope_id, rerank=rerank)
            if args.json:
                if upload:
                    body = {**body, "document": upload["document"], "duplicate": upload["duplicate"]}
                print(json.dumps(body, indent=2))
            else:
                if upload:
                    _print_document(upload)
                _print_search(body, reranked=rerank)
            return 0
    except RecallError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Cancelled. If processing started, check 'documents' before retrying.", file=sys.stderr)
        return 130
