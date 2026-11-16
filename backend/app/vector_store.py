"""Qdrant operations with a publication flag to hide incomplete ingestions."""

from qdrant_client import QdrantClient, models

from .config import Settings
from .pdf_processing import Passage
from .schemas import SearchResult


class VectorStore:
    def __init__(self, settings: Settings, client: QdrantClient | None = None):
        self.settings = settings
        self.client = client if client is not None else QdrantClient(
            url=settings.qdrant_url, timeout=settings.qdrant_timeout
        )

    def initialize(self, dimensions: int) -> None:
        if not self.client.collection_exists(self.settings.collection):
            self.client.create_collection(
                collection_name=self.settings.collection,
                vectors_config=models.VectorParams(size=dimensions, distance=models.Distance.COSINE),
            )
            for key, schema in (
                ("document_id", models.PayloadSchemaType.KEYWORD),
                ("pipeline_id", models.PayloadSchemaType.KEYWORD),
                ("ready", models.PayloadSchemaType.BOOL),
            ):
                self.client.create_payload_index(self.settings.collection, key, field_schema=schema)
        collection = self.client.get_collection(self.settings.collection)
        vectors = collection.config.params.vectors
        if not isinstance(vectors, models.VectorParams) or (
            vectors.size != dimensions or vectors.distance != models.Distance.COSINE
        ):
            raise RuntimeError("The collection uses a different vector schema. Choose a new QDRANT_COLLECTION.")
        total = self.client.count(self.settings.collection, exact=True).count
        compatible = self.client.count(
            self.settings.collection, count_filter=self._filter(ready=None), exact=True
        ).count
        if total != compatible:
            raise RuntimeError("The collection uses a different indexing configuration. Choose a new QDRANT_COLLECTION.")

    def ping(self) -> None:
        self.client.get_collection(self.settings.collection)

    def _filter(self, document_id: str | None = None, ready: bool | None = True) -> models.Filter:
        conditions = [models.FieldCondition(
            key="pipeline_id", match=models.MatchValue(value=self.settings.pipeline_id)
        )]
        if ready is not None:
            conditions.append(models.FieldCondition(key="ready", match=models.MatchValue(value=ready)))
        if document_id is not None:
            conditions.append(models.FieldCondition(key="document_id", match=models.MatchValue(value=document_id)))
        return models.Filter(must=conditions)

    def count(self, document_id: str | None = None, *, ready: bool | None = True) -> int:
        return self.client.count(
            self.settings.collection, count_filter=self._filter(document_id, ready), exact=True
        ).count

    def upsert(self, document_id: str, filename: str, passages: list[Passage], vectors: list[list[float]]) -> None:
        if len(passages) != len(vectors):
            raise ValueError("Every passage must have exactly one embedding.")
        for offset in range(0, len(passages), 64):
            points = [
                models.PointStruct(id=passage.passage_id, vector=vector, payload={
                    "text": passage.text,
                    "filename": filename,
                    "document_id": document_id,
                    "passage_id": passage.passage_id,
                    "page_number": passage.page_number,
                    "pipeline_id": self.settings.pipeline_id,
                    "ready": False,
                })
                for passage, vector in zip(passages[offset:offset + 64], vectors[offset:offset + 64], strict=True)
            ]
            self.client.upsert(self.settings.collection, points=points, wait=True)

    def publish(self, document_id: str) -> None:
        self.client.set_payload(
            self.settings.collection,
            payload={"ready": True},
            points=self._filter(document_id, ready=None),
            wait=True,
        )

    def search(self, vector: list[float], limit: int, document_id: str | None = None) -> list[SearchResult]:
        points = self.client.query_points(
            collection_name=self.settings.collection,
            query=vector,
            query_filter=self._filter(document_id),
            limit=limit,
            with_payload=True,
            with_vectors=False,
        ).points
        return [SearchResult(
            passage_id=str(point.id),
            document_id=point.payload["document_id"],
            text=point.payload["text"],
            filename=point.payload["filename"],
            page_number=point.payload["page_number"],
            score=point.score,
        ) for point in points]
