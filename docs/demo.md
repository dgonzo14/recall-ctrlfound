# One-minute CLI progress demo

## Prepare

Start Docker Desktop, then run from the repository root:

```sh
docker compose up --build -d --wait --wait-timeout 600
docker compose build cli
docker compose run --rm cli health
```

Complete first-run image/model downloads off camera and use a readable terminal font.
The included PDF is original sample material with four deliberate topic pages.

To show a first ingestion after verification already indexed the sample, choose a
new `QDRANT_COLLECTION` in `.env`, for example `recall_recording_v1`, and run
`docker compose up -d --force-recreate --wait --wait-timeout 600 api`. Existing
collections and volumes remain intact. Otherwise honestly show Already indexed
and explain duplicate reuse.

## Timed presentation

| Time | Action and narration |
| --- | --- |
| 0–8 seconds | “This milestone proves Recall's search pipeline through a CLI: a PDF and question go in, and relevant source passages come out.” |
| 8–20 seconds | Run `docker compose run --rm cli demo --top-k 1`. Show Processing followed by Ready or Already indexed and the counts. Mention local embeddings and Qdrant. |
| 20–45 seconds | Point to the question about a failed machine, the replication passage, filename, and Page 1. Explain that the question paraphrases the notes. |
| 45–60 seconds | “The CLI works end to end. Next we plan Streamlit and Kafka-driven background indexing. Kafka has been tested separately; PDF processing is synchronous today.” |

The demo uses actual ingestion/search endpoints, not prewritten results. To visibly
give a file and question rather than using the shortcut:

```sh
docker compose run --rm cli search "How can an application keep working when a machine fails?" --file samples/cloud-computing-demo.pdf
```

If time permits, run `cli demo --question "How can my database keep its data when its container is replaced?"`
and point to Page 4. One query and a readable reference are sufficient for a minute.
Kafka's terminal smoke test is a separate demonstration.

## Capture 40–45 seconds of useful footage

Record about 5 seconds introducing the terminal/project, 10–12 seconds entering the
command and showing counts, and 25–28 seconds explaining the question/source result.
Hold the result for the final explanation to reach a minute.

Use your usual recorder. If processing is slow, trim the middle of the wait and
label it “processing wait shortened.” Keep actual Processing and completion visible;
do not substitute fabricated output. This repository supplies instructions and
verified text evidence, not a recorded presentation video.
