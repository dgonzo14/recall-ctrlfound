from dataclasses import replace
from hashlib import sha256
from threading import Event
from unittest.mock import Mock
from uuid import uuid4

from confluent_kafka import KafkaError, KafkaException
from fastapi.testclient import TestClient
from httpx import ConnectError, Headers
import pytest
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from backend.app import main, worker
from backend.app.config import INDEX_TOPIC
from backend.app.schemas import IndexJob
from backend.app.service import RecallService
from backend.app.worker import index_job
from recall.api_client import ApiClient


def test_queued_upload_waits_for_worker_and_can_be_reused(service, sample_pdf, tmp_path, monkeypatch):
    settings = replace(service.settings, kafka_bootstrap_servers="kafka:19092")
    producer = Mock()
    jobs = []

    def produce(topic, *, key, value, on_delivery):
        job = IndexJob.model_validate_json(value)
        assert topic == INDEX_TOPIC and key == job.document_id
        assert (settings.upload_dir / f"{key}.pdf").read_bytes() == sample_pdf
        jobs.append(job)
        on_delivery(None, None)

    producer.produce.side_effect = produce
    monkeypatch.setattr(main, "Producer", lambda config: producer)
    with TestClient(main.create_app(settings, service=service)) as api:
        def worker_tick(_delay):
            assert service.store.count() == 0
            index_job(jobs[0], service)

        monkeypatch.setattr("recall.api_client.time.sleep", worker_tick)
        pdf = tmp_path / "notes.pdf"
        pdf.write_bytes(sample_pdf)
        client = ApiClient("http://api", http_client=api)
        uploaded = client.ingest(pdf)
        assert uploaded["document"]["document_id"] == sha256(sample_pdf).hexdigest()
        assert not uploaded["duplicate"]
        assert not list(service.queued_dir.glob("*.txt"))
        count = service.store.count()
        assert count > 0
        assert client.search("cloud", document_id=jobs[0].document_id)["results"]
        assert client.ingest(pdf)["duplicate"]
        assert len(jobs) == 1 and service.store.count() == count


def test_worker_records_permanent_pdf_failure(service):
    content = b"%PDF-1.4\nInvalid document"
    job = IndexJob(document_id=sha256(content).hexdigest(), filename="broken.pdf")
    (service.settings.upload_dir / f"{job.document_id}.pdf").write_bytes(content)
    index_job(job, service)
    status = service.document_status(job.document_id)
    assert status.status == "failed" and "PDF" in status.message
    assert service.store.count() == 0


def test_broker_failure_leaves_upload_unconfirmed(service, sample_pdf, monkeypatch):
    settings = replace(service.settings, kafka_bootstrap_servers="kafka:19092")
    producer = Mock()
    error = KafkaError(KafkaError._TRANSPORT)
    producer.produce.side_effect = lambda *args, on_delivery, **kwargs: on_delivery(error, None)
    monkeypatch.setattr(main, "Producer", lambda config: producer)
    document_id = sha256(sample_pdf).hexdigest()

    with TestClient(main.create_app(settings, service=service)) as api:
        response = api.post("/documents", files={"file": ("notes.pdf", sample_pdf, "application/pdf")})
        assert response.status_code == 503 and "Kafka delivery" in response.json()["detail"]
        assert (settings.upload_dir / f"{document_id}.pdf").read_bytes() == sample_pdf
        assert api.get(f"/documents/{document_id}").json()["status"] == "unconfirmed"


@pytest.mark.parametrize("failure_before_timeout", [False, True])
def test_worker_failure_surfaces_after_delivery_timeout(service, monkeypatch, failure_before_timeout):
    settings = replace(service.settings, kafka_bootstrap_servers="kafka:19092")
    content = b"%PDF-1.4\nInvalid document"
    document_id = sha256(content).hexdigest()
    jobs = []
    producer = Mock()

    def produce(_topic, *, key, value, on_delivery):
        job = IndexJob.model_validate_json(value)
        jobs.append(job)
        if len(jobs) == 2:
            on_delivery(None, None)
            return
        if len(jobs) == 1 and failure_before_timeout:
            index_job(job, service)
        on_delivery(KafkaError(KafkaError._MSG_TIMED_OUT), None)

    producer.produce.side_effect = produce
    monkeypatch.setattr(main, "Producer", lambda config: producer)
    with TestClient(main.create_app(settings, service=service)) as api:
        files = {"file": ("broken.pdf", content, "application/pdf")}
        status_url = f"/documents/{document_id}"
        assert api.post("/documents", files=files).status_code == 503
        if not failure_before_timeout:
            assert api.get(status_url).json()["status"] == "unconfirmed"
            index_job(jobs[0], service)

        status = api.get(status_url).json()
        assert status["status"] == "failed"
        assert "PDF" in status["message"]

        assert api.post("/documents", files=files).status_code == 202
        assert api.get(status_url).json()["status"] == "pending"

        assert api.post("/documents", files=files).status_code == 503
        assert api.get(status_url).json()["status"] == "pending"


def test_kafka_health_probe_does_not_block_search_readiness(service, monkeypatch):
    settings = replace(service.settings, kafka_bootstrap_servers="kafka:19092")
    probe_started, unblock_probe = Event(), Event()
    producer = Mock()

    def probe(*, timeout):
        probe_started.set()
        unblock_probe.wait(timeout=5)
        raise KafkaException(KafkaError(KafkaError._TRANSPORT))

    producer.list_topics.side_effect = probe
    monkeypatch.setattr(main, "Producer", lambda config: producer)
    with TestClient(main.create_app(settings, service=service)) as api:
        try:
            assert probe_started.wait(timeout=2)
            for _ in range(2):
                health = api.get("/health")
                assert health.status_code == 200
                assert health.json()["ready"] and health.json()["kafka"] == "checking"
                assert not health.json()["ingestion_ready"]
            producer.list_topics.assert_called_once_with(timeout=1)
        finally:
            unblock_probe.set()


@pytest.mark.parametrize("other_collection", [False, True])
@pytest.mark.parametrize("legacy_receipt", [False, True])
def test_unconfirmed_status_is_limited_to_kafka_mode_and_its_collection(
    service, sample_pdf, monkeypatch, other_collection, legacy_receipt,
):
    document_id = sha256(sample_pdf).hexdigest()
    (service.settings.upload_dir / f"{document_id}.pdf").write_bytes(sample_pdf)
    if legacy_receipt:
        service.queued_dir.mkdir(parents=True)
        (service.queued_dir / f"{document_id}.txt").touch()
    else:
        service.record_unconfirmed_job(document_id, uuid4())
    assert service.document_status(document_id).status == "unconfirmed"

    settings = service.settings
    if other_collection:
        settings = replace(settings, collection="other_collection", kafka_bootstrap_servers="kafka:19092")
        monkeypatch.setattr(main, "Producer", lambda config: Mock())
    status_service = RecallService(settings, service.embedder, service.store)
    with TestClient(main.create_app(settings, service=status_service)) as api:
        response = api.get(f"/documents/{document_id}")
        assert response.status_code == 404
        assert "current collection" in response.json()["detail"]


@pytest.mark.parametrize("fail_before_ack", [False, True])
def test_reupload_uses_only_the_current_job_failure(service, sample_pdf, monkeypatch, fail_before_ack):
    settings = replace(service.settings, kafka_bootstrap_servers="kafka:19092")
    document_id = sha256(sample_pdf).hexdigest()
    first_job_id = uuid4()
    service.record_queued_job(document_id, first_job_id)
    service.record_indexing_failure(document_id, "Old failure", job_id=first_job_id)
    previous_failure = service.failure_dir / f"{document_id}-{first_job_id.hex}.txt"

    def produce(topic, *, key, value, on_delivery):
        job = IndexJob.model_validate_json(value)
        assert job.job_id != first_job_id
        if fail_before_ack:
            service.record_indexing_failure(key, "New failure", job_id=job.job_id)
        on_delivery(None, None)

    producer = Mock()
    producer.produce.side_effect = produce
    monkeypatch.setattr(main, "Producer", lambda config: producer)
    with TestClient(main.create_app(settings, service=service)) as api:
        response = api.post("/documents", files={"file": ("notes.pdf", sample_pdf, "application/pdf")})
        assert response.status_code == 202
        assert not previous_failure.exists()
        service.record_indexing_failure(document_id, "Late old failure", job_id=first_job_id)
        status = api.get(f"/documents/{document_id}").json()
        if fail_before_ack:
            assert status["status"] == "failed" and status["message"] == "New failure"
        else:
            assert status["status"] == "pending"


@pytest.mark.parametrize(("content", "expected"), [(None, "missing"), (b"wrong file", "checksum")])
def test_worker_records_unusable_saved_pdf(service, sample_pdf, content, expected):
    job = IndexJob(document_id=sha256(sample_pdf).hexdigest(), job_id=uuid4(), filename="notes.pdf")
    service.record_queued_job(job.document_id, job.job_id)
    if content is not None:
        (service.settings.upload_dir / f"{job.document_id}.pdf").write_bytes(content)

    index_job(job, service)
    status = service.document_status(job.document_id)
    assert status.status == "failed" and expected in status.message


def test_worker_keeps_job_pending_until_qdrant_recovers(service, sample_pdf, monkeypatch):
    job = IndexJob(document_id=sha256(sample_pdf).hexdigest(), job_id=uuid4(), filename="notes.pdf")
    (service.settings.upload_dir / f"{job.document_id}.pdf").write_bytes(sample_pdf)
    service.record_queued_job(job.document_id, job.job_id)
    attempts = []
    ingest = service.ingest

    def ingest_with_failure(content, filename, **kwargs):
        attempts.append(content)
        if len(attempts) == 1:
            raise ResponseHandlingException(ConnectError("Qdrant is restarting"))
        if len(attempts) == 2:
            raise UnexpectedResponse(503, "Unavailable", b"", Headers())
        return ingest(content, filename, **kwargs)

    def wait(_seconds):
        assert service.document_status(job.document_id).status == "pending"
        consumer.commit.assert_not_called()

    monkeypatch.setattr(service, "ingest", ingest_with_failure)
    monkeypatch.setattr(worker, "sleep", wait)
    stopping = Event()
    messages = iter([Mock(value=Mock(return_value=job.model_dump_json()), error=Mock(return_value=None))])
    consumer = Mock()

    def next_message(_timeout):
        message = next(messages, None)
        if message is None:
            stopping.set()
        return message

    def commit(*, message, asynchronous):
        assert not asynchronous
        assert job == IndexJob.model_validate_json(message.value())
        assert service.document_status(job.document_id).status == "ready"
        return []

    consumer.poll.side_effect = next_message
    consumer.commit.side_effect = commit
    monkeypatch.setattr(worker, "Consumer", lambda config: consumer)
    worker.consume_jobs(service.settings, service, stopping.is_set)
    assert len(attempts) == 3
    assert consumer.commit.call_count == 1
    consumer.close.assert_called_once()


@pytest.mark.parametrize(("failure", "attempts"), [
    (RuntimeError("Indexing bug"), 1),
    (ResponseHandlingException(ConnectError("Qdrant is unavailable")), 4),
])
def test_worker_leaves_offset_uncommitted_when_indexing_cannot_continue(
    service, sample_pdf, monkeypatch, failure, attempts,
):
    job = IndexJob(document_id=sha256(sample_pdf).hexdigest(), job_id=uuid4(), filename="notes.pdf")
    (service.settings.upload_dir / f"{job.document_id}.pdf").write_bytes(sample_pdf)
    service.record_queued_job(job.document_id, job.job_id)
    index = Mock(side_effect=failure)
    monkeypatch.setattr(service, "ingest", index)
    monkeypatch.setattr(worker, "sleep", lambda _seconds: None)
    consumer = Mock()
    consumer.poll.return_value = Mock(value=Mock(return_value=job.model_dump_json()), error=Mock(return_value=None))
    monkeypatch.setattr(worker, "Consumer", lambda config: consumer)
    with pytest.raises(type(failure)):
        worker.consume_jobs(service.settings, service, lambda: False)
    assert index.call_count == attempts
    assert service.document_status(job.document_id).status == "pending"
    consumer.commit.assert_not_called()
    consumer.close.assert_called_once()
