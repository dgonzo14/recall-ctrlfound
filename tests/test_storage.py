from dataclasses import replace

import pytest
from qdrant_client import QdrantClient, models

from backend.app.config import Settings
from backend.app.schemas import SearchRequest
from backend.app.service import RecallService
from backend.app.vector_store import VectorStore
from conftest import StubEmbedder


def test_durable_index_and_manifests_survive_reopening(tmp_path, tokenizer, sample_pdf):
    settings = Settings(upload_dir=tmp_path / "uploads", model_cache=tmp_path / "models")
    storage = tmp_path / "vectors"
    first_client = QdrantClient(path=str(storage))
    first_store = VectorStore(settings, first_client)
    first_store.initialize(384)
    first_service = RecallService(settings, StubEmbedder(tokenizer), first_store)
    original = first_service.ingest(sample_pdf, "sample.pdf").document
    first_client.close()

    second_client = QdrantClient(path=str(storage))
    try:
        second_store = VectorStore(settings, second_client)
        second_store.initialize(384)
        second_service = RecallService(settings, StubEmbedder(tokenizer), second_store)
        assert second_service.documents().documents == [original]
        assert second_store.count() == original.passage_count
        assert second_service.search(SearchRequest(question="cloud")).results
        assert second_service.ingest(sample_pdf, "renamed.pdf").duplicate
    finally:
        second_client.close()


def test_incompatible_configuration_refuses_to_mix_or_delete(service, sample_pdf):
    service.ingest(sample_pdf, "sample.pdf")
    original_count = service.store.count()
    other_settings = replace(service.settings, chunk_tokens=200)
    incompatible = VectorStore(other_settings, service.store.client)
    with pytest.raises(RuntimeError, match="different indexing configuration"):
        incompatible.initialize(384)
    assert service.store.count() == original_count


def test_incompatible_vector_dimensions_refuse_to_reset_collection(tmp_path):
    settings = Settings(upload_dir=tmp_path)
    client = QdrantClient(":memory:")
    try:
        client.create_collection(settings.collection, vectors_config=models.VectorParams(size=5, distance=models.Distance.COSINE))
        with pytest.raises(RuntimeError, match="different vector schema"):
            VectorStore(settings, client).initialize(384)
        assert client.get_collection(settings.collection).config.params.vectors.size == 5
    finally:
        client.close()


def test_new_collection_has_an_independent_library(service, sample_pdf):
    service.ingest(sample_pdf, "sample.pdf")
    other_settings = replace(service.settings, collection="recording_collection")
    store = VectorStore(other_settings, service.store.client)
    store.initialize(384)
    other = RecallService(other_settings, service.embedder, store)
    assert other.documents().documents == []
    assert other.documents().passage_count == 0
    assert not other.ingest(sample_pdf, "recording.pdf").duplicate
    assert other.documents().documents[0].filename == "recording.pdf"
    assert service.documents().documents[0].filename == "sample.pdf"
