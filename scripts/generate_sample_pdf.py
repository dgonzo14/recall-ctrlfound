"""Reproducible, original course notes. No copied textbook content or random data."""

import argparse
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, PageBreak, HRFlowable


ROOT = Path(__file__).resolve().parents[1]
PAGES = [
    (
        "Replication & fault tolerance",
        "Keeping a service available",
        [
            ("Redundancy across machines", "Fault tolerance keeps an application available when a server crashes. Run multiple replicas on separate machines so that one hardware failure does not stop every copy. A load balancer checks the health of each instance and routes requests to surviving replicas. The application can continue serving users while an orchestrator replaces the failed instance. Replicas on the same physical host do not protect against the loss of that host."),
            ("State and failover", "Stateless services are easier to replicate because any healthy instance can process the next request. Store shared session state in a durable external system rather than only in one process's memory. A replicated database can promote another member when a leader fails. Replication improves availability, but asynchronous replicas can lag; a recently acknowledged write may not yet exist on a follower."),
            ("Designing for partial failure", "Spread replicas across independent failure domains. Readiness checks prevent traffic from reaching instances that cannot do useful work. Retries need timeouts and backoff so a temporary outage does not trigger a flood of requests. Operations that may be retried should be idempotent: repeating a request with the same identity should have the same final effect as applying it once. Redundancy complements backups; it does not replace recovery from accidental deletion."),
        ],
        "A healthy replica on another machine can serve traffic while the failed instance is replaced.",
    ),
    (
        "Containers & orchestration",
        "Packaging software, scheduling work",
        [
            ("A consistent application environment", "A container image packages application code, a runtime, and its dependencies into a portable artifact. Containers share the host kernel while isolating processes and filesystem views. This makes the application environment more consistent between a developer's laptop and a server. Images are immutable templates; a running container adds a writable layer that should not be treated as durable storage."),
            ("Desired state and reconciliation", "An orchestrator such as Kubernetes schedules containers onto cluster nodes and reconciles actual state with desired state. A Deployment declares how many application replicas should run. When a node becomes unavailable, controllers create replacement Pods on healthy nodes when capacity allows. A Service gives changing Pods a stable network endpoint. Resource requests help the scheduler choose a suitable node, while limits constrain consumption."),
            ("Checking whether work can begin", "A process being alive does not mean the application is ready. A search API may be listening on its port while its embedding model is still loading or its database is unreachable. Readiness probes should report whether dependencies permit useful requests. Liveness probes answer a different question: whether a process needs restarting. Rolling updates gradually replace old instances, and readiness checks keep unfinished replacements out of the traffic path."),
        ],
        "An orchestrator continually reconciles the running application with a declared desired state.",
    ),
    (
        "Event streaming & consumer groups",
        "Separating a request from its processing",
        [
            ("A durable stream of events", "Apache Kafka stores events in an ordered, append-only log split into partitions. A producer writes an event to a topic. Consumers read those records using offsets that identify positions inside a partition. Ordering is guaranteed within one partition, rather than across an entire topic. Retention allows consumers to revisit earlier events without requiring producers to send them again."),
            ("Sharing work among workers", "Workers in the same consumer group divide a topic's partitions among themselves. Each partition is assigned to at most one active consumer in that group at a time, so members share the processing load instead of each receiving every record. A separate consumer group can independently read the same stream for another purpose. More consumers than partitions leaves some workers idle. A rebalance redistributes assignments when group membership changes."),
            ("Offsets, retries, and recovery", "A consumer commits its offset after its work has completed successfully. If a worker crashes before committing, a replacement may read that event again. This provides at-least-once processing when configured appropriately, so the destination must tolerate duplicates. For document indexing, a content hash and deterministic passage identifiers can make repeated upserts idempotent. A producer-consumer smoke test checks connectivity and round-trip delivery; it does not by itself implement a background ingestion pipeline."),
        ],
        "Members of one group share partitions; different groups can process the same stream independently.",
    ),
    (
        "Persistent storage",
        "Keeping data beyond a container's lifetime",
        [
            ("Separate durable data from compute", "A container's writable filesystem belongs to that container and can disappear when it is removed. Keep database files in a persistent volume mounted at the database's data directory. A replacement container can mount the same volume and reopen the existing data. Docker named volumes survive normal container restarts and ordinary docker compose down operations. Explicitly deleting the volume removes the data and requires recovery from a backup."),
            ("What a search application must preserve", "A semantic search application needs durable vector database storage, original uploaded PDFs, and document metadata. Keep the pretrained embedding model in a cache volume so that replacing an API container does not require downloading the model again. A cache is reproducible from its source; original user documents are not necessarily reproducible. Qdrant persists vector points and their source metadata in its storage directory, which must be mounted on durable storage."),
            ("Persistence is a recovery requirement", "Verify storage behavior with an actual restart: index a document, restart the database, and issue the same search without uploading again. Inspect source filenames and one-based PDF page numbers as well as vector counts. A volume provides persistence, but a single local disk remains a failure domain. Backups, restore drills, access control, and replicated storage are separate production concerns beyond a local prototype."),
        ],
        "Mount durable volumes for database state and documents; verify them by searching after a restart.",
    ),
]


def generate(output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="RecallTitle", fontName="Helvetica-Bold", fontSize=25, leading=30, textColor=colors.HexColor("#172438"), spaceAfter=12))
    styles.add(ParagraphStyle(name="RecallSection", fontName="Helvetica-Bold", fontSize=11, leading=15, textColor=colors.HexColor("#176f75"), spaceBefore=14, spaceAfter=5))
    styles.add(ParagraphStyle(name="RecallBody", fontName="Helvetica", fontSize=10.5, leading=16, textColor=colors.HexColor("#34445a"), alignment=TA_LEFT, spaceAfter=4))
    styles.add(ParagraphStyle(name="RecallSmall", fontName="Helvetica", fontSize=8, leading=12, textColor=colors.HexColor("#66788d"), spaceAfter=12))
    styles.add(ParagraphStyle(name="RecallTakeaway", fontName="Helvetica-Bold", fontSize=10.5, leading=16, textColor=colors.HexColor("#176f75"), spaceBefore=16))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#dde5ef"))
        canvas.line(48, 43, 564, 43)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#66788d"))
        canvas.drawString(48, 29, "RECALL / ORIGINAL SAMPLE MATERIAL / CLOUD COMPUTING")
        canvas.drawRightString(564, 29, f"Page {doc.page} of 4")
        canvas.restoreState()

    story = []
    for index, (title, subtitle, sections, takeaway) in enumerate(PAGES, start=1):
        if index > 1:
            story.append(PageBreak())
        story.append(Paragraph(f"RECALL STUDY NOTES / TOPIC {index:02d}", styles["RecallSmall"]))
        story.append(Paragraph(title.replace("&", "&amp;"), styles["RecallTitle"]))
        story.append(Paragraph(subtitle, styles["Heading3"]))
        story.append(Paragraph("Original sample material created for the Recall classroom demo. Not official course notes.", styles["RecallSmall"]))
        story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#dce7ed")))
        for heading, body in sections:
            story.append(Paragraph(heading, styles["RecallSection"]))
            story.append(Paragraph(body, styles["RecallBody"]))
        story.append(Spacer(1, 5))
        story.append(Paragraph("KEY IDEA", styles["RecallSection"]))
        story.append(Paragraph(takeaway, styles["RecallTakeaway"]))
    SimpleDocTemplate(
        str(output), pagesize=(612, 792), leftMargin=48, rightMargin=48,
        topMargin=40, bottomMargin=60, title="Recall - Cloud Computing Demo Notes",
        author="Recall demo project", invariant=1,
    ).build(story, onFirstPage=footer, onLaterPages=footer)
    print(f"Created original demo notes: {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "samples" / "cloud-computing-demo.pdf")
    generate(parser.parse_args().output)
