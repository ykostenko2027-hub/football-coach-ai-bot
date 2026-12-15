import time
from app.cache import TTLCache
from app.coach.guardrails import check_guardrails
from app.coach.prompts import (
    KB_BUDGET_CHARS,
    PROMPT_VERSION,
    USER_TEXT_BUDGET_CHARS,
    build_coach_style_block,
    load_prompt,
    render_prompt,
)
from app.coach.router import IntentRouter
from app.coach.validators import (
    build_degraded_output,
    is_rule_grounded_in_kb,
    validate_output,
)
from app.embeddings import GatewayEmbeddingClient
from app.football_facts import FootballFactsResolver
from app.gateway import LLMGateway
from app.models import (
    AppError,
    CoachStructuredOutput,
    KnowledgeHit,
    ProviderRequest,
    ProviderResult,
)
from app.rag import FootballKnowledgeBase
from app.settings import Settings
from app.telemetry import TelemetryLogger


class CoachOrchestrator:
    def __init__(
        self,
        settings: Settings,
        gateway: LLMGateway,
        telemetry: TelemetryLogger,
        kb: FootballKnowledgeBase | None = None,
        intent_router: IntentRouter | None = None,
    ) -> None:
        self.settings = settings
        self.gateway = gateway
        self.telemetry = telemetry
        self.meta, self.body = load_prompt()
        self.cache = TTLCache(ttl_s=settings.cache_ttl_s)
        embedder = None
        if (
            kb is None
            and settings.embeddings_enabled
            and settings.llm_provider in ("gemini", "openai_compat")
            and settings.llm_api_key.strip()
        ):
            embedder = GatewayEmbeddingClient(
                gateway=gateway,
                model=settings.embedding_model,
                dimensions=settings.embedding_dimensions,
                timeout_s=min(4.0, settings.llm_timeout_s),
                connect_timeout_s=settings.connect_timeout_s,
            )
        self.kb = kb or FootballKnowledgeBase(db_path=settings.db_path, embedder=embedder)
        self.facts = FootballFactsResolver(live_enabled=settings.live_facts_enabled)
        if intent_router is not None:
            self.intent_router: IntentRouter | None = intent_router
        elif (
            settings.intent_router_enabled
            and settings.llm_provider in ("gemini", "openai_compat")
            and settings.llm_api_key.strip()
        ):
            self.intent_router = IntentRouter(settings, gateway, telemetry)
        else:
            self.intent_router = None

    def _request(
        self,
        rid: str,
        prompt: str,
        user_text: str,
        intent: str,
        hits: list[KnowledgeHit],
        live_facts: list[str],
        variant: int = 0,
        previous_summary: str | None = None,
    ) -> ProviderRequest:
        base_temp = float(self.meta["temperature"])
        temp = min(0.95, base_temp + 0.55) if variant > 0 else base_temp
        return ProviderRequest(
            request_id=rid,
            system_prompt=prompt,
            user_text=user_text,
            model=self.settings.llm_model,
            timeout_s=self.settings.llm_timeout_s,
            connect_timeout_s=self.settings.connect_timeout_s,
            temperature=temp,
            max_tokens=int(self.meta["max_tokens"]),
            response_schema=CoachStructuredOutput.model_json_schema(),
            detected_intent=intent,
            kb_hits=hits,
            live_facts=live_facts,
            variant=variant,
            previous_summary=previous_summary,
        )

    def run(
        self,
        request_id: str,
        user_text: str,
        bypass_cache: bool = False,
        variant: int = 0,
        previous_summary: str | None = None,
    ) -> tuple[CoachStructuredOutput | None, ProviderResult, bool, str | None]:
        deadline = time.monotonic() + self.settings.total_deadline_s
        guard = check_guardrails(user_text)
        if guard:
            self.telemetry.log(request_id, "orchestration", "guardrail_blocked")
            return None, ProviderResult(text="", model="guardrail", provider_kind="degraded"), True, guard

        if bypass_cache and variant > 0:
            self.facts.cache.invalidate()

        cache_key = self.cache.build_key(
            model=self.settings.llm_model,
            prompt_version=PROMPT_VERSION,
            schema=self.meta["schema"],
            user_text=user_text,
            temperature=float(self.meta["temperature"]),
        )
        # Check TTL cache BEFORE invoking RAG / embedding API calls so cache hits incur zero network cost.
        if self.settings.ai_enabled and not bypass_cache and variant == 0:
            cached_entry = self.cache.get(cache_key)
            if cached_entry is not None:
                if isinstance(cached_entry, dict):
                    cached_out = cached_entry["output"]
                    cached_intent = cached_entry.get("intent")
                    cached_hits = cached_entry.get("hits", [])
                    cached_rag_deg = bool(cached_entry.get("rag_degraded", False))
                else:
                    cached_out = cached_entry
                    cached_intent = cached_out.mode
                    cached_hits = []
                    cached_rag_deg = False
                self.telemetry.log(
                    request_id,
                    "orchestration",
                    "cache_hit",
                    cached=True,
                    provider_kind="cache",
                    model=self.settings.llm_model,
                )
                res = ProviderResult(
                    text=cached_out.model_dump_json(),
                    model=self.settings.llm_model,
                    provider_kind="cache",
                    cached=True,
                    detected_intent=cached_intent,
                    sources=list(cached_hits),
                    rag_degraded=cached_rag_deg,
                )
                return cached_out.model_copy(deep=True), res, False, None

        routed = (
            self.intent_router.classify(request_id, user_text, deadline=deadline)
            if self.intent_router is not None and self.settings.ai_enabled
            else None
        )
        intent, raw_hits, search_meta = self.kb.search_with_meta(
            user_text,
            top_k=3,
            request_id=request_id,
            override_intent=routed.intent if routed is not None else None,
            search_query=routed.search_query if routed is not None else None,
        )
        if search_meta.degraded:
            self.telemetry.log(
                request_id,
                "orchestration",
                "embeddings_degraded",
                stage="knowledge",
                level="WARNING",
                error_kind=search_meta.error_kind or "embedding_failed",
                rag_status="lexical_degraded",
                fallback=True,
            )

        live_facts = self.facts.resolve(user_text)
        same_cat = [h for h in raw_hits if h.category == intent]
        if live_facts:
            live_hit = KnowledgeHit(
                doc_id="live_football_facts",
                category="chat",
                title="ESPN Розклад / Футбольний довідник",
                snippet=" ".join(live_facts),
                score=1.0,
            )
            hits = [live_hit] if intent == "chat" else [live_hit] + (same_cat or raw_hits)[:1]
        elif intent == "chat":
            hits = same_cat
        else:
            hits = same_cat if same_cat else raw_hits

        rag_status = "lexical_degraded" if search_meta.degraded else ("hit" if hits else "empty")
        self.telemetry.log(
            request_id,
            "orchestration",
            "kb_retrieved",
            stage="knowledge",
            mode=intent,
            rag_status=rag_status,
            sources=[h.doc_id for h in hits],
        )

        if not self.settings.ai_enabled:
            degraded = build_degraded_output(user_text)
            self.telemetry.log(
                request_id,
                "orchestration",
                "ai_disabled_degraded",
                level="WARNING",
                provider_kind="degraded",
                fallback=True,
            )
            res = ProviderResult(
                text=degraded.model_dump_json(),
                model="rule-template",
                provider_kind="degraded",
                detected_intent=intent,
                sources=hits,
                rag_degraded=search_meta.degraded,
            )
            return degraded, res, False, None

        coach_style = build_coach_style_block(user_text, variant) if intent == "motivation" else ""
        prompt = render_prompt(
            self.body,
            user_text,
            kb_hits=hits,
            detected_intent=intent,
            live_facts=live_facts,
            coach_style_block=coach_style,
            variant=variant,
            previous_summary=previous_summary,
        )
        kb_chars = sum(len(h.snippet) for h in hits)
        self.telemetry.log(
            request_id,
            "orchestration",
            "context_assembled",
            prompt_version=PROMPT_VERSION,
            schema=self.meta["schema"],
            rag_status=rag_status,
            sources={
                "instruction": len(self.body) // 4,
                "kb_context": min(kb_chars, KB_BUDGET_CHARS) // 4,
                "user_input": min(len(user_text), USER_TEXT_BUDGET_CHARS) // 4,
                "reserve_output": int(self.meta["max_tokens"]),
            },
        )
        req = self._request(
            request_id, prompt, user_text, intent, hits, live_facts, variant, previous_summary
        )
        try:
            result = self.gateway.call(req, deadline=deadline)
        except AppError as err:
            if self.settings.fallback_enabled and (err.retryable or err.kind == "breaker_open"):
                degraded = build_degraded_output(user_text)
                self.telemetry.log(
                    request_id,
                    "orchestration",
                    "fallback_activated",
                    level="WARNING",
                    error_kind=err.kind,
                    provider_kind="fallback",
                    fallback=True,
                )
                res = ProviderResult(
                    text=degraded.model_dump_json(),
                    model="fallback-template",
                    provider_kind="fallback",
                    detected_intent=intent,
                    sources=hits,
                    rag_degraded=search_meta.degraded,
                )
                return degraded, res, False, None
            raise

        result.detected_intent = intent
        result.sources = hits
        result.rag_degraded = search_meta.degraded
        try:
            validated = validate_output(result.text, user_text, kb_hits=hits)
        except ValueError as exc:
            self.telemetry.log(
                request_id,
                "orchestration",
                "validation_failed",
                level="WARNING",
                error_kind="invalid_output",
            )
            error_note = f"\n\nПопередня відповідь невалідна: {str(exc)[:200]}. Поверни валідний JSON."
            retry = self._request(
                request_id, prompt + error_note, user_text, intent, hits, live_facts, variant, previous_summary
            )
            result = self.gateway.call(retry, deadline=deadline)
            result.detected_intent = intent
            result.sources = hits
            result.rag_degraded = search_meta.degraded
            try:
                validated = validate_output(result.text, user_text, kb_hits=hits)
            except ValueError as exc2:
                self.telemetry.log(
                    request_id,
                    "orchestration",
                    "validation_retry_failed",
                    level="ERROR",
                    error_kind="invalid_output",
                )
                raise AppError(
                    kind="invalid_output",
                    message="Тренер повернув некоректну відповідь. Спробуй переформулювати запит.",
                    retryable=False,
                    status_code=502,
                ) from exc2

        if validated.mode == "rule_explanation" and not is_rule_grounded_in_kb(validated, hits):
            self.telemetry.log(
                request_id,
                "orchestration",
                "rule_ungrounded_in_kb",
                level="WARNING",
                mode="rule_explanation",
                rag_status="ungrounded",
                sources=[h.doc_id for h in hits],
            )
        if not validated.missing_info and validated.mode != intent:
            self.telemetry.log(
                request_id,
                "orchestration",
                "intent_mode_mismatch",
                level="WARNING",
                mode=validated.mode,
            )
        if variant == 0:
            self.cache.set(
                cache_key,
                {
                    "output": validated.model_copy(deep=True),
                    "intent": intent,
                    "hits": list(hits),
                    "rag_degraded": search_meta.degraded,
                },
            )
        return validated, result, False, None
