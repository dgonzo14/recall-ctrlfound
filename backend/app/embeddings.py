"""Local embedding model shared by the API and indexing worker."""

import threading

from sentence_transformers import SentenceTransformer
import torch

from .config import Settings


class Embedder:
    def __init__(self, settings: Settings):
        self._lock = threading.RLock()
        # A small CPU model; avoid oversubscribing a classroom laptop.
        torch.set_num_threads(2)
        self.model = SentenceTransformer(
            settings.model_name,
            revision=settings.model_revision,
            cache_folder=str(settings.model_cache),
            device="cpu",
            trust_remote_code=False,
            model_kwargs={"use_safetensors": True},
        )
        self.tokenizer = self.model.tokenizer
        if not self.tokenizer.is_fast:
            raise RuntimeError("Recall requires a fast tokenizer to preserve original passage text.")
        self.max_sequence_length = self.model.max_seq_length
        self.dimensions = self.model.get_sentence_embedding_dimension()
        self.encode(["Recall readiness check."])

    def encode(self, texts: list[str]) -> list[list[float]]:
        with self._lock:
            return self.model.encode(
                texts, batch_size=32, normalize_embeddings=True, show_progress_bar=False
            ).tolist()

    def validate_question(self, question: str) -> None:
        if len(self.tokenizer.encode(question, add_special_tokens=True)) > self.max_sequence_length:
            raise ValueError(
                f"The question is too long. Use at most {self.max_sequence_length - 2} model tokens."
            )
