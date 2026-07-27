"""bge-m3 dense embeddings (1024-d). Model loads lazily on first call (~2.3 GB, CPU)."""

from functools import lru_cache

MODEL_NAME = "BAAI/bge-m3"
DIM = 1024


@lru_cache(maxsize=1)
def _get_model():
    from sentence_transformers import SentenceTransformer  # slow import, keep it lazy

    return SentenceTransformer(MODEL_NAME)


def embed(texts: list[str]) -> list[list[float]]:
    return _get_model().encode(texts, normalize_embeddings=True).tolist()
