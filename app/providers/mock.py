import hashlib
import json
import math
from pathlib import Path
import random
import re
import time
from app.models import (
    AppError,
    CoachStructuredOutput,
    DrillItem,
    EmbeddingRequest,
    EmbeddingResult,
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
from app.text_utils import clamp_workout_minutes, extract_minutes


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

    def _build_drills(self, total: int, work_m: int, doc_id: str | None, variant: int) -> tuple[str, list[DrillItem]]:
        v = variant % 3
        if total <= 6:
            quick_sets = [
                (
                    f"Експрес-активація ({total} хв)",
                    [
                        DrillItem(
                            order=1,
                            name="Швидкі торкання підошвою та жонглювання обома ногами",
                            duration_minutes=work_m,
                            reps_or_intensity="Високий темп без пауз",
                            technique_tip="Тримай м'яч нижче колін і працюй на носках.",
                        )
                    ],
                ),
                (
                    f"Міні-руханка на баланс ({total} хв)",
                    [
                        DrillItem(
                            order=1,
                            name="Перекати м'яча (V-cuts) правою та лівою ногою",
                            duration_minutes=work_m,
                            reps_or_intensity="40 повторень на кожну ногу",
                            technique_tip="Коліна м'які, погляд підіймай вперед кожні 2 секунди.",
                        )
                    ],
                ),
                (
                    f"Швидкий дотик перед грою ({total} хв)",
                    [
                        DrillItem(
                            order=1,
                            name="Серія «бразильських» перекатів і коротких фінтярських кроків",
                            duration_minutes=work_m,
                            reps_or_intensity="3 підходи по 45 секунд",
                            technique_tip="Прискорюй ритм в останні 15 секунд кожного підходу.",
                        )
                    ],
                ),
            ]
            return quick_sets[v]

        d1 = work_m // 2
        d2 = work_m - d1

        if doc_id == "train_dribbling_tight_space":
            sets = [
                (
                    f"Дриблінг у вузькому просторі ({total} хв)",
                    [
                        DrillItem(
                            order=1,
                            name="Змійка між пляшками/фішками слабкою та сильною ногою",
                            duration_minutes=d1,
                            reps_or_intensity="6 серій по 45 секунд",
                            technique_tip="Тримай центр ваги низько і підіймай погляд кожні 2 дотики.",
                        ),
                        DrillItem(
                            order=2,
                            name="Перекати підошвою (La Croqueta) з різким прискоренням на виході",
                            duration_minutes=d2,
                            reps_or_intensity="8 проходів зі зміною ритму",
                            technique_tip="Обігрує не складний фінт, а зміна швидкості на перших 2 кроках.",
                        ),
                    ],
                ),
                (
                    f"Вибуховий дриблінг і фінти ({total} хв)",
                    [
                        DrillItem(
                            order=1,
                            name="Фінт «переступ» (Step-over) перед перешкодою з виходом убік",
                            duration_minutes=d1,
                            reps_or_intensity="5 підходів по 6 повторень",
                            technique_tip="Опускай плече в бік хибного руху, щоб змістити захисника.",
                        ),
                        DrillItem(
                            order=2,
                            name="Розворот Кройфа між двома фішками на високій частоті кроків",
                            duration_minutes=d2,
                            reps_or_intensity="6 серій по 40 секунд",
                            technique_tip="Ховай м'яч за опорну ногу різким дотиком внутрішньої стопи.",
                        ),
                    ],
                ),
                (
                    f"Контроль м'яча слабкою ногою ({total} хв)",
                    [
                        DrillItem(
                            order=1,
                            name="Слалом між фішками виключно слабкою ногою (щічка + шведка)",
                            duration_minutes=d1,
                            reps_or_intensity="6 серій з паузою 20 с",
                            technique_tip="Короткі дотики на кожен крок, м'яч не далі пів метра від стопи.",
                        ),
                        DrillItem(
                            order=2,
                            name="V-cuts (підтягування підошвою і виштовхування під кутом 45°)",
                            duration_minutes=d2,
                            reps_or_intensity="30 повторень на кожну сторону",
                            technique_tip="Працюй корпусом на розвороті, а не лише стопою.",
                        ),
                    ],
                ),
            ]
            return sets[v]

        if doc_id == "train_shooting_finishing":
            sets = [
                (
                    f"Точний і силовий удар ({total} хв)",
                    [
                        DrillItem(
                            order=1,
                            name="Підробітка м'яча в русі та прицільний удар «щічкою» в нижній кут",
                            duration_minutes=d1,
                            reps_or_intensity="3 серії по 8 ударів",
                            technique_tip="Опорна нога на рівні м'яча за 15–20 см, носок дивиться в ціль.",
                        ),
                        DrillItem(
                            order=2,
                            name="Силовий удар підйомом після короткого ведення",
                            duration_minutes=d2,
                            reps_or_intensity="3 серії по 6 ударів",
                            technique_tip="Жорстко фіксуй гомілкостоп і нахиляй корпус над м'ячем.",
                        ),
                    ],
                ),
                (
                    f"Завершення атак під тиском ({total} хв)",
                    [
                        DrillItem(
                            order=1,
                            name="Прийом спиною до воріт, розворот і швидкий удар у дотик",
                            duration_minutes=d1,
                            reps_or_intensity="12 повторень (6 правою, 6 лівою)",
                            technique_tip="Оціни положення воріт через плече ще до прийому м'яча.",
                        ),
                        DrillItem(
                            order=2,
                            name="Обвідний удар внутрішньою частиною підйому в дальній кут",
                            duration_minutes=d2,
                            reps_or_intensity="14 ударів із різних кутів",
                            technique_tip="Проводь стопу по дузі навколо м'яча, не завалюй спину назад.",
                        ),
                    ],
                ),
                (
                    f"Удари з льоту та добивання ({total} хв)",
                    [
                        DrillItem(
                            order=1,
                            name="Підкидання м'яча собі під напівволей і удар низом у ціль",
                            duration_minutes=d1,
                            reps_or_intensity="15 ударів обома ногами",
                            technique_tip="Лови м'яч одразу після відскоку від газону — удар буде максимально щільним.",
                        ),
                        DrillItem(
                            order=2,
                            name="Короткий ривок на 5 м, зміщення вбік і удар слабкою ногою",
                            duration_minutes=d2,
                            reps_or_intensity="10 серій",
                            technique_tip="У момент удару дивись виключно на точку контакту з м'ячем.",
                        ),
                    ],
                ),
            ]
            return sets[v]

        if doc_id == "train_free_kick_technique":
            sets = [
                (
                    f"Штрафний удар на точність ({total} хв)",
                    [
                        DrillItem(
                            order=1,
                            name="Обвідний удар внутрішньою частиною підйому над умовною стінкою",
                            duration_minutes=d1,
                            reps_or_intensity="3 серії по 5 ударів",
                            technique_tip="Розбіг під кутом 35–45°, проводь стопу по дузі навколо м'яча.",
                        ),
                        DrillItem(
                            order=2,
                            name="Прицільний удар «щічкою» у верхній і нижній кут із 18–20 м",
                            duration_minutes=d2,
                            reps_or_intensity="3 серії по 5 ударів",
                            technique_tip="Опорна нога за 15–20 см збоку від м'яча, погляд на точку контакту.",
                        ),
                    ],
                ),
                (
                    f"Стандарти та підкрутка ({total} хв)",
                    [
                        DrillItem(
                            order=1,
                            name="Перекидання стінки в ближній кут із м'якою підкруткою",
                            duration_minutes=d1,
                            reps_or_intensity="15 ударів із паузою 20 с",
                            technique_tip="Нахили корпус трохи вбік опорної ноги, щоб задати високу траєкторію.",
                        ),
                        DrillItem(
                            order=2,
                            name="Силовий удар «наклбол» по центру м'яча з короткого розбігу",
                            duration_minutes=d2,
                            reps_or_intensity="12 ударів",
                            technique_tip="Жорстко заблокуй гомілкостоп і різко зупини ногу після контакту.",
                        ),
                    ],
                ),
                (
                    f"Точність зі стандартних положень ({total} хв)",
                    [
                        DrillItem(
                            order=1,
                            name="Удари з 16–22 м по мішенях у кутах воріт",
                            duration_minutes=d1,
                            reps_or_intensity="4 серії по 4 удари",
                            technique_tip="Вибери конкретну точку над стінкою ще до початку розбігу.",
                        ),
                        DrillItem(
                            order=2,
                            name="Зміна точки удару: лівий півфланг, центр і правий півфланг",
                            duration_minutes=d2,
                            reps_or_intensity="12 ударів із 3 точок",
                            technique_tip="Зберігай однаковий ритм розбігу незалежно від кута до воріт.",
                        ),
                    ],
                ),
            ]
            return sets[v]

        if doc_id == "train_endurance_agility":
            sets = [
                (
                    f"Витривалість і контроль на втомі ({total} хв)",
                    [
                        DrillItem(
                            order=1,
                            name="Човникове ведення м'яча 15–30 м зі зміною темпу",
                            duration_minutes=d1,
                            reps_or_intensity="6 інтервалів із паузою 60 с",
                            technique_tip="На розвороті ховай м'яч підошвою і виходь на перших двох кроках.",
                        ),
                        DrillItem(
                            order=2,
                            name="Серії точних передач і контролю м'яча на високому пульсі",
                            duration_minutes=d2,
                            reps_or_intensity="4 серії по 3 хв",
                            technique_tip="Тримай м'який перший дотик і підіймай погляд навіть на фоні втоми.",
                        ),
                    ],
                ),
                (
                    f"Ігрова витривалість із м'ячем ({total} хв)",
                    [
                        DrillItem(
                            order=1,
                            name="Інтервальний дриблінг по квадрату з прискореннями",
                            duration_minutes=d1,
                            reps_or_intensity="8 циклів по 45 с / 45 с",
                            technique_tip="Чергуй роботу правою та лівою ногою на кожному відрізку.",
                        ),
                        DrillItem(
                            order=2,
                            name="Довгий контроль у русі з різкою зміною напрямку на 180°",
                            duration_minutes=d2,
                            reps_or_intensity="5 серій",
                            technique_tip="Знижуй центр ваги перед кожним розворотом.",
                        ),
                    ],
                ),
                (
                    f"Аеробний темп та техніка ({total} хв)",
                    [
                        DrillItem(
                            order=1,
                            name="Неперервне ведення зі зміною ритму (легкий біг + ривок)",
                            duration_minutes=d1,
                            reps_or_intensity="6 серій",
                            technique_tip="Слідкуй за рівним диханням під час відновлювального відрізка.",
                        ),
                        DrillItem(
                            order=2,
                            name="Точні передачі в ціль одразу після човникового ривка",
                            duration_minutes=d2,
                            reps_or_intensity="5 серій по 6 повторень",
                            technique_tip="Стабілізуй опорну ногу перед передачею, не поспішай з ударом.",
                        ),
                    ],
                ),
            ]
            return sets[v]

        wall_sets = [
            (
                f"Експрес-тренування біля стіни ({total} хв)",
                [
                    DrillItem(
                        order=1,
                        name="Пас у стіну зі спрямованим першим дотиком під слабку ногу",
                        duration_minutes=d1,
                        reps_or_intensity="30 повторень",
                        technique_tip="Скануй простір через плече до прийому і клади м'яч під наступний крок.",
                    ),
                    DrillItem(
                        order=2,
                        name="Серійні передачі в один-два дотики слабкою ногою та «шведкою»",
                        duration_minutes=d2,
                        reps_or_intensity="40 повторень",
                        technique_tip="Фіксуй гомілкостоп жорстко, корпус подавай трохи вперед.",
                    ),
                ],
            ),
            (
                f"Стіна + сканування і розвороти ({total} хв)",
                [
                    DrillItem(
                        order=1,
                        name="Сильний пас у стіну — прийом із розворотом корпусу на 90° у бік",
                        duration_minutes=d1,
                        reps_or_intensity="24 повторення (по 12 у кожен бік)",
                        technique_tip="Приймай дальньою від стіни ногою в русі, щоб одразу відриватись від опікуна.",
                    ),
                    DrillItem(
                        order=2,
                        name="Чергування: пас у стіну правою — прийом підошвою лівої — миттєвий пас лівою",
                        duration_minutes=d2,
                        reps_or_intensity="3 серії по 90 секунд",
                        technique_tip="Тримай високий темп і м'яко гаси швидкість відскоку підошвою.",
                    ),
                ],
            ),
            (
                f"Ритм в один дотик і верховий прийом ({total} хв)",
                [
                    DrillItem(
                        order=1,
                        name="Безперервні передачі в один дотик з дистанції 2–3 м (права-ліва)",
                        duration_minutes=d1,
                        reps_or_intensity="4 серії по 30 пасів",
                        technique_tip="Постійно працюй на носках, підлаштовуйся дрібними кроками під м'яч.",
                    ),
                    DrillItem(
                        order=2,
                        name="Накид у стіну вище пояса — м'який прийом підйомом стопи або стегном",
                        duration_minutes=d2,
                        reps_or_intensity="20 повторень",
                        technique_tip="Відводь ногу вниз у момент торкання, наче «ловиш» м'яч без відскоку.",
                    ),
                ],
            ),
        ]
        return wall_sets[v]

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
        title, drills = self._build_drills(total, work_m, train_hit.doc_id if train_hit else None, v)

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

    def generate(self, request: ProviderRequest) -> ProviderResult:
        if self.delay_ms > 0:
            time.sleep(self.delay_ms / 1000.0)
        failed = self._maybe_fail(request.model)
        if failed is not None:
            return failed
        if request.schema_name == "news_curated_output":
            output = self._build_news_output(request)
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
