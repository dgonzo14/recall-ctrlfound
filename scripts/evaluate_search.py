"""Evaluate Recall and a keyword baseline on the same two sample PDFs."""

import argparse
from collections import Counter
from contextlib import closing
import json
from math import ceil
import os
from pathlib import Path
import re
import sqlite3
from statistics import median
import time

import httpx

from recall.api_client import ApiClient, RecallError


ROOT = Path(__file__).resolve().parents[1]
TOP_K = 5
REPEATS = 5
STOP_WORDS = set(
    "a an and are as at be by can did do does for from had has have how i if in into is it "
    "my of on one or so than that the their them there they this to use was were what when "
    "where which who why will with you your".split()
)
METHODS = {
    "semantic": "Semantic (HTTP API)",
    "keyword": "Keyword BM25 (in process)",
}
QUESTION_TYPES = {"terms": "course_terms", "plain": "everyday_language"}


def index_samples(api, questions):
    health = api.wait_until_ready(600)
    if not health["kafka_ingestion"]:
        raise RuntimeError("Start Recall with compose.kafka.yaml before running this evaluation.")
    deadline = time.monotonic() + 30
    while not health["ingestion_ready"]:
        if time.monotonic() >= deadline:
            raise RuntimeError("Recall search is ready, but Kafka is not ready for uploads.")
        time.sleep(1)
        health = api.health()
    library = api.documents()
    if library["documents"] or library["passage_count"]:
        raise RuntimeError("Use a fresh collection so both searches see only the sample PDFs and uploads are timed.")

    filenames = dict.fromkeys(question["filename"] for question in questions)
    uploads = []
    for filename in filenames:
        start = time.perf_counter()
        result = api.ingest(ROOT / "samples" / filename)
        elapsed_ms = (time.perf_counter() - start) * 1000
        if result["duplicate"]:
            raise RuntimeError(f"Already indexed: {filename}. Run again with a fresh collection.")
        uploads.append({**result["document"], "upload_to_ready_ms": elapsed_ms})
        print(f'Indexed {filename}: {result["document"]["passage_count"]} passages in {elapsed_ms:.0f} ms.')
    return health["model"], uploads


def read_passages(qdrant_url, collection, uploads):
    body = {
        "filter": {"must": [
            {"key": "ready", "match": {"value": True}},
            {"key": "pipeline_id", "match": {"value": uploads[0]["pipeline_id"]}},
        ]},
        "limit": 50,
        "with_payload": ["document_id", "filename", "page_number", "text"],
        "with_vector": False,
    }
    passages = []
    with httpx.Client(base_url=qdrant_url, timeout=15, trust_env=False) as client:
        while True:
            response = client.post(f"/collections/{collection}/points/scroll", json=body)
            response.raise_for_status()
            result = response.json()["result"]
            passages.extend({"passage_id": str(point["id"]), **point["payload"]} for point in result["points"])
            if result["next_page_offset"] is None:
                break
            body["offset"] = result["next_page_offset"]

    expected = {doc["document_id"]: doc["passage_count"] for doc in uploads}
    if Counter(passage["document_id"] for passage in passages) != expected:
        raise RuntimeError("The Qdrant collection does not match the ready evaluation corpus reported by the API.")
    return passages


class KeywordSearch:
    def __init__(self, database, passages):
        self.database = database
        self.database.row_factory = sqlite3.Row
        self.database.execute(
            "CREATE VIRTUAL TABLE passages USING fts5("
            "passage_id UNINDEXED, document_id UNINDEXED, filename UNINDEXED, page_number UNINDEXED, "
            "text, tokenize='porter unicode61')"
        )
        self.database.executemany(
            "INSERT INTO passages VALUES (:passage_id, :document_id, :filename, :page_number, :text)",
            passages,
        )

    def __call__(self, question):
        tokens = dict.fromkeys(re.findall(r"[^\W_]+", question.lower()))
        terms = [f'"{token}"' for token in tokens if len(token) > 1 and token not in STOP_WORDS]
        if not terms:
            return []
        rows = self.database.execute(
            "SELECT * FROM passages WHERE passages MATCH ? ORDER BY bm25(passages), passage_id LIMIT ?",
            (" OR ".join(terms), TOP_K),
        )
        return [dict(row) for row in rows]


def normalize_text(text):
    return " ".join(text.casefold().split())


def labelled_passages(topic, passages):
    page_texts = {
        passage["passage_id"]: normalize_text(passage["text"])
        for passage in passages
        if (passage["filename"], passage["page_number"]) == (topic["filename"], topic["page"])
    }
    quotes = [normalize_text(quote) for quote in topic["evidence"]]
    if not quotes or not all(quotes):
        raise RuntimeError(f'Add answer evidence for topic {topic["id"]}.')
    answer_ids = set()
    for quote in quotes:
        matching = {passage_id for passage_id, text in page_texts.items() if quote in text}
        if not matching:
            raise RuntimeError(f'No indexed passage contains this answer excerpt for {topic["id"]}: {quote!r}')
        answer_ids.update(matching)
    return {"page_rank": set(page_texts), "answer_rank": answer_ids}


def time_searches(question, searches, known, labels):
    timed_runs = {method: [] for method in searches}
    for search in searches.values():
        search(question["question"])
    for _ in range(REPEATS):
        for method, search in searches.items():
            start = time.perf_counter()
            results = search(question["question"])
            elapsed_ms = (time.perf_counter() - start) * 1000
            result_ids = [passage["passage_id"] for passage in results]
            if len(results) > TOP_K or not known.issuperset(result_ids):
                raise RuntimeError(f'{method} returned results outside the benchmark: {question["id"]}.')
            ranks = {
                metric: next((rank for rank, passage_id in enumerate(result_ids, 1) if passage_id in ids), None)
                for metric, ids in labels.items()
            }
            timed_runs[method].append({"latency_ms": elapsed_ms, **ranks, "results": results})
    return [{"question": question, "method": method, "runs": runs} for method, runs in timed_runs.items()]


def evaluate(topics, searches, passages):
    known = {passage["passage_id"] for passage in passages}
    records = []
    for topic in topics:
        labels = labelled_passages(topic, passages)
        for wording, kind in QUESTION_TYPES.items():
            question = {
                "id": f'{topic["id"]}-{wording}', "type": kind, "question": topic["questions"][wording],
                "filename": topic["filename"], "page": topic["page"], "evidence": topic["evidence"],
            }
            records.extend(time_searches(question, searches, known, labels))
    return records


def report_lines(collection, model, uploads, records):
    pages = sum(doc["page_count"] for doc in uploads)
    passages = sum(doc["passage_count"] for doc in uploads)
    questions = len({row["question"]["id"] for row in records})
    lines = [
        "# Recall search evaluation", "",
        f"Small demo corpus of {len(uploads)} bundled PDFs, {pages} pages, and {passages} passages. "
        f"Ran {questions} questions against collection `{collection}` with `{model}` for semantic search.", "",
        "## Retrieval quality", "",
        "A page hit means a result came from the expected PDF page. An answer hit requires that the "
        "result also contain a labelled excerpt that answers both versions of the question. "
        "The benchmark checks that each excerpt exists in the indexed source. "
        "Valid answers outside the labelled excerpts can be missed. "
        "Quality uses the first timed ranking for each question. "
        "Top three matches Recall's default display limit.", "",
        "| Search | Questions | Answer at 1 | Answer in top 3 | Answer in top 5 | Page at 1 | Page in top 5 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    groups = {"All": None, "Course terms": "course_terms", "Everyday language": "everyday_language"}
    for method, label in METHODS.items():
        for group, kind in groups.items():
            runs = [row["runs"][0] for row in records if row["method"] == method
                    and (kind is None or row["question"]["type"] == kind)]
            answer_ranks = [run["answer_rank"] for run in runs]
            page_ranks = [run["page_rank"] for run in runs]
            counts = [answer_ranks.count(1), sum(rank is not None and rank <= 3 for rank in answer_ranks),
                      sum(rank is not None for rank in answer_ranks), page_ranks.count(1),
                      sum(rank is not None for rank in page_ranks)]
            rates = " | ".join(f"{count}/{len(runs)} ({count / len(runs):.1%})" for count in counts)
            lines.append(f"| {label} | {group} | {rates} |")

    lines.extend([
        "", "## Warm search latency", "",
        f"One warm-up and {REPEATS} timed runs per question and method. "
        "The script alternates methods and scores the results after timing. "
        "The API timing includes the HTTP round trip, query embedding, and Qdrant search. "
        "The keyword timing covers a query to already-built local SQLite FTS5. "
        "These timings represent different execution paths. p95 uses the nearest-rank percentile.", "",
        "| Search | Timed queries | Median | p95 |", "| --- | ---: | ---: | ---: |",
    ])
    for method, label in METHODS.items():
        timings = sorted(run["latency_ms"] for row in records if row["method"] == method for run in row["runs"])
        p95 = timings[ceil(.95 * len(timings)) - 1]
        lines.append(f"| {label} | {len(timings)} | {median(timings):.3f} ms | {p95:.3f} ms |")

    lines.extend([
        "", "## Fresh Kafka uploads", "",
        "Sequential client-observed upload-to-ready time includes status polling "
        "at up to one-second intervals.", "",
        "| PDF | Passages | Upload to ready |", "| --- | ---: | ---: |",
    ])
    for doc in uploads:
        lines.append(f'| {doc["filename"]} | {doc["passage_count"]} | {doc["upload_to_ready_ms"] / 1000:.3f} s |')
    lines.extend(["", "## Two retrieval examples", ""])
    lines.extend(example_lines(records))
    return lines


def example_lines(records):
    pairs = [records[index:index + 2] for index in range(0, len(records), 2)]

    def rank_gap(pair):
        semantic, keyword = (row["runs"][0]["answer_rank"] or TOP_K + 1 for row in pair)
        return keyword - semantic

    best_semantic = max(pairs, key=rank_gap)
    best_keyword = min((pair for pair in pairs if pair is not best_semantic), key=rank_gap)
    for pair, preferred in ((best_semantic, 0), (best_keyword, 1)):
        question = pair[0]["question"]
        outcomes = []
        for row in pair:
            run = row["runs"][0]
            answer = f'an answer at rank {run["answer_rank"]}' if run["answer_rank"] else "no labelled answer"
            page = f'a page hit at rank {run["page_rank"]}' if run["page_rank"] else "no page hit"
            outcomes.append(f'{METHODS[row["method"]]} returned {answer} and {page}.')
        yield (f'- **{question["question"]}** Expected {question["filename"]}, page {question["page"]}. '
               f'{" ".join(outcomes)}')
        row = pair[preferred]
        run = row["runs"][0]
        if not run["results"]:
            row = pair[1 - preferred]
            run = row["runs"][0]
        if run["results"]:
            result = run["results"][(run["answer_rank"] or run["page_rank"] or 1) - 1]
            if run["answer_rank"]:
                passage_text = normalize_text(result["text"])
                excerpt = next(quote for quote in question["evidence"] if normalize_text(quote) in passage_text)
            else:
                excerpt = " ".join(result["text"].split())
                if len(excerpt) > 280:
                    excerpt = excerpt[:280].rsplit(" ", 1)[0] + "…"
            yield f'  {METHODS[row["method"]]}, {result["filename"]}, page {result["page_number"]}. "{excerpt}"'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-url", default=os.environ.get("API_URL", "http://localhost:8000"))
    parser.add_argument("--qdrant-url", default="http://qdrant:6333")
    parser.add_argument("--collection", required=True)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "output")
    args = parser.parse_args()
    try:
        topics = json.loads(Path(__file__).with_name("eval_questions.json").read_text(encoding="utf-8"))
        with ApiClient(args.api_url) as api, closing(sqlite3.connect(":memory:")) as database:
            model, uploads = index_samples(api, topics)
            passages = read_passages(args.qdrant_url, args.collection, uploads)
            records = evaluate(topics, {
                "semantic": lambda question: api.search(question, top_k=TOP_K)["results"],
                "keyword": KeywordSearch(database, passages),
            }, passages)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        raw = {"collection": args.collection, "model": model, "uploads": uploads, "queries": records}
        report = report_lines(args.collection, model, uploads, records)
        (args.output_dir / "search-evaluation.json").write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
        (args.output_dir / "search-evaluation.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    except (RecallError, RuntimeError, httpx.HTTPError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"Evaluation failed: {exc}\n")
    print(f"Wrote the report and per-query timings to {args.output_dir}.")


if __name__ == "__main__":
    main()
