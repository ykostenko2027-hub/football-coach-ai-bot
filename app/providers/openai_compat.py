import math
import httpx
from openai import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    InternalServerError,
    OpenAI,
    RateLimitError,
)
from app.models import AppError, EmbeddingRequest, EmbeddingResult, ProviderRequest, ProviderResult
from app.providers.base import BaseProvider


def _normalize_vector(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 0.0:
        return [0.0 for _ in vec]
    return [round(v / norm, 6) for v in vec]


class OpenAICompatProvider(BaseProvider):
    def __init__(self, base_url: str, api_key: str, default_model: str) -> None:
        self.default_model = default_model
        self.client = OpenAI(base_url=base_url, api_key=api_key, max_retries=0)

    def _calc_cost(self, model: str, in_tokens: int, out_tokens: int) -> float:
        m = model.lower()
        if "flash-lite" in m:
            in_rate = 0.10 / 1_000_000
            out_rate = 0.40 / 1_000_000
        elif "2.5-flash" in m or "3.5-flash" in m:
            in_rate = 0.30 / 1_000_000
            out_rate = 2.50 / 1_000_000
        elif "gpt-4o-mini" in m:
            in_rate = 0.15 / 1_000_000
            out_rate = 0.60 / 1_000_000
        else:
            in_rate = 0.075 / 1_000_000
            out_rate = 0.30 / 1_000_000
        return round((in_tokens * in_rate) + (out_tokens * out_rate), 6)

    def generate(self, request: ProviderRequest) -> ProviderResult:
        model = request.model or self.default_model
        messages = [
            {"role": "system", "content": request.system_prompt},
            {"role": "user", "content": request.user_text},
        ]
        kwargs = {
            "model": model,
            "messages": messages,
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "timeout": httpx.Timeout(
                request.timeout_s,
                connect=request.connect_timeout_s,
                read=request.timeout_s,
            ),
        }
        if request.response_schema:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": request.schema_name,
                    "schema": request.response_schema,
                    "strict": False,
                },
            }
        else:
            kwargs["response_format"] = {"type": "json_object"}

        try:
            resp = self.client.chat.completions.create(**kwargs)
        except APITimeoutError as e:
            raise AppError("timeout", "Model request timed out", True, 504) from e
        except RateLimitError as e:
            raise AppError("rate_limit", "Model rate limit exceeded", True, 429) from e
        except (APIConnectionError, InternalServerError) as e:
            raise AppError("unavailable", "Model provider unavailable", True, 503) from e
        except AuthenticationError as e:
            raise AppError("auth", "Authentication failed with provider", False, 401) from e
        except BadRequestError as e:
            raise AppError("bad_request", f"Bad request to model: {str(e)[:150]}", False, 400) from e
        except Exception as e:
            raise AppError("provider_error", f"Provider error: {str(e)[:150]}", False, 500) from e

        choice = resp.choices[0]
        content = choice.message.content or "{}"
        in_tokens = resp.usage.prompt_tokens if resp.usage else 0
        out_tokens = resp.usage.completion_tokens if resp.usage else 0
        cost = self._calc_cost(model, in_tokens, out_tokens)

        return ProviderResult(
            text=content,
            model=model,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
            cost_usd=cost,
        )

    def _calc_embed_cost(self, model: str, in_tokens: int) -> float:
        m = model.lower()
        if "embedding" in m:
            in_rate = 0.15 / 1_000_000
        else:
            in_rate = 0.10 / 1_000_000
        return round(in_tokens * in_rate, 6)

    def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        if not request.texts:
            return EmbeddingResult(vectors=[], model=request.model, input_tokens=0, cost_usd=0.0)
        try:
            resp = self.client.embeddings.create(
                model=request.model,
                input=request.texts,
                dimensions=request.dimensions,
                timeout=httpx.Timeout(
                    request.timeout_s,
                    connect=request.connect_timeout_s,
                    read=request.timeout_s,
                ),
            )
        except APITimeoutError as e:
            raise AppError("timeout", "Embedding request timed out", True, 504) from e
        except RateLimitError as e:
            raise AppError("rate_limit", "Embedding rate limit exceeded", True, 429) from e
        except (APIConnectionError, InternalServerError) as e:
            raise AppError("unavailable", "Embedding provider unavailable", True, 503) from e
        except AuthenticationError as e:
            raise AppError("auth", "Authentication failed for embeddings", False, 401) from e
        except BadRequestError as e:
            raise AppError("bad_request", f"Bad embedding request: {str(e)[:150]}", False, 400) from e
        except Exception as e:
            raise AppError("provider_error", f"Embedding provider error: {str(e)[:150]}", False, 500) from e

        ordered = sorted(
            enumerate(resp.data),
            key=lambda pair: pair[0] if pair[1].index is None else pair[1].index,
        )
        vectors = [_normalize_vector(list(item.embedding)) for _, item in ordered]
        in_tokens = (
            resp.usage.prompt_tokens
            if getattr(resp, "usage", None) and getattr(resp.usage, "prompt_tokens", None)
            else max(1, sum(len(t) for t in request.texts) // 4)
        )
        return EmbeddingResult(
            vectors=vectors,
            model=request.model,
            input_tokens=in_tokens,
            cost_usd=self._calc_embed_cost(request.model, in_tokens),
        )
