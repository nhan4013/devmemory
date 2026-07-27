"""bge-reranker-v2-m3 cross-encoder (568M, Apache-2.0). Lazy-loaded, CPU."""

from functools import lru_cache

MODEL_NAME = "BAAI/bge-reranker-v2-m3"


@lru_cache(maxsize=1)
def _get_model():
    from sentence_transformers import CrossEncoder  # slow import, keep it lazy

    # ponytail: max_length=256 — this CPU does ~650ms/pair at 256 vs ~1s at 512;
    # relevance signal survives truncation. Raise (or move to GPU/Cohere) if quality dips
    return CrossEncoder(MODEL_NAME, max_length=256)


def rerank(query: str, docs: list[str]) -> list[float]:
    """Relevance score per doc for [query; doc] pairs. Higher = more relevant."""
    return _get_model().predict([(query, d) for d in docs]).tolist()
