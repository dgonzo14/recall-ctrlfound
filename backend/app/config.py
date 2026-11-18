"""Environment configuration shared by the API's small components."""

from dataclasses import dataclass, field
from hashlib import sha256
import os
from pathlib import Path

INDEX_TOPIC = "recall-index-jobs"
DEFAULT_COLLECTION = "recall_course_notes_v1"
DOCUMENT_ID_PATTERN = r"^[0-9a-f]{64}$"


@dataclass(frozen=True)
class Settings:
    qdrant_url: str = field(default_factory=lambda: os.getenv("QDRANT_URL", "http://localhost:6333"))
    kafka_bootstrap_servers: str = field(
        default_factory=lambda: os.getenv("KAFKA_BOOTSTRAP_SERVERS", "")
    )
    collection: str = field(default_factory=lambda: os.getenv("QDRANT_COLLECTION", DEFAULT_COLLECTION))
    upload_dir: Path = field(default_factory=lambda: Path(os.getenv("UPLOAD_DIR", "data/uploads")))
    model_cache: Path = field(default_factory=lambda: Path(os.getenv("MODEL_CACHE", "data/models")))
    model_name: str = "sentence-transformers/all-MiniLM-L6-v2"
    model_revision: str = "c9745ed1d9f207416be6d2e6f8de32d1f16199bf"
    chunk_tokens: int = 220
    overlap_tokens: int = 40
    max_upload_bytes: int = 25 * 1024 * 1024
    max_pages: int = 300
    max_passages: int = 2500
    qdrant_timeout: int = 10
    startup_attempts: int = 30
    startup_retry_seconds: float = 2.0

    @property
    def pipeline_id(self) -> str:
        identity = f"v1:{self.model_name}:{self.model_revision}:{self.chunk_tokens}:{self.overlap_tokens}"
        return sha256(identity.encode()).hexdigest()[:20]
