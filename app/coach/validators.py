from app.models import (
    CoachStructuredOutput,
    DrillItem,
    KnowledgeHit,
    WarmupCooldownBlock,
    WorkoutPlan,
)
from app.text_utils import (
    IFAB_LAW_RE,
    clamp_workout_minutes,
    extract_ifab_law_numbers,
    extract_minutes,
)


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
        if plan.warmup.duration_minutes < 1:
            raise ValueError("workout_plan.warmup.duration_minutes must be >= 1")
        fixed = plan.warmup.duration_minutes + plan.cooldown.duration_minutes
        drills_sum = sum(d.duration_minutes for d in plan.drills)
        actual_total = fixed + drills_sum
        if actual_total != expected_total:
            raise ValueError(
                f"warmup ({plan.warmup.duration_minutes}) + drills ({drills_sum}) + "
                f"cooldown ({plan.cooldown.duration_minutes}) = {actual_total}, expected {expected_total}"
            )
        if expected_total >= 10 and len(plan.drills) < 2:
            raise ValueError(
                f"workout_plan for {expected_total} min must include at least 2 distinct drills, got {len(plan.drills)}"
            )
        if expected_total <= 6 and len(plan.drills) > 1:
            raise ValueError(
                f"workout_plan for {expected_total} min must include exactly 1 drill, got {len(plan.drills)}"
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
    rag_degraded: bool = False,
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
    if rag_degraded:
        checks.append("rag_lexical_degraded")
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
    if mins >= 10 and work >= 4:
        d1 = work // 2
        d2 = work - d1
        drills = [
            DrillItem(
                order=1,
                name="Контроль м'яча та передачі внутрішньою стороною стопи",
                duration_minutes=d1,
                reps_or_intensity="Помірний темп",
                technique_tip="Працюй обома ногами, м'яко гаси відскок м'яча.",
            ),
            DrillItem(
                order=2,
                name="Ведення м'яча зі зміною напрямку та темпу",
                duration_minutes=d2,
                reps_or_intensity="Серії по 60 с",
                technique_tip="Тримай м'яч близько до стопи й підіймай погляд перед розворотом.",
            ),
        ]
    else:
        drills = [
            DrillItem(
                order=1,
                name="Контроль м'яча та передачі обома ногами",
                duration_minutes=work,
                reps_or_intensity="Помірний темп",
                technique_tip="Працюй внутрішньою стороною стопи, контролюй відскок.",
            )
        ]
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
            drills=drills,
            cooldown=WarmupCooldownBlock(
                name="Дихання та розтяжка",
                duration_minutes=c,
                description="Плавна розтяжка литок і стегон.",
            ),
            safety_note="Резервний шаблон: виконуй вправи лише за відсутності болю.",
        ),
    )
