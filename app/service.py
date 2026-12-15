from collections import defaultdict
import time
import uuid
from datetime import datetime, timezone
from app.models import (
    AppError,
    CoachEditRequest,
    CoachRequest,
    CoachResponse,
    CoachStructuredOutput,
    HealthResponse,
    RequestRecord,
)
from app.coach import CoachOrchestrator, get_passed_checks, validate_output
from app.settings import Settings
from app.storage import BaseStorage
from app.telemetry import TelemetryLogger


class ClientRateLimiter:
    def __init__(self, limit_per_min: int) -> None:
        self.limit = limit_per_min
        self._hits: dict[str, list[float]] = defaultdict(list)

    def check(self, client_id: str) -> None:
        now = time.monotonic()
        window = [t for t in self._hits[client_id] if now - t < 60.0]
        if len(window) >= self.limit:
            self._hits[client_id] = window
            raise AppError(
                kind="client_rate_limit",
                message="Забагато запитів. Спробуй через кілька секунд.",
                retryable=True,
                status_code=429,
                retry_after=15,
            )
        window.append(now)
        self._hits[client_id] = window


class CoachService:
    def __init__(
        self,
        settings: Settings,
        orchestrator: CoachOrchestrator,
        storage: BaseStorage,
        telemetry: TelemetryLogger,
    ) -> None:
        self.settings = settings
        self.orchestrator = orchestrator
        self.storage = storage
        self.telemetry = telemetry
        self.rate_limiter = ClientRateLimiter(settings.rate_limit_per_min)
        self._idempotency: dict[str, CoachResponse] = {}

    def handle_ask(
        self,
        req: CoachRequest,
        request_id: str | None = None,
        client_id: str = "default",
        idempotency_key: str | None = None,
    ) -> CoachResponse:
        if idempotency_key and idempotency_key in self._idempotency:
            return self._idempotency[idempotency_key]

        self.rate_limiter.check(client_id)
        rid = request_id or uuid.uuid4().hex[:12]
        started = time.perf_counter()
        self.telemetry.log(
            rid,
            "service",
            "handle_ask_start",
            text_length=len(req.user_text),
        )
        try:
            output, result, blocked, guard_msg = self.orchestrator.run(
                request_id=rid,
                user_text=req.user_text,
                bypass_cache=req.bypass_cache,
                variant=req.variant,
                previous_summary=req.previous_summary,
            )
        except AppError as err:
            latency_ms = int((time.perf_counter() - started) * 1000)
            self.storage.save_record(
                RequestRecord(
                    request_id=rid,
                    user_text=req.user_text,
                    status="error",
                    provider=self.settings.llm_provider,
                    provider_kind="main",
                    model=self.settings.llm_model,
                    latency_ms=latency_ms,
                    error_kind=err.kind,
                    created_at=datetime.now(timezone.utc).isoformat(),
                )
            )
            self.telemetry.log(
                rid,
                "service",
                "handle_ask_error",
                level="ERROR",
                error_kind=err.kind,
                latency_ms=latency_ms,
            )
            raise

        latency_ms = int((time.perf_counter() - started) * 1000)

        if blocked:
            self.storage.save_record(
                RequestRecord(
                    request_id=rid,
                    user_text=req.user_text,
                    status="blocked",
                    provider=self.settings.llm_provider,
                    provider_kind="degraded",
                    model="guardrail",
                    latency_ms=latency_ms,
                    result_json=None,
                    created_at=datetime.now(timezone.utc).isoformat(),
                )
            )
            self.telemetry.log(
                rid,
                "service",
                "handle_ask_blocked",
                latency_ms=latency_ms,
            )
            resp = CoachResponse(
                request_id=rid,
                status="blocked",
                blocked_by_guardrail=True,
                system_message=guard_msg,
                provider=self.settings.llm_provider,
                provider_kind="degraded",
                model="guardrail",
                latency_ms=latency_ms,
                checks=["guardrail_blocked"],
            )
            if idempotency_key:
                self._idempotency[idempotency_key] = resp
            return resp

        self.storage.save_record(
            RequestRecord(
                request_id=rid,
                user_text=req.user_text,
                status="ok",
                provider=self.settings.llm_provider,
                provider_kind=result.provider_kind,
                model=result.model,
                latency_ms=latency_ms,
                cached=result.cached,
                result_json=output.model_dump_json() if output else None,
                created_at=datetime.now(timezone.utc).isoformat(),
            )
        )
        self.telemetry.log(
            rid,
            "service",
            "handle_ask_complete",
            mode=output.mode if output else "unknown",
            provider_kind=result.provider_kind,
            cached=result.cached,
            latency_ms=latency_ms,
        )
        resp = CoachResponse(
            request_id=rid,
            status="ok",
            output=output,
            detected_intent=result.detected_intent,
            sources=result.sources,
            provider=self.settings.llm_provider,
            provider_kind=result.provider_kind,
            model=result.model,
            latency_ms=latency_ms,
            cached=result.cached,
            checks=get_passed_checks(
                output,
                has_sources=bool(result.sources),
                kb_hits=result.sources,
                detected_intent=result.detected_intent,
                rag_degraded=result.rag_degraded,
            ),
        )
        if idempotency_key:
            self._idempotency[idempotency_key] = resp
        return resp

    def edit_response(self, request_id: str, edit_req: CoachEditRequest) -> CoachResponse:
        rec = self.storage.get_record(request_id)
        if rec is None:
            raise AppError("not_found", f"Request {request_id} not found", False, 404)
        try:
            validated = validate_output(edit_req.output.model_dump_json(), rec.user_text)
        except ValueError as exc:
            raise AppError("validation_error", str(exc), False, 422) from exc
        rec.edited_json = validated.model_dump_json()
        self.storage.save_record(rec)
        self.telemetry.log(request_id, "service", "response_edited", status="ok")
        return CoachResponse(
            request_id=rec.request_id,
            status="ok",
            output=validated,
            provider=rec.provider,
            provider_kind=rec.provider_kind,
            model=rec.model,
            latency_ms=rec.latency_ms,
            cached=rec.cached,
            checks=get_passed_checks(validated),
            edited=True,
            confirmed=rec.confirmed,
        )

    def confirm_response(self, request_id: str) -> CoachResponse:
        rec = self.storage.get_record(request_id)
        if rec is None:
            raise AppError("not_found", f"Request {request_id} not found", False, 404)
        rec.confirmed = True
        self.storage.save_record(rec)
        self.telemetry.log(request_id, "service", "response_confirmed", status="ok")
        raw_json = rec.edited_json or rec.result_json
        output = CoachStructuredOutput.model_validate_json(raw_json) if raw_json else None
        return CoachResponse(
            request_id=rec.request_id,
            status="ok" if rec.status == "ok" else "blocked",
            output=output,
            provider=rec.provider,
            provider_kind=rec.provider_kind,
            model=rec.model,
            latency_ms=rec.latency_ms,
            cached=rec.cached,
            checks=get_passed_checks(output),
            edited=bool(rec.edited_json),
            confirmed=True,
        )

    def get_health(self, uptime_s: int) -> HealthResponse:
        storage_ok = self.storage.ping()
        mode_str = "mock" if self.settings.llm_provider in ("mock", "recorded") else "real"
        breaker_state = self.orchestrator.gateway.breaker.state
        kb_count = self.orchestrator.kb.count()
        kb_stats = self.orchestrator.kb.vector_stats()
        status_str = "ok" if (storage_ok and breaker_state != "open" and kb_count > 0) else "degraded"
        return HealthResponse(
            status=status_str,
            version=self.settings.app_version,
            provider=self.settings.llm_provider,
            model=self.settings.llm_model,
            mode=mode_str,
            breaker=breaker_state,
            ai_enabled=self.settings.ai_enabled,
            storage="ok" if storage_ok else "error",
            extra={
                "ifab_index": "loaded" if kb_count > 0 else "not_loaded",
                "kb_docs": str(kb_count),
                "ifab_laws": str(kb_stats["ifab_laws_covered"]),
                "vector_docs": str(kb_stats["indexed_vectors"]),
                "embedding_model": self.settings.embedding_model,
            },
            uptime_s=uptime_s,
        )

    def search_knowledge(self, query: str, top_k: int = 3, request_id: str = "kb-search") -> dict:
        intent, hits, meta = self.orchestrator.kb.search_with_meta(
            query, top_k=top_k, request_id=request_id
        )
        if meta.degraded:
            self.telemetry.log(
                request_id,
                "service",
                "embeddings_degraded",
                stage="knowledge",
                level="WARNING",
                error_kind=meta.error_kind or "embedding_failed",
                rag_status="lexical_degraded",
                fallback=True,
            )
        return {
            "query": query,
            "detected_intent": intent,
            "rag_mode": meta.rag_mode,
            "rag_degraded": meta.degraded,
            "hits": [h.model_dump() for h in hits],
        }

    def get_history(self, limit: int = 20) -> list[RequestRecord]:
        return self.storage.list_records(limit=limit)
