"""Qdrant collection helpers. point_id = chunk UUID (same ID in Postgres and Qdrant)."""

from qdrant_client import QdrantClient, models

from app.settings import settings
from ml.embedder import DIM

COLLECTION = "chunks"


def get_client() -> QdrantClient:
    return QdrantClient(url=settings.qdrant_url)


def ensure_collection(client: QdrantClient) -> None:
    if not client.collection_exists(COLLECTION):
        client.create_collection(
            COLLECTION,
            vectors_config=models.VectorParams(size=DIM, distance=models.Distance.COSINE),
        )


def upsert_chunks(client: QdrantClient, points: list[tuple[str, list[float], dict]]) -> None:
    client.upsert(
        COLLECTION,
        points=[
            models.PointStruct(id=pid, vector=vec, payload=payload)
            for pid, vec, payload in points
        ],
    )


def delete_document_points(client: QdrantClient, document_id: int) -> None:
    client.delete(
        COLLECTION,
        points_selector=models.FilterSelector(
            filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="document_id", match=models.MatchValue(value=document_id)
                    )
                ]
            )
        ),
    )
