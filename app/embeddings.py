import math
from openai import OpenAI


def normalize_vector(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 0.0:
        return [0.0 for _ in vec]
    return [round(v / norm, 6) for v in vec]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    denom = na * nb
    if denom <= 0.0:
        return 0.0
    return dot / denom


class GeminiEmbeddingClient:
    def __init__(
        self,
        api_key: str,
        base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/",
        model: str = "gemini-embedding-001",
        dimensions: int = 256,
        timeout_s: float = 4.0,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url
        self.model = model
        self.dimensions = dimensions
        self.timeout_s = timeout_s
        self._client: OpenAI | None = None
        self._query_cache: dict[str, list[float]] = {}

    def _get_client(self) -> OpenAI:
        if self._client is None:
            self._client = OpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=self.timeout_s,
                max_retries=0,
            )
        return self._client

    def embed_texts(self, texts: list[str]) -> list[list[float]] | None:
        if not texts or not self.api_key:
            return None
        try:
            resp = self._get_client().embeddings.create(
                model=self.model,
                input=texts,
                dimensions=self.dimensions,
            )
            ordered = sorted(
                enumerate(resp.data),
                key=lambda pair: pair[0] if pair[1].index is None else pair[1].index,
            )
            return [normalize_vector(list(item.embedding)) for _, item in ordered]
        except Exception:
            return None

    def embed_query(self, text: str) -> list[float] | None:
        key = text.strip().lower()
        if not key:
            return None
        if key in self._query_cache:
            return self._query_cache[key]
        vecs = self.embed_texts([text])
        if not vecs:
            return None
        if len(self._query_cache) >= 256:
            self._query_cache.clear()
        self._query_cache[key] = vecs[0]
        return vecs[0]
