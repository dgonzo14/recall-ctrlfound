"""Optional local cross-encoder for the search shortlist."""

from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING

from .schemas import SearchResult

if TYPE_CHECKING:
    from sentence_transformers import CrossEncoder


class RerankingError(RuntimeError):
    """The requested reranking could not be completed."""


class PassageReranker:
    def __init__(self, model_cache: Path):
        self._model_cache = model_cache
        self._model: CrossEncoder | None = None
        self._lock = Lock()

    def rank(self, question: str, passages: list[SearchResult]) -> list[SearchResult]:
        if len(passages) < 2:
            return passages
        pairs = [(question, passage.text) for passage in passages]
        try:
            with self._lock:
                if self._model is None:
                    from sentence_transformers import CrossEncoder

                    self._model = CrossEncoder(
                        "cross-encoder/ms-marco-MiniLM-L2-v2",
                        revision="1b5cd67b15209f24824c50370e0397743aa9b787",
                        cache_folder=str(self._model_cache),
                        max_length=512,
                        device="cpu",
                        trust_remote_code=False,
                        model_kwargs={"use_safetensors": True},
                    )
                scores = self._model.predict(pairs, batch_size=5, show_progress_bar=False)
            ranked = sorted(zip(scores, passages, strict=True), key=lambda pair: -pair[0])
        except Exception as exc:
            raise RerankingError("Reranking failed. Check the API logs and access to the local model cache.") from exc
        return [passage for _, passage in ranked]
