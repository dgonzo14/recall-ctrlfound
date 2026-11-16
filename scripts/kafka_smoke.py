"""Independent Kafka infrastructure test; PDF ingestion does not publish events yet."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import sys
import time
from uuid import uuid4

from confluent_kafka import Consumer, KafkaError, KafkaException, Producer, TopicPartition
from confluent_kafka.admin import AdminClient, NewTopic


def smoke_test(bootstrap: str, topic: str, timeout: float) -> dict:
    deadline = time.monotonic() + timeout

    def remaining(cap: float = 5) -> float:
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError(f"Kafka smoke test exceeded its {timeout:g}s deadline.")
        return min(cap, seconds)

    config = {"bootstrap.servers": bootstrap, "socket.timeout.ms": 3000, "client.id": "recall-smoke"}
    admin = AdminClient(config)
    while True:
        try:
            metadata = admin.list_topics(timeout=remaining(3))
            if metadata.brokers:
                break
        except KafkaException:
            remaining()
        time.sleep(min(.5, remaining()))
    print(f"Kafka ready at {bootstrap}")
    future = admin.create_topics(
        [NewTopic(topic, num_partitions=1, replication_factor=1)],
        operation_timeout=remaining(5), request_timeout=remaining(8),
    )[topic]
    try:
        future.result(timeout=remaining(8))
    except KafkaException as exc:
        if exc.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
            raise

    event_id = str(uuid4())
    event = {"event_id": event_id, "document_id": sha256(b"recall-demo-document").hexdigest(),
             "event_type": "infrastructure.smoke_test", "created_at": datetime.now(timezone.utc).isoformat()}
    consumer = Consumer({**config, "group.id": f"recall-smoke-{event_id}", "enable.auto.commit": False,
                         "auto.offset.reset": "earliest", "allow.auto.create.topics": False})
    producer = Producer({**config, "message.timeout.ms": max(1000, int(remaining(15) * 1000)), "acks": "all"})
    try:
        partition = TopicPartition(topic, 0)
        # Start at the current end before publishing: no replay of an old matching fixture.
        _, high = consumer.get_watermark_offsets(partition, timeout=remaining(8), cached=False)
        consumer.assign([TopicPartition(topic, 0, high)])
        delivery = []

        def delivered(error, message):
            delivery.append(error)

        producer.produce(topic, partition=0, key=event_id.encode(), value=json.dumps(event).encode(), on_delivery=delivered)
        while not delivery:
            producer.poll(remaining(.5))
        if delivery[0] is not None:
            raise RuntimeError(f"Producer delivery failed: {delivery[0]}")
        while True:
            message = consumer.poll(remaining(1))
            if message is None:
                continue
            if message.error():
                raise KafkaException(message.error())
            received = json.loads(message.value())
            if received.get("event_id") != event_id:
                continue
            if received != event or message.key() != event_id.encode():
                raise RuntimeError("The consumed record did not exactly match the published event.")
            return event
    finally:
        consumer.close()
        producer.flush(timeout=max(0, min(2, deadline - time.monotonic())))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bootstrap-servers", default=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"))
    parser.add_argument("--topic", default="recall-smoke-test")
    parser.add_argument("--timeout", type=float, default=60)
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    try:
        event = smoke_test(args.bootstrap_servers, args.topic, args.timeout)
        print(f"PASS Kafka smoke test: published and consumed exact event {event['event_id']} for document {event['document_id']}.")
        print("This verifies Kafka only. PDF ingestion is synchronous and does not use Kafka yet.")
        return 0
    except Exception as exc:
        print(f"FAIL Kafka smoke test: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
