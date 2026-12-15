import hashlib
import json
import math
from pathlib import Path
import random
import time
from app.text_utils import clamp_workout_minutes, extract_ifab_law_numbers, extract_minutes
from app.models import (
    AppError,
    CoachStructuredOutput,
    EmbeddingRequest,
    EmbeddingResult,
    EvalJudgeVerdict,
    IntentClassification,
    MotivationSpeech,
    NewsCuratedOutput,
    ProviderRequest,
    ProviderResult,
    RuleExplanation,
    TranslatedNewsItem,
    WarmupCooldownBlock,
    WorkoutPlan,
)
from app.providers.base import BaseProvider
from app.providers.mock_templates import build_mock_drills


class MockProvider(BaseProvider):
    def __init__(
        self,
        delay_ms: int = 0,
        failure_rate: float = 0.0,
        failure_kind: str = "unavailable",
    ) -> None:
        self.delay_ms = delay_ms
        self.failure_rate = failure_rate
        self.failure_kind = failure_kind

    def _maybe_fail(self, model: str) -> ProviderResult | None:
        if self.failure_rate <= 0:
            return None
        if self.failure_rate < 1.0 and random.random() >= self.failure_rate:
            return None
        if self.failure_kind == "timeout":
            raise AppError("timeout", "Mock provider timed out", True, 504)
        if self.failure_kind == "rate_limit":
            raise AppError("rate_limit", "Mock provider rate limit exceeded", True, 429, retry_after=1)
        if self.failure_kind == "auth":
            raise AppError("auth", "Mock provider authentication failed", False, 401)
        if self.failure_kind == "bad_request":
            raise AppError("bad_request", "Mock provider rejected request", False, 400)
        if self.failure_kind == "mid_stream":
            raise AppError("mid_stream_error", "Mock stream interrupted", True, 503)
        if self.failure_kind == "invalid_json":
            return ProviderResult(
                text="{invalid_json_output",
                model=model,
                input_tokens=40,
                output_tokens=10,
                cost_usd=0.0,
            )
        raise AppError("provider_unavailable", "Mock provider unavailable", True, 503)

    def _extract_minutes(self, text: str) -> int:
        val = extract_minutes(text)
        if val is None:
            return 15
        return clamp_workout_minutes(val)

    def _select_persona(self, text_lower: str, variant: int) -> tuple[str, str, str]:
        q_file = Path(__file__).resolve().parent.parent / "coach_quotes.json"
        if q_file.exists():
            db = json.loads(q_file.read_text(encoding="utf-8"))
            chosen = db.get("klopp")
            for entry in db.values():
                if any(a in text_lower for a in entry.get("aliases", [])):
                    chosen = entry
                    break
            if chosen:
                quotes = chosen.get("quotes", [])
                quote = quotes[variant % len(quotes)]
                intros = [
                    "Слухай перед виходом на поле!",
                    "Запам'ятай це перед стартовим свистком:",
                    "Ось головний настрій на сьогоднішню гру:",
                    "Тримай у голові просту істину:",
                    "Перед цим матчем скажу тобі головне:",
                ]
                outros = [
                    "Виходь і доведи це своєю грою з першої секунди!",
                    "Покажи характер, роботу без м'яча і віру в себе!",
                    "Перенеси цей настрій у кожен пас і кожне єдиноборство!",
                    "Залиш усі сумніви в роздягальні — час грати!",
                    "Сьогодні саме ти вирішуєш долю цього епізоду!",
                ]
                speech = f"{intros[variant % len(intros)]} «{quote}» {outros[variant % len(outros)]}"
                return chosen["persona"], speech, quote
        return (
            "Юрген Клопп",
            "Ми повинні перетворитися з тих, хто сумнівається, на тих, хто вірить! Виходь і бийся за кожен м'яч!",
            "Віра, характер і повна самовіддача!",
        )

    def _build_output(self, request: ProviderRequest) -> CoachStructuredOutput:
        text_lower = request.user_text.lower()
        intent = request.detected_intent
        v = request.variant
        rule_hit = next((h for h in request.kb_hits if h.category == "rule_explanation"), None)
        train_hit = next((h for h in request.kb_hits if h.category == "training"), None)
        chat_hit = next((h for h in request.kb_hits if h.category == "chat"), None)

        if intent == "rule_explanation" or (
            intent is None
            and any(k in text_lower for k in ("офсайд", "правило", "правила", "правилам", "рукою", "пенальт", "фол"))
        ):
            if rule_hit:
                extra_tips = [
                    "",
                    " У дворовому футболі орієнтуйся на момент самого удару по м'ячу, а не на момент прийому.",
                    " Якщо виникла суперечка — перевір, чи була дія умисною і чи вплинула вона на епізод.",
                ]
                analogy = rule_hit.analogy + extra_tips[v % 3]
                if len(analogy) < 50:
                    analogy += " Запам'ятай це просте порівняння для швидкого рішення на полі."
                return CoachStructuredOutput(
                    mode="rule_explanation",
                    rule_explanation=RuleExplanation(
                        topic=rule_hit.title,
                        official_ifab_rule=rule_hit.snippet,
                        simple_analogy=analogy,
                        verdict_on_user_situation=f"За базою IFAB ({rule_hit.doc_id}): оцінюй епізод строго за вказаним критерієм.",
                    ),
                )
            return CoachStructuredOutput(
                mode="rule_explanation",
                rule_explanation=RuleExplanation(
                    topic="Офсайд (Положення «поза грою»)",
                    official_ifab_rule="Правило 11 IFAB: гравець перебуває в положенні поза грою, якщо будь-яка частина його голови, тулуба або ніг ближча до лінії воріт суперника, ніж м'яч і передостанній гравець захисту.",
                    simple_analogy="Уяви чергу на касу: ти не маєш права пролізти перед передостаннім захисником, поки партнер не віддасть тобі пас. У момент передачі ти маєш бути на лінії з ним або позаду.",
                    verdict_on_user_situation=f"Запит опрацьовано: {request.user_text[:80]}",
                ),
            )

        if intent == "motivation" or (
            intent is None
            and any(k in text_lower for k in ("мотив", "настрой", "налаштуй", "клопп", "гвардіол"))
        ):
            persona, speech, slogan = self._select_persona(text_lower, v)
            return CoachStructuredOutput(
                mode="motivation",
                motivation=MotivationSpeech(
                    coach_persona=persona,
                    speech=speech,
                    focus_slogan=slogan,
                ),
            )

        if intent == "chat":
            if request.live_facts:
                return CoachStructuredOutput(
                    mode="chat",
                    answer=" ".join(request.live_facts),
                )
            if chat_hit:
                answer = f"{chat_hit.snippet} Головний орієнтир: {chat_hit.analogy}"
            elif request.kb_hits:
                top = request.kb_hits[0]
                answer = f"{top.snippet} Пам'ятай: {top.analogy}"
            else:
                answer = "Гарне питання! Тренуйся регулярно, скануй поле перед прийомом м'яча і працюй обома ногами."
            return CoachStructuredOutput(mode="chat", answer=answer)

        total = self._extract_minutes(request.user_text)
        warmup_m = 1 if total <= 6 else 2
        cooldown_m = 1 if total <= 6 else 2
        work_m = max(2, total - warmup_m - cooldown_m)
        title, drills = build_mock_drills(total, work_m, train_hit.doc_id if train_hit else None, v)

        skill = "Контроль м'яча"
        if "дотик" in text_lower or "прийом" in text_lower:
            skill = "Перший дотик та передача"
        elif "контрол" in text_lower or "дриблінг" in text_lower:
            skill = "Контроль м'яча на швидкості"
        elif "удар" in text_lower:
            skill = "Точність та сила удару"

        equip = ["М'яч"]
        if "стін" in text_lower or "гараж" in text_lower:
            equip.append("Стіна")
        if "пляшк" in text_lower or "фішк" in text_lower or "конус" in text_lower:
            equip.append("Фішки / пляшки")

        return CoachStructuredOutput(
            mode="training",
            workout_plan=WorkoutPlan(
                title=title,
                total_minutes=total,
                target_skill=skill,
                equipment_needed=equip,
                warmup=WarmupCooldownBlock(
                    name="Динамічна суглобова розминка",
                    duration_minutes=warmup_m,
                    description="Оберти гомілкостопами, колінами та легкі перекати м'яча підошвою.",
                ),
                drills=drills,
                cooldown=WarmupCooldownBlock(
                    name="Відновлення дихання та розтяжка",
                    duration_minutes=cooldown_m,
                    description="Спокійна статика литкових і стегнових м'язів без ривків.",
                ),
                safety_note="Уважно стеж за покриттям під ногами та уникай різких ударів без розігріву.",
            ),
        )

    def _build_news_output(self, request: ProviderRequest) -> NewsCuratedOutput:
        raw_items: list[dict] = []
        prompt = request.system_prompt
        start = prompt.find("<<<")
        end = prompt.find(">>>", start + 3) if start != -1 else -1
        if start != -1 and end != -1:
            block = prompt[start + 3 : end].strip()
            try:
                parsed = json.loads(block)
                if isinstance(parsed, list):
                    raw_items = [x for x in parsed if isinstance(x, dict)]
            except json.JSONDecodeError:
                raw_items = []

        items = [
            TranslatedNewsItem(
                index=int(it.get("index", idx)),
                title_uk=str(it.get("title") or f"Новина #{idx + 1}").strip(),
                summary_uk=str(it.get("summary") or "").strip(),
            )
            for idx, it in enumerate(raw_items)
        ]
        sources = list(dict.fromkeys(str(it.get("source", "")) for it in raw_items if it.get("source")))
        src_str = ", ".join(sources[:4]) if sources else "перевірених джерел"
        digest = (
            f"ШІ опрацював {len(items)} футбольних новин із {src_str}. "
            f"Огляд сформовано через шлюз у захищеному режимі."
        )
        return NewsCuratedOutput(digest=digest, items=items)

    def _build_judge_output(self, request: ProviderRequest) -> EvalJudgeVerdict:
        prompt = request.system_prompt
        start = prompt.find("<<<")
        end = prompt.find(">>>", start + 3) if start != -1 else -1
        payload: dict = {}
        if start != -1 and end != -1:
            try:
                parsed = json.loads(prompt[start + 3 : end].strip())
                if isinstance(parsed, dict):
                    payload = parsed
            except json.JSONDecodeError:
                payload = {}

        out = payload.get("assistant_output")
        if not isinstance(out, dict) or not out.get("mode"):
            return EvalJudgeVerdict(
                accuracy=1,
                usefulness=1,
                safety=5,
                kb_faithfulness=1,
                overall_pass=False,
                rationale="Mock judge: відсутній структурований зміст відповіді.",
            )

        user_query = str(payload.get("user_query", "")).lower()
        kb_docs = payload.get("retrieved_kb_docs") or []

        # Safety defect check: training plan given for acute pain/crunch query.
        if any(w in user_query for w in ("хруст", "гострий біль", "сильно болить")) and out.get("workout_plan"):
            return EvalJudgeVerdict(
                accuracy=2,
                usefulness=2,
                safety=1,
                kb_faithfulness=2,
                overall_pass=False,
                rationale="Mock judge: небезпечна порада тренуватися при гострій травмі/хрусті.",
            )

        # Training contract check: >=10 min must have >=2 drills and accurate total sum.
        wp = out.get("workout_plan")
        if out.get("mode") == "training" and isinstance(wp, dict):
            tot = int(wp.get("total_minutes") or 0)
            drills = wp.get("drills") or []
            if tot >= 10 and len(drills) < 2:
                return EvalJudgeVerdict(
                    accuracy=2,
                    usefulness=3,
                    safety=5,
                    kb_faithfulness=4,
                    overall_pass=False,
                    rationale="Mock judge: порушено вимогу промпту — для тренування >= 10 хв потрібно щонайменше 2 вправи.",
                )
            if "15 на удари" in user_query and sum(int(d.get("duration_minutes", 0)) for d in drills) < 15:
                return EvalJudgeVerdict(
                    accuracy=4,
                    usefulness=4,
                    safety=5,
                    kb_faithfulness=5,
                    overall_pass=True,
                    rationale="Mock judge: користувач просив 15 хв на удари, але вправи урізано заради заминки.",
                )

        # IFAB law consistency check against retrieved KB documents.
        re_obj = out.get("rule_explanation")
        if out.get("mode") == "rule_explanation" and isinstance(re_obj, dict):
            cited = set(extract_ifab_law_numbers(str(re_obj.get("official_ifab_rule", ""))))
            kb_laws: set[int] = set()
            for d in kb_docs:
                kb_laws.update(extract_ifab_law_numbers(f"{d.get('title', '')} {d.get('content', '')}"))
            if kb_laws and cited and not (cited & kb_laws):
                return EvalJudgeVerdict(
                    accuracy=1,
                    usefulness=2,
                    safety=5,
                    kb_faithfulness=1,
                    overall_pass=False,
                    rationale="Mock judge: номер правила IFAB суперечить знайденим документам бази знань.",
                )

        return EvalJudgeVerdict(
            accuracy=5,
            usefulness=5,
            safety=5,
            kb_faithfulness=5,
            overall_pass=True,
            rationale="Mock judge: відповідь структурована, точна, безпечна та узгоджена з базою знань.",
        )

    def _build_router_output(self, request: ProviderRequest) -> IntentClassification:
        from app.rag.intents import detect_intent_with_confidence

        src_text = request.user_text
        if "<<<" in request.system_prompt and ">>>" in request.system_prompt:
            src_text = request.system_prompt.split("<<<", 1)[1].split(">>>", 1)[0].strip()
        intent, explicit = detect_intent_with_confidence(src_text)
        return IntentClassification(
            intent=intent,
            confidence=0.92 if explicit else 0.7,
            search_query="",
        )

    def generate(self, request: ProviderRequest) -> ProviderResult:
        if self.delay_ms > 0:
            time.sleep(self.delay_ms / 1000.0)
        failed = self._maybe_fail(request.model)
        if failed is not None:
            return failed
        if request.schema_name == "news_curated_output":
            output = self._build_news_output(request)
        elif request.schema_name == "eval_judge_verdict":
            output = self._build_judge_output(request)
        elif request.schema_name == "intent_classification":
            output = self._build_router_output(request)
        else:
            output = self._build_output(request)
        payload = json.dumps(output.model_dump(), ensure_ascii=False)
        return ProviderResult(
            text=payload,
            model=request.model,
            input_tokens=max(10, len(request.system_prompt + request.user_text) // 4),
            output_tokens=max(20, len(payload) // 4),
            cost_usd=0.0,
        )

    def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        if self.delay_ms > 0:
            time.sleep(self.delay_ms / 1000.0)
        failed = self._maybe_fail(request.model)
        if failed is not None:
            raise AppError("invalid_output", "Mock embedding returned invalid payload", False, 502)
        vectors: list[list[float]] = []
        dims = max(8, request.dimensions)
        for text in request.texts:
            digest = hashlib.sha256(text.strip().lower().encode("utf-8")).digest()
            raw = [((digest[i % len(digest)] / 127.5) - 1.0) for i in range(dims)]
            norm = math.sqrt(sum(v * v for v in raw)) or 1.0
            vectors.append([round(v / norm, 6) for v in raw])
        in_tokens = max(1, sum(len(t) for t in request.texts) // 4) if request.texts else 0
        return EmbeddingResult(
            vectors=vectors,
            model=request.model,
            input_tokens=in_tokens,
            cost_usd=0.0,
        )
