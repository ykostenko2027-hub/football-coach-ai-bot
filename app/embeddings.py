from dataclasses import dataclass
import math
import threading
from typing import TYPE_CHECKING
from app.models import AppError, EmbeddingRequest

if TYPE_CHECKING:
    from app.gateway import LLMGateway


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


@dataclass
class EmbeddingOutcome:
    vector: list[float] | None
    error_kind: str | None = None

    @property
    def degraded(self) -> bool:
        return self.error_kind is not None


class GatewayEmbeddingClient:
    """Embedding client that routes every call through LLMGateway (budget, retries, breaker, logs)."""

    def __init__(
        self,
        gateway: "LLMGateway",
        model: str = "gemini-embedding-001",
        dimensions: int = 256,
        timeout_s: float = 4.0,
        connect_timeout_s: float = 3.0,
    ) -> None:
        self.gateway = gateway
        self.model = model
        self.dimensions = dimensions
        self.timeout_s = timeout_s
        self.connect_timeout_s = connect_timeout_s
        self._query_cache: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _embed_texts_with_status(
        self,
        texts: list[str],
        request_id: str = "embed-batch",
    ) -> tuple[list[list[float]] | None, str | None]:
        if not texts:
            return None, None
        req = EmbeddingRequest(
            request_id=request_id,
            texts=texts,
            model=self.model,
            dimensions=self.dimensions,
            timeout_s=self.timeout_s,
            connect_timeout_s=self.connect_timeout_s,
        )
        try:
            res = self.gateway.embed(req)
            return res.vectors, None
        except AppError as err:
            return None, err.kind

    def embed_texts(
        self,
        texts: list[str],
        request_id: str = "embed-batch",
    ) -> list[list[float]] | None:
        vecs, _ = self._embed_texts_with_status(texts, request_id=request_id)
        return vecs

    def embed_query_with_status(
        self,
        text: str,
        request_id: str = "embed-query",
    ) -> EmbeddingOutcome:
        key = text.strip().lower()
        if not key:
            return EmbeddingOutcome(vector=None, error_kind=None)
        with self._lock:
            if key in self._query_cache:
                return EmbeddingOutcome(vector=self._query_cache[key], error_kind=None)
        vecs, err_kind = self._embed_texts_with_status([text], request_id=request_id)
        if not vecs:
            return EmbeddingOutcome(vector=None, error_kind=err_kind or "embedding_failed")
        with self._lock:
            if len(self._query_cache) >= 256:
                self._query_cache.clear()
            self._query_cache[key] = vecs[0]
        return EmbeddingOutcome(vector=vecs[0], error_kind=None)

    def embed_query(self, text: str, request_id: str = "embed-query") -> list[float] | None:
        return self.embed_query_with_status(text, request_id=request_id).vector


def build_gateway_embedder(
    gateway: "LLMGateway",
    model: str = "gemini-embedding-001",
    dimensions: int = 256,
    timeout_s: float = 4.0,
    connect_timeout_s: float = 3.0,
) -> GatewayEmbeddingClient:
    return GatewayEmbeddingClient(
        gateway=gateway,
        model=model,
        dimensions=dimensions,
        timeout_s=timeout_s,
        connect_timeout_s=connect_timeout_s,
    )


GeminiEmbeddingClient = GatewayEmbeddingClient
