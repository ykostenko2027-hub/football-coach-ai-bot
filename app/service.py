from collections import OrderedDict, defaultdict
import hashlib
import json
import threading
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
    KnowledgeHit,
    RequestRecord,
)
from app.coach import CoachOrchestrator, get_passed_checks, validate_output
from app.settings import Settings
from app.storage import BaseStorage
from app.telemetry import TelemetryLogger

MAX_IDEMPOTENCY_ENTRIES = 500
MAX_RATE_LIMIT_CLIENTS = 1000


class ClientRateLimiter:
    def __init__(self, limit_per_min: int) -> None:
        self.limit = limit_per_min
        self._hits: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def check(self, client_id: str) -> None:
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > MAX_RATE_LIMIT_CLIENTS:
                stale = [
                    cid
                    for cid, stamps in self._hits.items()
                    if not stamps or now - stamps[-1] >= 60.0
                ]
                for cid in stale:
                    self._hits.pop(cid, None)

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


def _parse_stored_sources(sources_json: str | None) -> list[KnowledgeHit]:
    if not sources_json:
        return []
    try:
        raw = json.loads(sources_json)
        if not isinstance(raw, list):
            return []
        return [KnowledgeHit.model_validate(item) for item in raw]
    except Exception:
        return []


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
        self._idempotency: OrderedDict[str, CoachResponse] = OrderedDict()
        self._idem_lock = threading.Lock()

    def _get_idempotent(self, key: str) -> CoachResponse | None:
        with self._idem_lock:
            resp = self._idempotency.get(key)
            if resp is not None:
                self._idempotency.move_to_end(key)
            return resp

    def _set_idempotent(self, key: str, resp: CoachResponse) -> None:
        with self._idem_lock:
            self._idempotency[key] = resp
            self._idempotency.move_to_end(key)
            while len(self._idempotency) > MAX_IDEMPOTENCY_ENTRIES:
                self._idempotency.popitem(last=False)

    def _scoped_idem_key(self, client_id: str, idempotency_key: str, user_text: str) -> str:
        text_hash = hashlib.sha256(user_text.strip().encode("utf-8")).hexdigest()[:16]
        return f"{client_id}:{idempotency_key}:{text_hash}"

    def handle_ask(
        self,
        req: CoachRequest,
        request_id: str | None = None,
        client_id: str = "default",
        owner_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> CoachResponse:
        record_owner = owner_id if owner_id is not None else client_id
        scoped_idem = (
            self._scoped_idem_key(record_owner, idempotency_key, req.user_text)
            if idempotency_key
            else None
        )
        if scoped_idem:
            prev = self._get_idempotent(scoped_idem)
            if prev is not None:
                return prev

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
                    client_id=record_owner,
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
                    client_id=record_owner,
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
            if scoped_idem:
                self._set_idempotent(scoped_idem, resp)
            return resp

        sources_json = (
            json.dumps([s.model_dump() for s in result.sources], ensure_ascii=False)
            if result.sources
            else None
        )
        self.storage.save_record(
            RequestRecord(
                request_id=rid,
                client_id=record_owner,
                user_text=req.user_text,
                status="ok",
                provider=self.settings.llm_provider,
                provider_kind=result.provider_kind,
                model=result.model,
                latency_ms=latency_ms,
                cached=result.cached,
                result_json=output.model_dump_json() if output else None,
                created_at=datetime.now(timezone.utc).isoformat(),
                detected_intent=result.detected_intent,
                sources_json=sources_json,
                rag_degraded=result.rag_degraded,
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
        if scoped_idem:
            self._set_idempotent(scoped_idem, resp)
        return resp

    def edit_response(
        self,
        request_id: str,
        edit_req: CoachEditRequest,
        client_id: str | None = None,
    ) -> CoachResponse:
        rec = self.storage.get_record(request_id)
        if rec is None:
            raise AppError("not_found", f"Request {request_id} not found", False, 404)
        if client_id is not None and rec.client_id != client_id:
            raise AppError("forbidden", "Немає доступу до чужого запису", False, 403)
        if rec.status != "ok":
            raise AppError(
                "validation_error",
                "Заблоковану або помилкову відповідь не можна редагувати",
                False,
                422,
            )
        sources = _parse_stored_sources(rec.sources_json)
        try:
            validated = validate_output(edit_req.output.model_dump_json(), rec.user_text, kb_hits=sources)
        except ValueError as exc:
            raise AppError("validation_error", str(exc), False, 422) from exc
        rec.edited_json = validated.model_dump_json()
        self.storage.save_record(rec)
        self.telemetry.log(request_id, "service", "response_edited", status="ok")
        return CoachResponse(
            request_id=rec.request_id,
            status="ok",
            output=validated,
            detected_intent=rec.detected_intent,
            sources=sources,
            provider=rec.provider,
            provider_kind=rec.provider_kind,
            model=rec.model,
            latency_ms=rec.latency_ms,
            cached=rec.cached,
            checks=get_passed_checks(
                validated,
                has_sources=bool(sources),
                kb_hits=sources if rec.sources_json is not None else None,
                detected_intent=rec.detected_intent,
                rag_degraded=rec.rag_degraded,
            ),
            edited=True,
            confirmed=rec.confirmed,
        )

    def confirm_response(self, request_id: str, client_id: str | None = None) -> CoachResponse:
        rec = self.storage.get_record(request_id)
        if rec is None:
            raise AppError("not_found", f"Request {request_id} not found", False, 404)
        if client_id is not None and rec.client_id != client_id:
            raise AppError("forbidden", "Немає доступу до чужого запису", False, 403)
        if rec.status != "ok":
            raise AppError(
                "validation_error",
                "Заблоковану або помилкову відповідь не можна підтвердити",
                False,
                422,
            )
        rec.confirmed = True
        self.storage.save_record(rec)
        self.telemetry.log(request_id, "service", "response_confirmed", status="ok")
        raw_json = rec.edited_json or rec.result_json
        output = CoachStructuredOutput.model_validate_json(raw_json) if raw_json else None
        sources = _parse_stored_sources(rec.sources_json)
        return CoachResponse(
            request_id=rec.request_id,
            status="ok" if rec.status == "ok" else "blocked",
            output=output,
            detected_intent=rec.detected_intent,
            sources=sources,
            provider=rec.provider,
            provider_kind=rec.provider_kind,
            model=rec.model,
            latency_ms=rec.latency_ms,
            cached=rec.cached,
            checks=get_passed_checks(
                output,
                has_sources=bool(sources),
                kb_hits=sources if rec.sources_json is not None else None,
                detected_intent=rec.detected_intent,
                rag_degraded=rec.rag_degraded,
            ),
            edited=bool(rec.edited_json),
            confirmed=True,
        )

    def get_health(self, uptime_s: int) -> HealthResponse:
        storage_ok = self.storage.ping()
        mode_str = "mock" if self.settings.llm_provider in ("mock", "recorded") else "real"
        breaker_state = self.orchestrator.gateway.breaker.state
        embed_breaker_state = self.orchestrator.gateway.embed_breaker.state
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
                "embed_breaker": embed_breaker_state,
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

    def get_history(self, limit: int = 20, client_id: str | None = None) -> list[RequestRecord]:
        return self.storage.list_records(limit=limit, client_id=client_id)
