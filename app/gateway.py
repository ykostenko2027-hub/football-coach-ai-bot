from pathlib import Path
import random
import threading
import time
from app.budget import BudgetTracker
from app.models import AppError, EmbeddingRequest, EmbeddingResult, ProviderRequest, ProviderResult
from app.providers.base import BaseProvider
from app.providers.mock import MockProvider
from app.providers.openai_compat import OpenAICompatProvider
from app.providers.recorded import RecordedProvider
from app.settings import Settings
from app.telemetry import TelemetryLogger

BREAKER_ERRORS = {
    "timeout",
    "rate_limit",
    "unavailable",
    "provider_unavailable",
    "mid_stream_error",
}


class CircuitBreaker:
    def __init__(self, threshold: int = 5, cooldown_s: float = 15.0) -> None:
        self.threshold = threshold
        self.cooldown_s = cooldown_s
        self.failures = 0
        self.opened_at: float | None = None

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        if time.monotonic() - self.opened_at >= self.cooldown_s:
            return "half_open"
        return "open"

    def remaining_cooldown_s(self) -> int:
        if self.opened_at is None:
            return 0
        rem = self.cooldown_s - (time.monotonic() - self.opened_at)
        return max(1, int(rem + 0.99))

    def allow_request(self) -> bool:
        return self.state in ("closed", "half_open")

    def record_success(self) -> bool:
        was_open = self.opened_at is not None
        self.failures = 0
        self.opened_at = None
        return was_open

    def record_failure(self, error_kind: str) -> bool:
        if error_kind not in BREAKER_ERRORS:
            return False
        self.failures += 1
        if self.failures >= self.threshold:
            just_opened = self.opened_at is None
            self.opened_at = time.monotonic()
            return just_opened
        return False


class LLMGateway:
    def __init__(self, settings: Settings, telemetry: TelemetryLogger) -> None:
        self.settings = settings
        self.telemetry = telemetry
        self.budget = BudgetTracker(
            limit_usd=settings.budget_daily_usd,
            storage_file=str(Path(settings.db_path).parent / "budget.json"),
        )
        self.breaker = CircuitBreaker(
            threshold=settings.breaker_threshold,
            cooldown_s=settings.breaker_cooldown_s,
        )
        self.semaphore = threading.BoundedSemaphore(settings.max_concurrency)
        self.provider = self._build_provider(settings)

    def _build_provider(self, settings: Settings) -> BaseProvider:
        if settings.llm_provider == "mock":
            return MockProvider(
                delay_ms=settings.mock_delay_ms,
                failure_rate=settings.mock_failure_rate,
                failure_kind=settings.mock_failure_kind,
            )
        if settings.llm_provider in ("gemini", "openai_compat"):
            return OpenAICompatProvider(
                base_url=settings.llm_base_url,
                api_key=settings.llm_api_key,
                default_model=settings.llm_model,
            )
        if settings.llm_provider == "recorded":
            real = None
            if settings.record_mode in ("record", "passthrough"):
                real = (
                    OpenAICompatProvider(
                        base_url=settings.llm_base_url,
                        api_key=settings.llm_api_key,
                        default_model=settings.llm_model,
                    )
                    if settings.llm_api_key
                    else MockProvider()
                )
            return RecordedProvider(
                recordings_dir=settings.recordings_dir,
                mode=settings.record_mode,
                real_provider=real,
            )
        raise AppError("unknown_provider", f"Unknown provider {settings.llm_provider}", False, 500)

    def _provider_kind(self) -> str:
        if self.settings.llm_provider in ("mock", "recorded"):
            return self.settings.llm_provider
        return "main"

    def call(
        self,
        request: ProviderRequest,
        deadline: float | None = None,
    ) -> ProviderResult:
        self.budget.check_budget()
        if not self.breaker.allow_request():
            wait_s = self.breaker.remaining_cooldown_s()
            self.telemetry.log(
                request.request_id,
                "gateway",
                "breaker_rejected",
                level="WARNING",
                breaker=self.breaker.state,
                provider=self.settings.llm_provider,
            )
            raise AppError(
                kind="breaker_open",
                message=f"ШІ-сервіс тимчасово перевантажений. Спробуй ще раз через {wait_s} с.",
                retryable=True,
                status_code=503,
                retry_after=wait_s,
            )

        if not self.semaphore.acquire(timeout=1.0):
            raise AppError(
                kind="concurrency_limit",
                message="Too many concurrent model requests",
                retryable=True,
                status_code=429,
                retry_after=2,
            )

        effective_deadline = deadline or (time.monotonic() + self.settings.total_deadline_s)
        max_attempts = max(1, self.settings.max_retries)
        last_err: AppError | None = None

        try:
            for attempt in range(1, max_attempts + 1):
                remaining = effective_deadline - time.monotonic()
                if remaining <= 0.05:
                    raise AppError("timeout", "Request deadline exceeded", True, 504)
                req_attempt = request.model_copy()
                req_attempt.timeout_s = min(request.timeout_s, remaining)
                req_attempt.connect_timeout_s = min(self.settings.connect_timeout_s, remaining)
                started = time.perf_counter()
                self.telemetry.log(
                    request.request_id,
                    "gateway",
                    "provider_call_start",
                    provider=self.settings.llm_provider,
                    model=request.model,
                    attempt=attempt,
                )
                try:
                    result = self.provider.generate(req_attempt)
                    dur_ms = int((time.perf_counter() - started) * 1000)
                    if self.breaker.record_success():
                        self.telemetry.log(
                            request.request_id,
                            "gateway",
                            "breaker_closed",
                            level="WARNING",
                            breaker="closed",
                        )
                    if result.cost_usd > 0:
                        self.budget.record_cost(result.cost_usd)
                    result.provider_kind = self._provider_kind()
                    result.attempts = attempt
                    self.telemetry.log(
                        request.request_id,
                        "gateway",
                        "provider_call_success",
                        provider=self.settings.llm_provider,
                        provider_kind=result.provider_kind,
                        model=result.model,
                        attempt=attempt,
                        duration_ms=dur_ms,
                        status="ok",
                        input_tokens=result.input_tokens,
                        output_tokens=result.output_tokens,
                        cost_usd=result.cost_usd,
                    )
                    return result
                except AppError as err:
                    dur_ms = int((time.perf_counter() - started) * 1000)
                    last_err = err
                    will_retry = err.retryable and attempt < max_attempts
                    base_wait = err.retry_after if err.retry_after else (0.35 * (2 ** (attempt - 1)))
                    pause = min(base_wait + random.uniform(0.0, 0.1), 1.5)
                    if will_retry and time.monotonic() + pause >= effective_deadline:
                        will_retry = False

                    just_opened = False
                    if not will_retry:
                        just_opened = self.breaker.record_failure(err.kind)

                    self.telemetry.log(
                        request.request_id,
                        "gateway",
                        "provider_call_error",
                        level="WARNING" if err.retryable else "ERROR",
                        provider=self.settings.llm_provider,
                        model=request.model,
                        attempt=attempt,
                        duration_ms=dur_ms,
                        status="error",
                        error_kind=err.kind,
                        retryable=err.retryable,
                        breaker=self.breaker.state,
                    )
                    if just_opened:
                        self.telemetry.log(
                            request.request_id,
                            "gateway",
                            "breaker_opened",
                            level="WARNING",
                            breaker="open",
                        )
                    if not will_retry:
                        raise
                    time.sleep(pause)
            assert last_err is not None
            raise last_err
        finally:
            self.semaphore.release()

    def embed(
        self,
        request: EmbeddingRequest,
        deadline: float | None = None,
    ) -> EmbeddingResult:
        self.budget.check_budget()
        if not self.breaker.allow_request():
            wait_s = self.breaker.remaining_cooldown_s()
            self.telemetry.log(
                request.request_id,
                "gateway",
                "embed_breaker_rejected",
                stage="embeddings",
                level="WARNING",
                breaker=self.breaker.state,
                provider=self.settings.llm_provider,
            )
            raise AppError(
                kind="breaker_open",
                message=f"ШІ-сервіс тимчасово перевантажений. Спробуй ще раз через {wait_s} с.",
                retryable=True,
                status_code=503,
                retry_after=wait_s,
            )

        if not self.semaphore.acquire(timeout=1.0):
            raise AppError(
                kind="concurrency_limit",
                message="Too many concurrent model requests",
                retryable=True,
                status_code=429,
                retry_after=2,
            )

        effective_deadline = deadline or (time.monotonic() + min(self.settings.total_deadline_s, 8.0))
        max_attempts = max(1, min(self.settings.max_retries, 2))
        last_err: AppError | None = None

        try:
            for attempt in range(1, max_attempts + 1):
                remaining = effective_deadline - time.monotonic()
                if remaining <= 0.05:
                    raise AppError("timeout", "Embedding deadline exceeded", True, 504)
                req_attempt = request.model_copy()
                req_attempt.timeout_s = min(request.timeout_s, remaining)
                req_attempt.connect_timeout_s = min(self.settings.connect_timeout_s, remaining)
                started = time.perf_counter()
                self.telemetry.log(
                    request.request_id,
                    "gateway",
                    "embed_call_start",
                    stage="embeddings",
                    provider=self.settings.llm_provider,
                    model=request.model,
                    attempt=attempt,
                )
                try:
                    result = self.provider.embed(req_attempt)
                    dur_ms = int((time.perf_counter() - started) * 1000)
                    if self.breaker.record_success():
                        self.telemetry.log(
                            request.request_id,
                            "gateway",
                            "breaker_closed",
                            stage="embeddings",
                            level="WARNING",
                            breaker="closed",
                        )
                    if result.cost_usd > 0:
                        self.budget.record_cost(result.cost_usd)
                    result.provider_kind = self._provider_kind()
                    result.attempts = attempt
                    self.telemetry.log(
                        request.request_id,
                        "gateway",
                        "embed_call_success",
                        stage="embeddings",
                        provider=self.settings.llm_provider,
                        provider_kind=result.provider_kind,
                        model=result.model,
                        attempt=attempt,
                        duration_ms=dur_ms,
                        status="ok",
                        input_tokens=result.input_tokens,
                        cost_usd=result.cost_usd,
                    )
                    return result
                except AppError as err:
                    dur_ms = int((time.perf_counter() - started) * 1000)
                    last_err = err
                    will_retry = err.retryable and attempt < max_attempts
                    base_wait = err.retry_after if err.retry_after else (0.25 * (2 ** (attempt - 1)))
                    pause = min(base_wait + random.uniform(0.0, 0.08), 1.0)
                    if will_retry and time.monotonic() + pause >= effective_deadline:
                        will_retry = False

                    just_opened = False
                    if not will_retry:
                        just_opened = self.breaker.record_failure(err.kind)

                    self.telemetry.log(
                        request.request_id,
                        "gateway",
                        "embed_call_error",
                        stage="embeddings",
                        level="WARNING" if err.retryable else "ERROR",
                        provider=self.settings.llm_provider,
                        model=request.model,
                        attempt=attempt,
                        duration_ms=dur_ms,
                        status="error",
                        error_kind=err.kind,
                        retryable=err.retryable,
                        breaker=self.breaker.state,
                    )
                    if just_opened:
                        self.telemetry.log(
                            request.request_id,
                            "gateway",
                            "breaker_opened",
                            stage="embeddings",
                            level="WARNING",
                            breaker="open",
                        )
                    if not will_retry:
                        raise
                    time.sleep(pause)
            assert last_err is not None
            raise last_err
        finally:
            self.semaphore.release()
