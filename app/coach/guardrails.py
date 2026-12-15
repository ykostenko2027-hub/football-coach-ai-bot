import re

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
