from abc import ABC, abstractmethod
from app.models import AppError, EmbeddingRequest, EmbeddingResult, ProviderRequest, ProviderResult


class BaseProvider(ABC):
    @abstractmethod
    def generate(self, request: ProviderRequest) -> ProviderResult:
        pass

    def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        raise AppError(
            kind="embeddings_unsupported",
            message="Embeddings are not supported by this provider",
            retryable=False,
            status_code=501,
        )
