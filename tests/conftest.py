from hashlib import sha256
from io import BytesIO
from pathlib import Path
import random

from fastapi.testclient import TestClient
import pytest
from qdrant_client import QdrantClient
from reportlab.pdfgen import canvas
from transformers import BertTokenizerFast

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.service import RecallService
from backend.app.vector_store import VectorStore


def make_pdf(page_texts: list[str]) -> bytes:
    output = BytesIO()
    pdf = canvas.Canvas(output, invariant=1)
    for text in page_texts:
        pdf.drawString(50, 740, text)
        pdf.showPage()
    pdf.save()
    return output.getvalue()


@pytest.fixture
def tokenizer(tmp_path):
    # Real WordPiece offset mapping, deliberately offline. Unit tests do not claim
    # semantic quality; integration_smoke.py exercises the actual pretrained model.
    vocabulary = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", ".", ",", "!", "?", "-",
                  "cloud", "storage", "replica", "container", "page", "one", "two", "three",
                  "micro", "##service", "##s"] + [str(i) for i in range(500)]
    path = tmp_path / "vocab.txt"
    path.write_text("\n".join(vocabulary), encoding="utf-8")
    return BertTokenizerFast(vocab_file=str(path), do_lower_case=True, model_max_length=256)


class StubEmbedder:
    dimensions = 384
    max_sequence_length = 256

    def __init__(self, tokenizer):
        self.tokenizer = tokenizer

    def encode(self, texts):
        return [self._vector(text) for text in texts]

    @staticmethod
    def _vector(text):
        rng = random.Random(int(sha256(text.encode()).hexdigest(), 16))
        return [rng.uniform(-1, 1) for _ in range(384)]

    def validate_question(self, question):
        if len(self.tokenizer.encode(question)) > self.max_sequence_length:
            raise ValueError("The question is too long.")


@pytest.fixture
def service(tmp_path, tokenizer):
    settings = Settings(upload_dir=tmp_path / "uploads", model_cache=tmp_path / "models")
    client = QdrantClient(":memory:")
    store = VectorStore(settings, client)
    store.initialize(384)
    recall = RecallService(settings, StubEmbedder(tokenizer), store)
    yield recall
    client.close()


@pytest.fixture
def api(service):
    with TestClient(create_app(service.settings, service=service)) as client:
        yield client


@pytest.fixture
def sample_pdf():
    return (Path(__file__).resolve().parents[1] / "samples" / "cloud-computing-demo.pdf").read_bytes()
