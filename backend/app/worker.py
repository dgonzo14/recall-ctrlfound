"""Index saved PDFs from Kafka using Recall's existing indexing service."""

from collections.abc import Callable
from hashlib import sha256
import logging
import signal
from time import sleep

from confluent_kafka import Consumer, KafkaException
from httpx import NetworkError, RemoteProtocolError, TimeoutException
from pydantic import ValidationError
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from .config import INDEX_TOPIC, Settings
from .pdf_processing import PDFInputError
from .schemas import IndexJob
from .service import RecallService
from .vector_store import VectorStore

logger = logging.getLogger("recall.worker")
QDRANT_RETRY_DELAYS = (5, 10, 20)


def fail_job(job: IndexJob, recall: RecallService, message: str) -> None:
    recall.record_indexing_failure(job.document_id, message, job_id=job.job_id)
    logger.warning("Failed %s: %s", job.document_id, message)


def index_job(job: IndexJob, recall: RecallService) -> None:
    pdf_path = recall.settings.upload_dir / f"{job.document_id}.pdf"
    try:
        pdf_bytes = pdf_path.read_bytes()
    except FileNotFoundError:
        fail_job(job, recall, "The saved PDF is missing. Re-upload the PDF.")
        return
    if sha256(pdf_bytes).hexdigest() != job.document_id:
        fail_job(job, recall, "The saved PDF does not match its checksum. Re-upload the PDF.")
        return

    try:
        result = recall.ingest(pdf_bytes, job.filename, pdf_already_saved=True)
    except PDFInputError as exc:
        fail_job(job, recall, str(exc))
        return

    logger.info("%s %s (%s passages)", "Reused" if result.duplicate else "Indexed",
                job.document_id, result.document.passage_count)


def index_with_retries(job: IndexJob, recall: RecallService, stop_requested: Callable[[], bool]) -> bool:
    for delay in QDRANT_RETRY_DELAYS:
        if stop_requested():
            return False
        try:
            index_job(job, recall)
            return True
        except ResponseHandlingException as exc:
            if not isinstance(exc.source, (NetworkError, RemoteProtocolError, TimeoutException)):
                raise
        except UnexpectedResponse as exc:
            if exc.status_code is None or not 500 <= exc.status_code < 600:
                raise

        logger.warning("Qdrant unavailable for %s. Retrying in %ss.", job.document_id, delay)
        for _ in range(delay):
            if stop_requested():
                return False
            sleep(1)
    if stop_requested():
        return False
    # Let a final failure surface. The job's offset stays available for replay after restart.
    index_job(job, recall)
    return True


def consume_jobs(settings: Settings, recall: RecallService, stop_requested: Callable[[], bool]) -> None:
    consumer = Consumer({
        "bootstrap.servers": settings.kafka_bootstrap_servers,
        "group.id": f"recall-indexer-{settings.collection}",
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
        "allow.auto.create.topics": True,
        "session.timeout.ms": 10_000,
        "max.poll.interval.ms": 900_000,
    })
    try:
        consumer.subscribe([INDEX_TOPIC])
        logger.info("Waiting for jobs on %s for collection %s", INDEX_TOPIC, settings.collection)
        while not stop_requested():
            message = consumer.poll(1)
            if message is None or stop_requested():
                continue
            error = message.error()
            if error is not None:
                if error.fatal():
                    raise KafkaException(error)
                logger.warning("Kafka poll: %s", error)
                continue

            try:
                job = IndexJob.model_validate_json(message.value())
            except ValidationError:
                logger.warning("Skipping malformed Kafka job at partition %s offset %s",
                               message.partition(), message.offset())
            else:
                if job.collection != settings.collection:
                    logger.info("Skipping job %s for collection %s", job.document_id, job.collection)
                elif not index_with_retries(job, recall, stop_requested):
                    break

            # Indexing or recording its failure must finish before the offset can advance.
            for partition in consumer.commit(message=message, asynchronous=False):
                if partition.error is not None:
                    raise KafkaException(partition.error)
    finally:
        consumer.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    settings = Settings()
    if not settings.kafka_bootstrap_servers:
        raise SystemExit("Set KAFKA_BOOTSTRAP_SERVERS to the Kafka broker address.")

    stopping = False

    def request_stop(_signum, _frame) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, request_stop)

    from .embeddings import Embedder

    store = VectorStore(settings)
    try:
        embedder = Embedder(settings)
        store.initialize(embedder.dimensions)
        consume_jobs(settings, RecallService(settings, embedder, store), lambda: stopping)
    except KeyboardInterrupt:
        pass
    finally:
        store.client.close()


if __name__ == "__main__":
    main()
