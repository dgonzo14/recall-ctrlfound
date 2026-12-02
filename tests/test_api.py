from hashlib import sha256

import pytest
from qdrant_client import models

from backend.app.schemas import SearchRequest
from conftest import make_pdf


def test_readiness_and_empty_index(api):
    health = api.get("/health")
    assert health.status_code == 200
    assert health.json()["api"] == "running" and health.json()["ready"]
    assert health.json()["kafka_ingestion"] is False
    response = api.post("/search", json={"question": "Where are my notes?"})
    assert response.status_code == 200
    assert response.json()["results"] == []
    assert "empty" in response.json()["message"]


def test_upload_metadata_duplicate_and_renamed_upload(api, service, sample_pdf):
    first = api.post("/documents", files={"file": ("../cloud-notes.pdf", sample_pdf, "application/pdf")})
    assert first.status_code == 200
    body = first.json()
    document = body["document"]
    assert document["document_id"] == sha256(sample_pdf).hexdigest()
    assert document["filename"] == "cloud-notes.pdf"
    assert document["page_count"] == 4 and document["passage_count"] > 4
    assert document["status"] == "ready" and not body["duplicate"]
    before = api.get("/documents").json()["passage_count"]
    repeated = api.post("/documents", files={"file": ("renamed.pdf", sample_pdf, "application/pdf")}).json()
    assert repeated["duplicate"]
    assert repeated["document"] == document
    assert api.get("/documents").json()["passage_count"] == before
    assert len(api.get("/documents").json()["documents"]) == 1
    assert (service.settings.upload_dir / f"{document['document_id']}.pdf").read_bytes() == sample_pdf
    assert not list(service.settings.upload_dir.glob("*.tmp"))
    points, _ = service.store.client.scroll(service.settings.collection, limit=100, with_payload=True)
    assert set(p.payload["page_number"] for p in points) == {1, 2, 3, 4}
    assert all(p.payload["document_id"] == document["document_id"] and p.payload["filename"] == "cloud-notes.pdf" and p.payload["text"] for p in points)


def test_empty_middle_page_is_reported_without_shifting_references(api, service):
    content = make_pdf(["replica page one", "", "storage page three"])
    response = api.post("/documents", files={"file": ("mixed.pdf", content, "application/pdf")})
    assert response.status_code == 200
    document = response.json()["document"]
    assert document["skipped_pages"] == [2] and document["page_count"] == 3
    points, _ = service.store.client.scroll(service.settings.collection, limit=10)
    assert {p.payload["page_number"] for p in points} == {1, 3}


@pytest.mark.parametrize("payload", [
    {"question": ""}, {"question": " \n\t "}, {"question": "cloud", "top_k": 0},
    {"question": "cloud", "top_k": 11}, {"question": "cloud", "top_k": 2.5},
    {"question": "cloud", "top_k": True}, {"question": "cloud", "top_k": "3"},
    {"question": "cloud", "top_k": None}, {},
    {"question": "cloud", "document_id": "not-a-hash"},
    {"question": "cloud", "rerank": "true"}, {"question": "cloud", "rerank": None},
])
def test_invalid_search_inputs(api, payload):
    assert api.post("/search", json=payload).status_code == 422


def test_overlong_model_question_is_not_silently_truncated(api):
    assert api.post("/search", json={"question": "one " * 300}).status_code == 422


@pytest.mark.parametrize("name,content,status", [("empty.pdf", b"", 400), ("fake.pdf", b"bad", 400), ("notes.txt", b"text", 400)])
def test_invalid_uploads(api, name, content, status):
    response = api.post("/documents", files={"file": (name, content, "application/pdf")})
    assert response.status_code == status
    assert response.json()["detail"]
    assert api.get("/documents").json()["passage_count"] == 0


def test_blank_pdf_reports_ocr_limitation(api):
    response = api.post("/documents", files={"file": ("scan.pdf", make_pdf([""]), "application/pdf")})
    assert response.status_code == 422 and "OCR" in response.json()["detail"]


def test_incomplete_upsert_stays_hidden_and_retry_repairs(service, sample_pdf, monkeypatch):
    original = service.store.upsert

    def interrupted(document_id, filename, passages, vectors):
        original(document_id, filename, passages[:1], vectors[:1])
        raise RuntimeError("Simulated interruption after first passage")

    monkeypatch.setattr(service.store, "upsert", interrupted)
    with pytest.raises(RuntimeError, match="interruption"):
        service.ingest(sample_pdf, "sample.pdf")
    assert service.store.count(ready=None) == 1 and service.store.count() == 0
    assert service.documents().documents == []
    assert service.search(SearchRequest(question="replica")).results == []
    monkeypatch.setattr(service.store, "upsert", original)
    document = service.ingest(sample_pdf, "sample.pdf").document
    assert service.store.count(ready=None) == service.store.count() == document.passage_count


def test_missing_vectors_are_detected_and_reupload_repairs(api, service, sample_pdf):
    document = service.ingest(sample_pdf, "sample.pdf").document
    points, _ = service.store.client.scroll(service.settings.collection, limit=1)
    service.store.client.delete(service.settings.collection, models.PointIdsList(points=[points[0].id]), wait=True)
    assert api.get("/documents").json()["documents"][0]["status"] == "needs_reupload"
    result = service.ingest(sample_pdf, "renamed.pdf")
    assert not result.duplicate and result.document.filename == "sample.pdf"
    assert service.store.count() == document.passage_count


def test_search_returns_original_sources_and_enforces_limit(api, service, sample_pdf):
    service.ingest(sample_pdf, "sample.pdf")
    result = api.post("/search", json={"question": "cloud", "top_k": 1})
    assert result.status_code == 200 and len(result.json()["results"]) == 1
    passage = result.json()["results"][0]
    assert passage["filename"] == "sample.pdf" and 1 <= passage["page_number"] <= 4
    assert passage["text"] and isinstance(passage["score"], float)


def test_reranking_reorders_the_shortlist_before_truncating(api, service, monkeypatch):
    service.ingest(make_pdf([f"storage page {i}" for i in range(12)]), "notes.pdf")
    request = {"question": "storage"}

    class StubCrossEncoder:
        def predict(self, pairs, **kwargs):
            return [index // 2 for index in range(len(pairs))]

    monkeypatch.setattr("sentence_transformers.CrossEncoder", lambda *args, **kwargs: StubCrossEncoder())
    baseline = api.post("/search", json=request).json()
    assert baseline == api.post("/search", json={**request, "rerank": False}).json()
    candidates = api.post("/search", json={**request, "top_k": 10}).json()["results"]
    assert len(candidates) == 10
    assert baseline["results"] == candidates[:3]
    assert "cosine similarity" in baseline["message"]

    default = api.post("/search", json={**request, "rerank": True}).json()
    assert default["results"] == [candidates[i] for i in (4, 2, 3)]
    assert "MiniLM-L2 reranker" in default["message"]
    full = api.post("/search", json={**request, "rerank": True, "top_k": 10}).json()
    assert full["results"] == [candidates[i] for i in (8, 9, 6, 7, 4, 5, 2, 3, 0, 1)]


def test_reranking_keeps_the_document_scope(api, service, monkeypatch):
    mine = service.ingest(make_pdf([f"storage mine {i}" for i in range(6)]), "mine.pdf").document.document_id
    service.ingest(make_pdf([f"storage other {i}" for i in range(6)]), "other.pdf")

    class ReversingCrossEncoder:
        def predict(self, pairs, **kwargs):
            return list(range(len(pairs)))

    monkeypatch.setattr("sentence_transformers.CrossEncoder", lambda *args, **kwargs: ReversingCrossEncoder())
    request = {"question": "storage", "top_k": 10, "document_id": mine}
    baseline = api.post("/search", json=request).json()["results"]
    reranked = api.post("/search", json={**request, "rerank": True}).json()["results"]
    assert {passage["filename"] for passage in reranked} == {"mine.pdf"}
    assert reranked == baseline[::-1]


def test_reranker_failure_only_affects_requests_that_need_it(api, service, sample_pdf, monkeypatch):
    def unavailable(*args, **kwargs):
        raise OSError("Model files unavailable")

    monkeypatch.setattr("sentence_transformers.CrossEncoder", unavailable)
    request = {"question": "storage", "rerank": True}
    assert api.post("/search", json=request).json()["results"] == []
    service.ingest(sample_pdf, "notes.pdf")
    failed = api.post("/search", json=request)
    assert failed.status_code == 503 and "Reranking failed" in failed.json()["detail"]
    baseline = api.post("/search", json={**request, "rerank": False})
    assert baseline.status_code == 200 and len(baseline.json()["results"]) == 3


def test_get_document_file_serves_pdf_and_validates_id(api, service, sample_pdf):
    document = service.ingest(sample_pdf, "sample.pdf").document
    ok = api.get(f"/documents/{document.document_id}/file")
    assert ok.status_code == 200
    assert ok.headers["content-type"].startswith("application/pdf")
    assert ok.content == sample_pdf

    assert api.get(f"/documents/{'0' * 64}/file").status_code == 404
    assert api.get("/documents/not-a-hash/file").status_code == 422

    (service.settings.upload_dir / f"{document.document_id}.pdf").unlink()
    assert api.get(f"/documents/{document.document_id}/file").status_code == 404
