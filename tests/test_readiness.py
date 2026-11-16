from dataclasses import replace

from fastapi.testclient import TestClient

from backend.app.main import create_app


def test_failed_database_does_not_report_ready(api, service, monkeypatch):
    def unavailable():
        raise ConnectionError("Database down")
    monkeypatch.setattr(service.store, "ping", unavailable)
    response = api.get("/health")
    assert response.status_code == 503
    assert response.json()["api"] == "running" and response.json()["ready"] is False
    assert response.json()["phase"] == "degraded"


def test_starting_api_exposes_liveness_and_rejects_ingestion(service, monkeypatch):
    # Delay initialization indefinitely until lifespan is leaving, without loading a model.
    from backend.app import main

    class WaitingStore:
        def __init__(self, settings):
            self.client = self

        def get_collections(self):
            raise ConnectionError("Not ready")

        def close(self):
            pass

    monkeypatch.setattr(main, "VectorStore", WaitingStore)
    settings = replace(service.settings, startup_attempts=2, startup_retry_seconds=.03)
    with TestClient(create_app(settings)) as client:
        response = client.get("/health")
        assert response.status_code == 503 and not response.json()["ready"]
        assert response.json()["api"] == "running"
        assert client.post("/search", json={"question": "cloud"}).status_code == 503
