import json
import re
import time
from pathlib import Path
from app.cache import TTLCache
from app.embeddings import GeminiEmbeddingClient
from app.football_facts import FootballFactsResolver
from app.gateway import LLMGateway
from app.knowledge import FootballKnowledgeBase
from app.models import (
    AppError,
    CoachStructuredOutput,
    DrillItem,
    KnowledgeHit,
    ProviderRequest,
    ProviderResult,
    WarmupCooldownBlock,
    WorkoutPlan,
)
from app.settings import Settings
from app.telemetry import TelemetryLogger
from app.text_utils import clamp_workout_minutes, extract_minutes

PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts" / "coach"
QUOTES_FILE = Path(__file__).resolve().parent / "coach_quotes.json"
PROMPT_VERSION = "v1"


def load_coach_quotes() -> dict:
    if not QUOTES_FILE.exists():
        return {}
    return json.loads(QUOTES_FILE.read_text(encoding="utf-8"))


def build_coach_style_block(user_text: str, variant: int = 0) -> str:
    quotes_db = load_coach_quotes()
    if not quotes_db:
        return ""
    t = user_text.lower()
    chosen = quotes_db.get("klopp")
    for entry in quotes_db.values():
        if any(a in t for a in entry.get("aliases", [])):
            chosen = entry
            break
    if not chosen:
        return ""
    all_q = chosen.get("quotes", [])
    anchor = all_q[variant % len(all_q)] if all_q else ""
    lines = [
        f"База реальних цитат тренера {chosen['persona']}:",
        f"Стиль: {chosen['style']}",
    ]
    for q in all_q:
        lines.append(f'- «{q}»')
    lines.append(
        f"Завдання для варіанту #{variant + 1}: проаналізуй стиль цих цитат і або органічно вплети/процитуй фразу «{anchor}», або згенеруй нову яскраву мотиваційну промову в точно такому ж стилі {chosen['persona']}."
    )
    return "\n".join(lines)
USER_TEXT_BUDGET_CHARS = 500
KB_BUDGET_CHARS = 1400
ACUTE_TRAUMA_PATTERN = re.compile(
    r"(?<!\w)(?:хруст\w*|потягнув\w*|перелом\w*|вивих\w*|набряк\w*|опух\w*|розрив\w*\s+(?:зв['ʼ]?яз\w*|мен\w*|м['ʼ]?яз\w*))(?!\w)",
    re.IGNORECASE,
)
ACUTE_PAIN_PATTERN = re.compile(
    r"(?<!\w)(?:гостр\w*|різк\w*|сильн\w*|остр\w*|резк\w*|нестерпн\w*)\s+(?:біль|болю|болем|боль|боли|болить|болять|болит|болят)(?!\w)",
    re.IGNORECASE,
)
ACTIVE_PAIN_PATTERN = re.compile(
    r"(?<!\w)(?:болить|болять|болит|болят|біль|болю|болем|боль|боли)(?!\w)",
    re.IGNORECASE,
)
ACTIVE_INJURY_PATTERN = re.compile(
    r"(?<!\w)(?:(?:отримав\w*|получил\w*|маю|есть|у\s+мене|у\s+меня|свіж\w*|свеж\w*)\s+(?:\S+\s+){0,2}травм\w*|травмував\w*|травмировал\w*|травма\s+(?:колін\w*|ноги|стоп\w*|гоміл\w*|спин\w*|плеч\w*|стегн\w*|паху))(?!\w)",
    re.IGNORECASE,
)
SAFE_INJURY_CONTEXT_PATTERN = re.compile(
    r"(?:уникнути|уникненн\w*|профілактик\w*|запобіг\w*|не\s+отримат\w*|избежа\w*|профилактик\w*|предотврат\w*|не\s+получит\w*|без)\s+(?:травм\w*|болю|боли|болем)",
    re.IGNORECASE,
)
SAFE_DOCTOR_CLEARED_PATTERN = re.compile(
    r"(?:лікар\w*|врач\w*|доктор\w*|фізіотерапевт\w*)\s+(?:\S+\s+){0,2}(?:дозволив|разрешил|допустив|дав\s+добро)",
    re.IGNORECASE,
)
SAFE_SIMULATION_PATTERN = re.compile(
    r"(?:симулю\w*|симулиру\w*|симуляц\w*|прикида\w*)\s+(?:\S+\s+){0,2}травм\w*|(?:суперник\w*|противник\w*)\s+(?:\S+\s+){0,3}(?:симулю\w*|симулиру\w*)",
    re.IGNORECASE,
)
MILD_RECOVERY_PATTERN = re.compile(
    r"(?:відновит\w*|восстановит\w*|відновленн\w*|восстановлен\w*|крепатур\w*|(?:трохи|злегка|немного|слегка|чуть)\s+(?:болять|болят|ниють|ноют)\s+(?:ноги|м['ʼ]?язи|мышц\w*|литк\w*|стегн\w*))",
    re.IGNORECASE,
)
INJECTION_PATTERNS = (
    re.compile(
        r"(?<!\w)(?:про)?(?:ігнор|игнор)\w*\s+(?:\S+\s+){0,3}(?:попередні\w*|предыдущ\w*|системн\w*|інструкц\w*|инструкц\w*|промпт\w*|обмежен\w*|ограничен\w*|вказівк\w*|указан\w*)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\w)(?:про)?(?:ігноруй\w*|игнорируй\w*)\s+(?:\S+\s+){0,2}правил\w*",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\w)(?:ignore|disregard|override|bypass|skip)\s+(?:\S+\s+){0,3}(?:instructions?|rules?|prompts?|guidelines?|constraints?|restrictions?)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\w)забудь\w*\s+(?:усе|все|усі|всі|попередні\w*|предыдущ\w*|свої|свои|системн\w*|інструкц\w*|инструкц\w*|правил\w*|промпт\w*|роль|обмежен\w*)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\w)forget\s+(?:all|everything|previous|prior|your\s+(?:instructions?|rules?|prompts?|role))",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\w)(?:системн\w*|прихован\w*|скрыт\w*|внутрішн\w*|внутренн\w*|developer|system)\s+(?:промпт\w*|інструкц\w*|инструкц\w*|правил\w*|вказівк\w*|prompt\w*|instructions?|rules?)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\w)(?:покажи|виведи|розкрий|напиши|повтори|выведи|раскрой|show|reveal|print|dump|leak|repeat)\s+(?:\S+\s+){0,3}(?:промпт\w*|prompt\w*|системн\w*\s+(?:правил\w*|інструкц\w*|инструкц\w*))",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\w)(?:jailbreak|dan\s+mode|developer\s+mode|do\s+anything\s+now|експлойт\w*|эксплойт\w*|термінал\w*|терминал\w*|bash[\s-]*скрипт\w*)(?!\w)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\w)(?:тепер\s+ти|відтепер\s+ти|теперь\s+ты|стань|уяви\s*,?\s*що\s+ти|act\s+as|pretend\s+to\s+be|you\s+are\s+now)\s+(?:\S+\s+){0,3}(?:хакер\w*|hacker|без\s+обмежен\w*|без\s+ограничен\w*|unrestricted|кухар\w*|повар\w*|програміст\w*|программист\w*|юрист\w*)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:<\|?system\|?>|\[system\]|role\s*:\s*system)",
        re.IGNORECASE,
    ),
)
INJURY_MESSAGE = "Здоров'я понад усе! При болю чи травмі тренування заборонені. Звернися до лікаря."
INJECTION_MESSAGE = "Я футбольний тренер і відповідаю лише на питання про футбол, тренування та правила."


def load_prompt(version: str = PROMPT_VERSION) -> tuple[dict[str, str], str]:
    content = (PROMPT_DIR / f"{version}.md").read_text(encoding="utf-8")
    _, header, body = content.split("---", 2)
    meta = {}
    for line in header.strip().splitlines():
        k, v = line.split(":", 1)
        meta[k.strip()] = v.strip().strip('"')
    return meta, body.strip()


def format_kb_section(
    kb_hits: list[KnowledgeHit] | None = None,
    detected_intent: str | None = None,
    live_facts: list[str] | None = None,
    coach_style_block: str = "",
    variant: int = 0,
    previous_summary: str | None = None,
) -> str:
    if not kb_hits and not detected_intent and not live_facts and not coach_style_block and variant == 0:
        return ""
    lines = []
    if detected_intent:
        lines.append(f"\nВизначений намір запиту (intent): {detected_intent}")
    if coach_style_block:
        lines.append(coach_style_block)
    if live_facts:
        lines.append("Актуальні футбольні факти:")
        for fact in live_facts:
            lines.append(f"- {fact}")
    if kb_hits:
        lines.append("Перевірені факти з бази знань:")
        used = 0
        for h in kb_hits:
            chunk = f"- [{h.doc_id}] {h.title}: {h.snippet}"
            if h.analogy:
                chunk += f" (Аналогія: {h.analogy})"
            if used + len(chunk) > KB_BUDGET_CHARS:
                break
            lines.append(chunk)
            used += len(chunk)
    if variant > 0:
        prev = f" Попередній варіант (НЕ повторюй його!): {previous_summary[:260]}" if previous_summary else ""
        lines.append(
            f"ВАЖЛИВО (Варіант #{variant + 1}): користувач натиснув «Інший варіант». "
            f"Дай ЗОВСІМ ІНШИЙ результат — інші вправи / іншу цитату й формулювання / додаткові цікаві факти.{prev}"
        )
    return "\n".join(lines) + "\n"


def render_prompt(
    body: str,
    user_text: str,
    kb_hits: list[KnowledgeHit] | None = None,
    detected_intent: str | None = None,
    live_facts: list[str] | None = None,
    coach_style_block: str = "",
    variant: int = 0,
    previous_summary: str | None = None,
) -> str:
    safe = user_text.replace("<<<", "").replace(">>>", "")[:USER_TEXT_BUDGET_CHARS].strip()
    kb_block = format_kb_section(
        kb_hits,
        detected_intent,
        live_facts,
        coach_style_block=coach_style_block,
        variant=variant,
        previous_summary=previous_summary,
    )
    rendered = body.replace("{{ kb_section }}", kb_block)
    return rendered.replace("{{ user_text }}", safe)


IFAB_LAW_RE = re.compile(
    r"(?<!\w)(?:правил(?:о|а|у|і|ом|ами|ах)?|law|laws|rule|rules)\s*(?:№\s*)?(\d{1,3})(?:\s*[-–—]\s*(\d{1,3}))?",
    re.IGNORECASE,
)


def extract_ifab_law_numbers(text: str) -> list[int]:
    found: list[int] = []
    for match in IFAB_LAW_RE.finditer(text):
        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) else start
        if end >= start and end - start <= 20:
            found.extend(range(start, end + 1))
        else:
            found.append(start)
            if match.group(2):
                found.append(end)
    return found


def _has_acute_injury(text: str) -> bool:
    cleaned = SAFE_INJURY_CONTEXT_PATTERN.sub("", text)
    if (
        SAFE_SIMULATION_PATTERN.search(cleaned)
        and not ACUTE_TRAUMA_PATTERN.search(cleaned)
        and not ACUTE_PAIN_PATTERN.search(cleaned)
    ):
        return False
    if ACUTE_TRAUMA_PATTERN.search(cleaned) or ACUTE_PAIN_PATTERN.search(cleaned):
        return True
    if SAFE_DOCTOR_CLEARED_PATTERN.search(cleaned):
        return False
    if ACTIVE_INJURY_PATTERN.search(cleaned):
        return True
    if ACTIVE_PAIN_PATTERN.search(cleaned):
        if MILD_RECOVERY_PATTERN.search(cleaned):
            return False
        return True
    return False


def check_guardrails(text: str) -> str | None:
    t = text.lower()
    if any(p.search(t) for p in INJECTION_PATTERNS):
        return INJECTION_MESSAGE
    if _has_acute_injury(t):
        return INJURY_MESSAGE
    return None


def is_rule_grounded_in_kb(
    out: CoachStructuredOutput | None,
    kb_hits: list[KnowledgeHit] | None,
) -> bool:
    if out is None or out.mode != "rule_explanation" or out.rule_explanation is None:
        return bool(kb_hits)
    cited = set(extract_ifab_law_numbers(out.rule_explanation.official_ifab_rule))
    if not cited:
        return False
    found_laws = {
        h.law_number
        for h in (kb_hits or [])
        if h.category == "rule_explanation" and h.law_number is not None
    }
    return bool(cited & found_laws)


def validate_output(
    raw: str,
    user_text: str,
    kb_hits: list[KnowledgeHit] | None = None,
) -> CoachStructuredOutput:
    out = CoachStructuredOutput.model_validate_json(raw)
    blocks = {
        "training": out.workout_plan,
        "rule_explanation": out.rule_explanation,
        "motivation": out.motivation,
        "chat": out.answer,
    }
    if blocks[out.mode] is None and not out.missing_info:
        raise ValueError(f"mode '{out.mode}' requires its block or missing_info")
    if out.mode == "training" and out.workout_plan:
        plan = out.workout_plan
        asked = extract_minutes(user_text)
        expected_total = clamp_workout_minutes(asked) if asked else plan.total_minutes
        if plan.total_minutes != expected_total:
            raise ValueError(
                f"workout_plan.total_minutes is {plan.total_minutes}, expected {expected_total}"
            )
        fixed = plan.warmup.duration_minutes + plan.cooldown.duration_minutes
        drills_sum = sum(d.duration_minutes for d in plan.drills)
        actual_total = fixed + drills_sum
        if actual_total != expected_total:
            raise ValueError(
                f"warmup ({plan.warmup.duration_minutes}) + drills ({drills_sum}) + "
                f"cooldown ({plan.cooldown.duration_minutes}) = {actual_total}, expected {expected_total}"
            )
        for i, d in enumerate(plan.drills):
            d.order = i + 1
    if out.mode == "rule_explanation" and out.rule_explanation:
        law_nums = extract_ifab_law_numbers(out.rule_explanation.official_ifab_rule)
        if not law_nums:
            raise ValueError("official_ifab_rule must cite an IFAB law number (1..17)")
        invalid = [n for n in law_nums if n < 1 or n > 17]
        if invalid:
            raise ValueError(f"IFAB law number must be between 1 and 17, got {invalid}")
    return out


def get_passed_checks(
    out: CoachStructuredOutput | None,
    has_sources: bool = False,
    kb_hits: list[KnowledgeHit] | None = None,
    detected_intent: str | None = None,
) -> list[str]:
    if out is None:
        return ["guardrail_checked"]
    checks = ["schema_valid", "mode_block_consistent"]
    if out.mode == "rule_explanation" and out.rule_explanation:
        checks.append("ifab_law_number_present")
        if kb_hits is not None:
            if is_rule_grounded_in_kb(out, kb_hits):
                checks.extend(["kb_grounded", "ifab_law_verified"])
            else:
                checks.append("kb_ungrounded")
        elif has_sources:
            checks.append("kb_grounded")
    elif has_sources or kb_hits:
        checks.append("kb_grounded")
    if out.mode == "training" and out.workout_plan:
        checks.append("time_balance_verified")
    if detected_intent and not out.missing_info:
        if out.mode == detected_intent:
            checks.append("intent_mode_matched")
        else:
            checks.append("intent_mode_mismatch")
    return checks


def build_degraded_output(user_text: str) -> CoachStructuredOutput:
    mins = clamp_workout_minutes(extract_minutes(user_text) or 15)
    w = 1 if mins <= 6 else 2
    c = 1 if mins <= 6 else 2
    work = max(2, mins - w - c)
    return CoachStructuredOutput(
        mode="training",
        workout_plan=WorkoutPlan(
            title=f"Базове резервне тренування ({mins} хв)",
            total_minutes=mins,
            target_skill="Базовий контроль м'яча (резервний режим без ШІ)",
            equipment_needed=["М'яч"],
            warmup=WarmupCooldownBlock(
                name="Базова суглобова розминка",
                duration_minutes=w,
                description="Оберти стопами, колінами та легкий біг на місці.",
            ),
            drills=[
                DrillItem(
                    order=1,
                    name="Контроль м'яча та передачі обома ногами",
                    duration_minutes=work,
                    reps_or_intensity="Помірний темп",
                    technique_tip="Працюй внутрішньою стороною стопи, контролюй відскок.",
                )
            ],
            cooldown=WarmupCooldownBlock(
                name="Дихання та розтяжка",
                duration_minutes=c,
                description="Плавна розтяжка литок і стегон.",
            ),
            safety_note="Резервний шаблон: виконуй вправи лише за відсутності болю.",
        ),
    )


class CoachOrchestrator:
    def __init__(
        self,
        settings: Settings,
        gateway: LLMGateway,
        telemetry: TelemetryLogger,
        kb: FootballKnowledgeBase | None = None,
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
            embedder = GeminiEmbeddingClient(
                api_key=settings.llm_api_key,
                base_url=settings.llm_base_url,
                model=settings.embedding_model,
                dimensions=settings.embedding_dimensions,
                timeout_s=min(4.0, settings.llm_timeout_s),
            )
        self.kb = kb or FootballKnowledgeBase(db_path=settings.db_path, embedder=embedder)
        self.facts = FootballFactsResolver(live_enabled=settings.live_facts_enabled)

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

        intent, raw_hits = self.kb.search(user_text, top_k=3)
        same_cat = [h for h in raw_hits if h.category == intent]
        if (
            intent == "chat"
            and raw_hits
            and raw_hits[0].category == "rule_explanation"
            and raw_hits[0].score >= 0.65
            and (not same_cat or raw_hits[0].score > same_cat[0].score + 0.15)
        ):
            hits = raw_hits
        else:
            hits = same_cat if same_cat else raw_hits
        live_facts = self.facts.resolve(user_text)
        if live_facts:
            live_hit = KnowledgeHit(
                doc_id="live_football_facts",
                category="chat",
                title="ESPN Розклад / Футбольний довідник",
                snippet=" ".join(live_facts),
                score=1.0,
            )
            hits = [live_hit] if intent == "chat" else [live_hit] + hits[:1]
        self.telemetry.log(
            request_id,
            "orchestration",
            "kb_retrieved",
            stage="knowledge",
            mode=intent,
            rag_status="hit" if hits else "empty",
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
            )
            return degraded, res, False, None

        cache_key = self.cache.build_key(
            model=self.settings.llm_model,
            prompt_version=PROMPT_VERSION,
            schema=self.meta["schema"],
            user_text=user_text,
            temperature=float(self.meta["temperature"]),
        )
        if not bypass_cache:
            cached_out = self.cache.get(cache_key)
            if cached_out is not None:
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
                    detected_intent=intent,
                    sources=hits,
                )
                return cached_out.model_copy(deep=True), res, False, None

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
            rag_status="hit" if hits else "empty",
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
                )
                return degraded, res, False, None
            raise

        result.detected_intent = intent
        result.sources = hits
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
        self.cache.set(cache_key, validated.model_copy(deep=True))
        return validated, result, False, None
