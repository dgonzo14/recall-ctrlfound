# Recall

AWS URL: http://54.85.201.147

**Find the page you’re looking for, even when you don’t remember the wording.**

Suppose you remember learning how to find neighborhoods within a ten-minute drive of a hospital, but not the term *service area*. Ask Recall in your own words. It searches your uploaded PDFs for relevant passages, shows the source page, and lets you open the original PDF at the match.

Recall was built for **CSE 4207: Cloud Computing at Washington University in St. Louis** by Melita Ocampo, Diego Gonzalez, Georges Gewargis, and Yusong Ming.

![Recall opens a search result in the original PDF and highlights the matching passage](docs/images/recall-search-highlight.png)

## Try it locally

You’ll need Git and Docker with Compose v2.20 or later. On Windows, start Docker Desktop in Linux container mode. The first build downloads dependencies and the embedding model, so allow several minutes and a few GB of disk space. No GPU, paid API key, or AWS account is required.

```sh
git clone https://github.com/dgonzo14/recall-ctrlfound.git
cd recall-ctrlfound
docker compose up --build -d --wait --wait-timeout 600
```

1. Open <http://localhost:3000>.
2. Upload [the sample GIS lecture notes](samples/GEOS210_GIS_Lecture_Notes.pdf). Wait until the document is ready; it contains 15 pages and 60 searchable passages.
3. Select that PDF, leave **Rerank results** off, and ask: **How can I find neighborhoods within a ten-minute drive of a hospital?**
4. The expected top result is **page 11**. Select **Open PDF** to see the highlighted passage in context.

The search returns original text rather than generating an answer. The similarity score ranks passages; it is not a confidence percentage. Recall accepts text-based PDFs up to 25 MiB. Scanned pages need OCR before they can be searched.

To try the terminal client:

```sh
docker compose run --rm --build cli demo --top-k 1
```

This CLI example uses the separate four-page cloud computing sample. To stop the local stack while keeping the PDFs and index, run `docker compose down` without `-v`.

## How it works

The browser and CLI both talk to a FastAPI service. Recall turns text into vectors using a local MiniLM model and uses Qdrant to find passages close to the question. The result retains its filename and page number. An optional second model reranks the best candidates.

The quick start indexes inside the API to keep the local setup small. The **Minikube project deployment** separates that work: the API saves the PDF and sends Kafka a job, then a worker indexes it in the background. The PDF, index, broker data, and model cache are stored outside the application pods.

## Review or reproduce the project

| If you want to… | Start here |
| --- | --- |
| See the system and follow an upload or search | [Architecture and API](ARCHITECTURE.md) |
| Run Kafka on Compose or reproduce the Minikube deployment and recovery checks | [Deployment guide](docs/DEPLOYMENT.md) |
| Understand or rerun the keyword, semantic, and reranked search comparison | [Evaluation guide](docs/EVALUATION.md) |
| Run the frontend locally | [Frontend guide](frontend/README.md) |

## Project limits

This is a local-first course project with no sign-in or per-user document isolation. Run it on a trusted machine, keep its ports private, and use the synthetic samples for a shared walkthrough. The Kubernetes setup demonstrates recovery on one node; it is not a highly available or managed cloud service. See [Security](SECURITY.md) before exposing a deployment.
