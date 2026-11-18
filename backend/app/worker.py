"""Read one PDF indexing job and open the saved PDF."""

import json
import re

from confluent_kafka import Consumer

from .config import INDEX_TOPIC, Settings


def main() -> None:
    settings = Settings()
    if not settings.kafka_bootstrap_servers:
        raise SystemExit("Set KAFKA_BOOTSTRAP_SERVERS to the Kafka broker address.")

    consumer = Consumer({
        "bootstrap.servers": settings.kafka_bootstrap_servers,
        "group.id": "recall-worker-preview",
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
        "allow.auto.create.topics": False,
    })
    try:
        consumer.subscribe([INDEX_TOPIC])
        message = consumer.poll(10)
        if message is None:
            raise SystemExit("No indexing job received in 10 seconds. Upload a PDF and try again.")
        if message.error():
            raise SystemExit(f"Could not read an indexing job: {message.error()}")

        event = json.loads(message.value())
        document_id = event["document_id"]
        if not isinstance(document_id, str) or not re.fullmatch(r"[0-9a-f]{64}", document_id):
            raise SystemExit("Indexing job has an invalid document ID.")

        pdf_path = settings.upload_dir / f"{document_id}.pdf"
        try:
            pdf_bytes = pdf_path.read_bytes()
        except FileNotFoundError:
            raise SystemExit(f"PDF not found at {pdf_path}. Check that the API and worker share the uploads volume.")
        print(f"Loaded PDF {event['filename']} ({len(pdf_bytes)} bytes) for document {document_id}")
    finally:
        consumer.close()


if __name__ == "__main__":
    main()
