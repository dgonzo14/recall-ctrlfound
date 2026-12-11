# Evaluating search quality

The benchmark compares keyword search (SQLite BM25), Recall’s vector search, and optional reranking on the same two synthetic PDFs. The [fixtures](../scripts/eval_questions.json) contain eight topics, each asked once in course terms and once in ordinary language. An **answer hit** requires the expected source page and the labelled excerpt, not just the correct page.

## Reproduce the comparison

Use Bash or Zsh with Docker Compose, from the repository root. This command uses a separate project and non-default host ports. A fresh collection avoids mixing old uploads with the benchmark data. Set `RERANK=0` to skip the optional reranker; the default compares all three methods.

```bash
(
  set -e
  export QDRANT_COLLECTION="recall_eval_$(date +%s)"
  export UI_PORT=13000 API_PORT=18080 QDRANT_PORT=16333 KAFKA_PORT=19093
  args=()
  if [ "${RERANK:-1}" = 1 ]; then args+=(--rerank); fi
  compose_eval() { docker compose -p recall-eval -f compose.yaml -f compose.kafka.yaml "$@"; }
  compose_eval up --build -d --wait --wait-timeout 600
  for attempt in $(seq 1 120); do
    if compose_eval logs --no-color worker | grep -Fq "for collection $QDRANT_COLLECTION"; then
      mkdir -p output
      compose_eval run --rm --build -v ./output:/app/output tools \
        python -m scripts.evaluate_search --collection "$QDRANT_COLLECTION" "${args[@]}"
      exit
    fi
    sleep 1
  done
  echo "Worker did not become ready. Check the recall-eval service logs." >&2
  exit 1
)
```

Read `output/search-evaluation.md` for the summary and `output/search-evaluation.json` for per-query results. The report separates indexing time from warm query time and reports how often expected answers appear at ranks 1, 3, and 5. Stop the separate stack when done:

```sh
docker compose -p recall-eval -f compose.yaml -f compose.kafka.yaml down
```

## Interpret the results

The team’s course report recorded 10/16 first-result answer hits for plain Recall, 13/16 for BM25, and 14/16 for reranked Recall. Treat these as results from the two sample PDFs, not a general claim that one method wins. A one-question difference is a weak basis for choosing a default. If publishing exact timings, include the raw output, run configuration, and hardware; Recall’s warm timing includes HTTP, whereas BM25 runs in the evaluator. These do not isolate search-engine speed.
